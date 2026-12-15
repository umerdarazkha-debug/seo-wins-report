#!/usr/bin/env python3
"""SEO wins report.

Turns Google Search Console exports into one offline HTML page that shows
what the SEO work changed: before and after, fixed pages against untouched
pages, searches on the right page, top 20 rankings, and the questions a
manager will ask.

    python report.py --before before.csv --after after.csv \
        --map map.csv --fixes fixes.csv --brand "acme" --site https://example.com

Standard library only. Python 3.9+.
"""
import argparse
import csv
import datetime as dt
import html
import io
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import urljoin, urlsplit

VERSION = "1.0.0"
MINUS = "−"

ALIASES = {
    "query": ["query", "queries", "topqueries", "keyword", "keywords", "searchquery", "searchterm"],
    "page": ["page", "pages", "toppages", "landingpage", "url", "address"],
    "country": ["country", "countries", "topcountries"],
    "date": ["date", "day"],
    "clicks": ["clicks", "urlclicks", "totalclicks"],
    "impressions": ["impressions", "impr", "urlimpressions", "totalimpressions"],
    "position": ["position", "averageposition", "avgposition", "avgpos"],
    "keyword": ["keyword", "query", "searchterm", "keywords"],
    "what": ["what", "fix", "change", "description", "work", "note", "notes"],
}


# ---------------------------------------------------------------- reading files

def die(msg):
    sys.stderr.write("error: " + msg + "\n")
    raise SystemExit(2)


def read_text(path):
    p = Path(path)
    if not p.exists():
        die("file not found: %s" % path)
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("latin-1")


def norm_header(h):
    return re.sub(r"[^a-z0-9]", "", (h or "").lower())


def num(s, default=0.0):
    if s is None:
        return default
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).replace(" ", "").replace("%", "").strip()
    if not s:
        return default
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "") if re.match(r"^\d{1,3}(,\d{3})+$", s) else s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return default


def parse_date(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%b %d, %Y", "%d %b %Y", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def norm_query(q):
    return re.sub(r"\s+", " ", (q or "").strip().lower())


def load_table(path, dims, need=("clicks", "impressions")):
    """Return (rows, skipped). Each row is a dict with dims + clicks, impressions, position."""
    text = read_text(path)
    rows, skipped = [], 0
    stripped = text.lstrip()
    if stripped[:1] in "{[":
        try:
            data = json.loads(stripped)
        except ValueError as e:
            die("%s is not valid JSON: %s" % (path, e))
        items = data.get("rows", []) if isinstance(data, dict) else data
        for it in items:
            keys = it.get("keys") or []
            if len(keys) < len(dims):
                skipped += 1
                continue
            r = {d: keys[i] for i, d in enumerate(dims)}
            r["clicks"] = num(it.get("clicks"))
            r["impressions"] = num(it.get("impressions"))
            r["position"] = num(it.get("position"), None)
            rows.append(r)
        return rows, skipped
    sample = text[:4096]
    delim = max([",", ";", "\t"], key=lambda d: sample.count(d))
    rd = csv.reader(io.StringIO(text), delimiter=delim)
    try:
        header = next(rd)
    except StopIteration:
        die("%s is empty" % path)
    hn = [norm_header(h) for h in header]
    idx = {}
    for field in list(dims) + list(need) + ["position"]:
        for a in ALIASES[field]:
            if a in hn:
                idx[field] = hn.index(a)
                break
    missing = [f for f in list(dims) + list(need) if f not in idx]
    if missing:
        die("%s: missing column(s) %s. Columns found: %s" % (path, ", ".join(missing), ", ".join(header)))
    for rec in rd:
        if not rec or all(not c.strip() for c in rec):
            continue
        try:
            r = {d: rec[idx[d]].strip() for d in dims}
            r["clicks"] = num(rec[idx["clicks"]]) if "clicks" in idx else 0.0
            r["impressions"] = num(rec[idx["impressions"]]) if "impressions" in idx else 0.0
            r["position"] = num(rec[idx["position"]], None) if "position" in idx else None
            r["_raw"] = {hn[i]: rec[i].strip() for i in range(min(len(hn), len(rec)))}
        except IndexError:
            skipped += 1
            continue
        rows.append(r)
    return rows, skipped


def load_qp(path, label, warnings):
    """Aggregate a query+page file into {(query, page): [clicks, impr, pos_weighted_sum]}."""
    rows, skipped = load_table(path, ("query", "page"))
    agg = {}
    hidden = 0
    for r in rows:
        q = norm_query(r["query"])
        p = r["page"].strip()
        if not p:
            skipped += 1
            continue
        if not q:
            hidden += 1
            continue
        a = agg.setdefault((q, p), [0.0, 0.0, 0.0])
        a[0] += r["clicks"]
        a[1] += r["impressions"]
        if r["position"] is not None:
            a[2] += r["position"] * r["impressions"]
    if skipped:
        warnings.append("%s: %d unreadable row(s) skipped." % (label, skipped))
    if hidden:
        warnings.append("%s: %d row(s) with an empty query were skipped. Search Console hides rare queries." % (label, hidden))
    if not agg:
        die("%s has no usable rows." % path)
    return agg


# ---------------------------------------------------------------- helpers

def fmt(n):
    return "{:,.0f}".format(n)


def fmt_pct(x, digits=0):
    if x is None:
        return "new"
    s = "{:.{d}f}%".format(abs(x) * 100, d=digits)
    return ("+" if x > 0 else (MINUS if x < 0 else "")) + s


def growth(b, a):
    if b <= 0:
        return None
    return (a - b) / b


def pos_of(rec):
    if not rec or rec[1] <= 0 or rec[2] <= 0:
        return None
    return rec[2] / rec[1]


def fmt_pos(p):
    return "n/a" if p is None else "{:.1f}".format(p)


def esc(s):
    return html.escape(str(s), quote=True)


def url_key(u):
    """Loose key used only to REPORT URL variants. Never used to merge."""
    s = urlsplit(u.strip())
    host = s.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = s.path.rstrip("/") or "/"
    return host + path + (("?" + s.query) if s.query else "")


def percentile(vals, q):
    vals = sorted(vals)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    f = int(k)
    c = min(f + 1, len(vals) - 1)
    return vals[f] + (vals[c] - vals[f]) * (k - f)


# ---------------------------------------------------------------- analysis

def group_stats(pages, ptot_b, ptot_a):
    """Totals, per-page median growth, and the same without the biggest page."""
    out = {"pages": len(pages)}
    for metric, i in (("clicks", 0), ("impressions", 1)):
        rows = [(p, ptot_b.get(p, [0, 0])[i], ptot_a.get(p, [0, 0])[i]) for p in pages]
        tb = sum(r[1] for r in rows)
        ta = sum(r[2] for r in rows)
        biggest = max(rows, key=lambda r: (r[2] - r[1], r[0]), default=None)
        gl = [growth(r[1], r[2]) for r in rows if r[1] > 0]
        med = statistics.median(gl) if gl else None
        rest = [r for r in rows if biggest and r[0] != biggest[0]]
        tb2, ta2 = sum(r[1] for r in rest), sum(r[2] for r in rest)
        gl2 = [growth(r[1], r[2]) for r in rest if r[1] > 0]
        out[metric] = {
            "before": tb, "after": ta, "growth": growth(tb, ta),
            "median_growth": med, "median_pages": len(gl),
            "biggest_page": biggest[0] if biggest else None,
            "biggest_gain": (biggest[2] - biggest[1]) if biggest else 0,
            "before_without_biggest": tb2, "after_without_biggest": ta2,
            "growth_without_biggest": growth(tb2, ta2),
            "median_growth_without_biggest": statistics.median(gl2) if gl2 else None,
        }
    return out


def build_ctr_curve(*aggs):
    """CTR by rounded position from the user's own rows: (low, mid, high) per position."""
    buckets = defaultdict(list)
    for agg in aggs:
        for rec in agg.values():
            p = pos_of(rec)
            if p is None or rec[1] <= 0:
                continue
            buckets[max(1, int(round(p)))].append((rec[1], rec[0]))
    curve = {}
    for pos, items in buckets.items():
        ti = sum(i for i, _ in items)
        tc = sum(c for _, c in items)
        if ti < 30:
            continue
        mid = tc / ti
        ctrs = [c / i for i, c in items if i >= 10]
        if len(ctrs) >= 5:
            lo, hi = percentile(ctrs, 0.25), percentile(ctrs, 0.75)
        else:
            lo, hi = mid * 0.75, mid * 1.25
        curve[pos] = (min(lo, mid), mid, max(hi, mid))
    return curve


def ctr_at(curve, pos):
    if pos is None or not curve:
        return None
    k = max(1, int(round(pos)))
    if k in curve:
        return curve[k]
    near = min(curve, key=lambda x: (abs(x - k), x))
    return curve[near]


def analyse(args, warnings):
    before = load_qp(args.before, "before file", warnings)
    after = load_qp(args.after, "after file", warnings)
    brand = [b.strip().lower() for b in (args.brand or "").split(",") if b.strip()]

    def is_brand(q):
        return any(b in q for b in brand)

    site = (args.site or "").strip()

    def full(u):
        u = u.strip()
        if site and u.startswith("/"):
            return urljoin(site.rstrip("/") + "/", u.lstrip("/")) if u != "/" else site.rstrip("/") + "/"
        return u

    # page totals (sum of the rows in the exports)
    ptot_b, ptot_a = defaultdict(lambda: [0.0, 0.0]), defaultdict(lambda: [0.0, 0.0])
    for (q, p), r in before.items():
        ptot_b[p][0] += r[0]
        ptot_b[p][1] += r[1]
    for (q, p), r in after.items():
        ptot_a[p][0] += r[0]
        ptot_a[p][1] += r[1]
    all_pages = sorted(set(ptot_b) | set(ptot_a))

    # URL variants: reported, never merged
    groups = defaultdict(list)
    for p in all_pages:
        groups[url_key(p)].append(p)
    variants = [sorted(v) for v in groups.values() if len(v) > 1]

    # fixes
    fixes = []
    fixed = set()
    if args.fixes:
        rows, _ = load_table(args.fixes, ("page", "date"), need=())
        for r in rows:
            d = parse_date(r["date"])
            if d is None:
                warnings.append("fixes file: could not read the date \"%s\". Use YYYY-MM-DD." % r["date"])
                continue
            what = ""
            for a in ALIASES["what"]:
                if a in r.get("_raw", {}):
                    what = r["_raw"][a]
                    break
            fixes.append({"date": d, "page": full(r["page"]), "what": what})
        fixes.sort(key=lambda f: (f["date"], f["page"]))
        fixed = {f["page"] for f in fixes}
        known = set(all_pages)
        for f in sorted(fixed - known):
            near = [p for p in all_pages if url_key(p) == url_key(f)]
            hint = " A near match exists in the data: %s. Fix the URL in fixes.csv if it is the same page." % near[0] if near else ""
            warnings.append("fixes file lists %s, which is not in the exports, so it is left out of the fixed group.%s" % (f, hint))
        fixed &= known
    fixed_pages = sorted(fixed)
    untouched_pages = [p for p in all_pages if p not in fixed]
    have_fixes = bool(fixed_pages)

    # which page should rank: map.csv or inferred
    mapping = {}
    inferred = True
    if args.map:
        rows, _ = load_table(args.map, ("keyword", "page"), need=())
        for r in rows:
            q = norm_query(r["keyword"])
            if q:
                mapping[q] = full(r["page"])
        inferred = False
    queries = sorted({q for q, _ in before} | {q for q, _ in after})
    intended = {}
    not_in_data = []
    if mapping:
        for q, p in mapping.items():
            if q in queries:
                intended[q] = p
            else:
                not_in_data.append(q)
        if not_in_data:
            warnings.append("%d keyword(s) in map.csv have no data in either export: %s." % (
                len(not_in_data), ", ".join(sorted(not_in_data)[:8]) + (" and more" if len(not_in_data) > 8 else "")))
        known = set(all_pages)
        for q, p in list(intended.items()):
            if p not in known:
                warnings.append("map.csv sends \"%s\" to %s, which is not in the exports. Check the exact URL." % (q, p))
    else:
        by_q = defaultdict(list)
        for (q, p), r in after.items():
            by_q[q].append((r[1], r[0], p))
        for q, lst in by_q.items():
            lst.sort(key=lambda t: (-t[0], -t[1], t[2]))
            intended[q] = lst[0][2]
        for q in queries:
            if q not in intended:
                by_b = [(before[(q2, p)][1], p) for (q2, p) in before if q2 == q]
                by_b.sort(key=lambda t: (-t[0], t[1]))
                if by_b:
                    intended[q] = by_b[0][1]

    # wins table: one row per query that has an intended page
    total_q_b = defaultdict(float)
    total_q_a = defaultdict(float)
    for (q, p), r in before.items():
        total_q_b[q] += r[1]
    for (q, p), r in after.items():
        total_q_a[q] += r[1]
    wins = []
    for q, p in intended.items():
        rb = before.get((q, p))
        ra = after.get((q, p))
        ib = rb[1] if rb else 0.0
        ia = ra[1] if ra else 0.0
        cb = rb[0] if rb else 0.0
        ca = ra[0] if ra else 0.0
        wins.append({
            "query": q, "page": p, "brand": is_brand(q),
            "fixed": p in fixed,
            "impr_before": ib, "impr_after": ia, "clicks_before": cb, "clicks_after": ca,
            "pos_before": pos_of(rb), "pos_after": pos_of(ra),
            "share_before": (ib / total_q_b[q]) if total_q_b[q] else None,
            "share_after": (ia / total_q_a[q]) if total_q_a[q] else None,
            "total_after": total_q_a[q],
            "other_pages_after": sorted(
                [pp for (qq, pp), rr in after.items() if qq == q and pp != p and rr[1] > 0],
                key=lambda pp: -after[(q, pp)][1])[:3],
        })
    wins.sort(key=lambda w: (w["brand"], -(w["impr_after"] - w["impr_before"]), w["query"]))

    # countries (after window)
    countries = defaultdict(lambda: defaultdict(float))
    country_note = None
    if args.after_countries:
        rows, sk = load_table(args.after_countries, ("query", "page", "country"), need=("impressions",))
        for r in rows:
            countries[(norm_query(r["query"]), r["page"].strip())][r["country"].strip().upper()] += r["impressions"]
        if not rows:
            country_note = "The country file had no rows."

    # top 20 on the right page (after window)
    top20 = []
    for w in wins:
        if w["pos_after"] is not None and w["pos_after"] <= 20 and w["impr_after"] > 0:
            c = countries.get((w["query"], w["page"]), {})
            tot = sum(c.values())
            top3 = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
            top20.append(dict(w, countries=[{"country": k, "impressions": v, "share": (v / tot if tot else 0)} for k, v in top3]))
    top20.sort(key=lambda w: (w["brand"], -w["impr_after"], w["query"]))
    top20_before = [w for w in wins if not w["brand"] and w["pos_before"] is not None
                    and w["pos_before"] <= 20 and w["impr_before"] > 0]
    top20_now = [w for w in top20 if not w["brand"]]

    # weekly
    weekly = None
    if args.pages_by_date:
        rows, sk = load_table(args.pages_by_date, ("page", "date"), need=("impressions",))
        try:
            rows_clicks, _ = load_table(args.pages_by_date, ("page", "date"), need=("clicks", "impressions"))
        except SystemExit:
            rows_clicks = None
        per_day = defaultdict(lambda: [0.0, 0.0, set()])
        bad = 0
        for r in (rows_clicks or rows):
            d = parse_date(r["date"])
            if d is None:
                bad += 1
                continue
            grp = "fixed" if r["page"].strip() in fixed else "untouched"
            wk = d - dt.timedelta(days=d.weekday())
            e = per_day[(wk, grp)]
            e[0] += r.get("clicks", 0.0)
            e[1] += r["impressions"]
            e[2].add(d)
        if bad:
            warnings.append("page+date file: %d row(s) with an unreadable date skipped." % bad)
        weeks = sorted({k[0] for k in per_day})
        if weeks:
            days_in = defaultdict(set)
            for (wk, g), e in per_day.items():
                days_in[wk] |= e[2]
            if len(weeks) > 2:
                for edge in (weeks[0], weeks[-1]):
                    if len(days_in[edge]) < 7:
                        weeks.remove(edge)
            series = {}
            for g in ("fixed", "untouched"):
                series[g] = [{"week": w.isoformat(), "clicks": per_day[(w, g)][0] if (w, g) in per_day else 0.0,
                              "impressions": per_day[(w, g)][1] if (w, g) in per_day else 0.0} for w in weeks]
            weekly = {"weeks": [w.isoformat() for w in weeks], "series": series}
        else:
            warnings.append("page+date file had no usable rows.")

    # groups
    allp = group_stats(all_pages, ptot_b, ptot_a)
    fixed_g = group_stats(fixed_pages, ptot_b, ptot_a) if have_fixes else None
    untouched_g = group_stats(untouched_pages, ptot_b, ptot_a) if (have_fixes and untouched_pages) else None
    focus = fixed_g if have_fixes else allp

    # CTR estimate
    est = None
    if args.signup_rate is not None or args.value_per_signup is not None:
        curve = build_ctr_curve(before, after)
        if not curve:
            warnings.append("Not enough rows with a position to build a CTR curve. The value estimate is skipped.")
        else:
            lo = hi = 0.0
            used = 0
            for w in wins:
                if w["brand"] or (have_fixes and not w["fixed"]):
                    continue
                ca = ctr_at(curve, w["pos_after"])
                cb = ctr_at(curve, w["pos_before"])
                a_lo, a_hi = (ca[0], ca[2]) if ca else (0, 0)
                b_lo, b_hi = (cb[0], cb[2]) if cb else (0, 0)
                lo += w["impr_after"] * a_lo - w["impr_before"] * b_hi
                hi += w["impr_after"] * a_hi - w["impr_before"] * b_lo
                used += 1
            sr = args.signup_rate if args.signup_rate is not None else None
            vps = args.value_per_signup
            est = {
                "searches_used": used, "extra_clicks_low": lo, "extra_clicks_high": hi,
                "signup_rate": sr, "value_per_signup": vps,
                "signups_low": lo * sr if sr is not None else None,
                "signups_high": hi * sr if sr is not None else None,
                "value_low": lo * sr * vps if (sr is not None and vps is not None) else None,
                "value_high": hi * sr * vps if (sr is not None and vps is not None) else None,
                "curve": {str(k): {"low": v[0], "mid": v[1], "high": v[2]} for k, v in sorted(curve.items())},
            }

    return {
        "brand_terms": brand, "site": site,
        "before_agg": before, "after_agg": after,
        "ptot_b": dict(ptot_b), "ptot_a": dict(ptot_a),
        "all_pages": all_pages, "fixed_pages": fixed_pages, "untouched_pages": untouched_pages,
        "have_fixes": have_fixes, "fixes": fixes, "variants": variants,
        "inferred": inferred, "wins": wins, "top20": top20,
        "top20_before_n": len(top20_before), "top20_now_n": len(top20_now),
        "have_countries": bool(args.after_countries), "country_note": country_note,
        "weekly": weekly, "all": allp, "fixed": fixed_g, "untouched": untouched_g, "focus": focus,
        "estimate": est,
    }


# ---------------------------------------------------------------- copy for the questions panel

def build_questions(R, args):
    qs = []
    scope = "the pages we worked on" if R["have_fixes"] else "all pages"
    foc = R["focus"]
    fi, fc = foc["impressions"], foc["clicks"]

    # 1: one page?
    gain = fi["after"] - fi["before"]
    if foc["pages"] == 0:
        a1 = "No pages to compare."
    elif gain <= 0:
        a1 = "There is no net impressions gain on %s, so there is nothing to credit to one page." % scope
    elif foc["pages"] == 1:
        a1 = "Only one page is in this group, so the whole gain is on that page."
    else:
        top = fi["biggest_gain"]
        share = top / gain if gain else 0
        a1 = ("The biggest page brings %s%% of the gain (%s of %s extra impressions). Without it, %s went from %s to %s (%s)." % (
            "{:.0f}".format(share * 100), fmt(top), fmt(gain), scope, fmt(fi["before_without_biggest"]),
            fmt(fi["after_without_biggest"]), fmt_pct(fi["growth_without_biggest"])))
        if share >= 0.5:
            a1 += " Most of the claim rests on one page, so lead with the rest."
        else:
            a1 += " The gain is spread across pages."
    qs.append(("Is it just one page?", a1))

    # 2: clicks
    cg = fc["after"] - fc["before"]
    ctr_b = fc["before"] / fi["before"] if fi["before"] else None
    ctr_a = fc["after"] / fi["after"] if fi["after"] else None
    a2 = "Clicks on %s went from %s to %s (%s), next to impressions from %s to %s (%s)." % (
        scope, fmt(fc["before"]), fmt(fc["after"]), fmt_pct(fc["growth"]), fmt(fi["before"]), fmt(fi["after"]), fmt_pct(fi["growth"]))
    if ctr_b is not None and ctr_a is not None:
        a2 += " Click rate moved from %.1f%% to %.1f%%." % (ctr_b * 100, ctr_a * 100)
    if fi["growth"] is not None and fc["growth"] is not None:
        if fc["growth"] < 0 < fi["growth"]:
            a2 += " Impressions rose but clicks fell. Say so before someone else does."
        elif fc["growth"] < fi["growth"] / 2 and fi["growth"] > 0:
            a2 += " Clicks grew much less than impressions. Position and titles are the next thing to look at."
    qs.append(("What about clicks?", a2))

    # 3: seasonality via control
    u = R["untouched"]
    if not R["have_fixes"]:
        a3 = "No fixes.csv was given, so there is no control group. Add one to answer this."
    elif not u:
        a3 = "Every page in the exports is marked as fixed, so there is no control group to compare with."
    else:
        ui, uc = u["impressions"], u["clicks"]
        fg, ug = fi["growth"], ui["growth"]
        a3 = "Untouched pages: impressions %s (%s to %s), clicks %s. Fixed pages: impressions %s, clicks %s." % (
            fmt_pct(ug), fmt(ui["before"]), fmt(ui["after"]), fmt_pct(uc["growth"]), fmt_pct(fg), fmt_pct(fc["growth"]))
        if fg is None or ug is None:
            a3 += " One group started from zero, so a percentage comparison is not possible."
        elif ug >= fg:
            a3 += " Untouched pages grew as much or more, so the fixes cannot be credited with this gain. It looks like a site wide or seasonal lift."
        else:
            diff = (fg - ug) * 100
            a3 += " Fixed pages grew %.0f points more than pages we left alone. Seasonality and site wide changes show up in both groups, so that gap is the part the work can claim." % diff
            fm, um = fi["median_growth"], ui["median_growth"]
            if fm is not None and um is not None and um >= fm:
                a3 += " The median page tells a weaker story: untouched median %s against fixed median %s." % (fmt_pct(um), fmt_pct(fm))
    qs.append(("Was it seasonal?", a3))
    return qs


def build_verdict(R):
    foc = R["focus"]
    fi, fc = foc["impressions"], foc["clicks"]
    s = "%s: impressions %s to %s (%s), clicks %s to %s (%s)." % (
        "Pages we worked on" if R["have_fixes"] else "All pages",
        fmt(fi["before"]), fmt(fi["after"]), fmt_pct(fi["growth"]),
        fmt(fc["before"]), fmt(fc["after"]), fmt_pct(fc["growth"]))
    u = R["untouched"]
    if R["have_fixes"] and u:
        ug, fg = u["impressions"]["growth"], fi["growth"]
        if fg is not None and ug is not None:
            if ug >= fg:
                s += " Untouched pages grew as much (%s), so this is not proof the work caused it." % fmt_pct(ug)
            else:
                s += " Untouched pages: %s." % fmt_pct(ug)
    return s


# ---------------------------------------------------------------- HTML

CSS = """
:root{color-scheme:only light;--ink:#14213d;--mut:#55627a;--blue:#1a56db;--soft:#eef3fd;--line:#d9e2f2;--good:#0b7a4b;--bad:#b42318}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:#fff;color:var(--ink);font:16px/1.55 Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:var(--blue)}
main{max-width:1180px;margin:0 auto;padding:0 max(5vw,16px) 64px}
h1,h2,h3{line-height:1.15;letter-spacing:-.02em;margin:0}
h2{font-size:clamp(22px,2.4vw,28px);margin:44px 0 8px}
h3{font-size:17px;margin:22px 0 8px}
.intro,.src{color:var(--mut);margin:0 0 12px;max-width:80ch}
.hero{background:var(--blue);color:#fff;margin:0 calc(-1*max(5vw,16px));padding:clamp(28px,4vw,48px) max(5vw,16px)}
.hero h1{font-size:clamp(26px,3.4vw,40px)}
.hero .lead{color:#f2f7ff;font-size:18px;margin:12px 0 0;max-width:90ch}
.hero .src{color:#e4eeff;font-size:13px;margin:18px 0 0}
.sum{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:22px 0;margin-top:24px}
.sum div{padding:0 18px;border-left:1px solid rgba(255,255,255,.3)}.sum div:nth-child(odd){padding-left:0;border-left:0}
.sum b{display:block;font-size:clamp(26px,2.8vw,36px);line-height:1.1;font-variant-numeric:tabular-nums}
.sum div{font-size:15px;font-weight:600}.sum small{display:block;font-size:13px;font-weight:400;color:#e4eeff;margin-top:4px}
@media(min-width:1200px){.sum{grid-template-columns:repeat(4,minmax(0,1fr))}.sum b{font-size:clamp(24px,2.2vw,32px)}.sum div:nth-child(odd){padding-left:18px;border-left:1px solid rgba(255,255,255,.3)}.sum div:first-child{padding-left:0;border-left:0}}
@media(max-width:520px){.sum{grid-template-columns:1fr}.sum div{padding-left:0;border-left:0}}
.views{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:18px 0 0}
.views span{color:#e4eeff;font-size:14px;margin-right:4px}
.views button{font:inherit;font-size:14px;border:1px solid rgba(255,255,255,.7);background:transparent;color:#fff;padding:8px 14px;border-radius:8px;cursor:pointer}
.views button[aria-pressed=true]{background:#fff;border-color:#fff;color:var(--blue);font-weight:700}
.views .pr{margin-left:auto}
.qa{display:grid;grid-template-columns:repeat(auto-fit,minmax(18rem,1fr));gap:12px;margin:12px 0}
.qa div{background:var(--soft);border-radius:12px;padding:16px 18px}
.qa h3{margin:0 0 6px;font-size:16px}.qa p{margin:0;font-size:15px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);font-size:14px}
th{text-align:left;font-size:12px;color:var(--mut);font-weight:700;border-bottom:2px solid var(--line);padding:10px;vertical-align:bottom}
td{border-bottom:1px solid var(--line);padding:10px;vertical-align:top}tr:last-child td{border-bottom:0}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.wrap{overflow-x:auto}
code{font-size:12.5px;overflow-wrap:anywhere}
.up{color:var(--good);font-weight:700}.down{color:var(--bad);font-weight:700}
.tag{display:inline-block;font-size:12px;padding:1px 8px;border-radius:99px;background:var(--soft);color:var(--mut)}
.note{background:#fff8e6;border:1px solid #f1dfa6;border-radius:10px;padding:12px 16px;margin:12px 0;font-size:15px}
.est{background:var(--soft);border-radius:12px;padding:16px 18px;margin:12px 0}
.bar{height:14px;background:var(--line);border-radius:99px;overflow:hidden;margin:8px 0;max-width:420px}.bar i{display:block;height:100%;background:var(--blue)}
.chart{width:100%;height:auto;border:1px solid var(--line);border-radius:12px;background:#fff}
.chart text{font:11px Inter,system-ui,sans-serif;fill:#55627a}
.legend{display:flex;gap:18px;font-size:14px;margin:6px 0}.legend i{display:inline-block;width:18px;height:4px;border-radius:2px;margin-right:6px;vertical-align:middle}
.how h3{margin-top:18px}.how p{margin:4px 0;font-size:15px;max-width:95ch}
ul.plain{margin:6px 0;padding-left:20px;font-size:15px}
.sec{display:none}
body.v1 .l1,body.v2 .l1,body.v2 .l2,body.v3 .l1,body.v3 .l2,body.v3 .l3{display:block}
body.v1 .l1.flex,body.v2 .l1.flex{display:grid}
.more{display:none}body.v3 .more{display:table-row}
footer{margin-top:48px;color:var(--mut);font-size:13px}
@media print{
 @page{margin:12mm}
 body{font-size:12px}
 .views,nav{display:none}
 .hero{padding:16px 12mm;-webkit-print-color-adjust:exact;print-color-adjust:exact}
 .hero h1{font-size:22px}.hero .lead{font-size:13px}.sum b{font-size:24px}
 h2{margin:16px 0 6px;font-size:16px}
 .qa div,.est,.note{-webkit-print-color-adjust:exact;print-color-adjust:exact}
 .qa p{font-size:11.5px}
 body.v1 footer{display:none}
 table,.qa div,.chart{break-inside:avoid}
}
"""

JS = """
(function(){
 var b=document.body,btns=document.querySelectorAll('.views button[data-v]');
 function set(v){b.className='v'+v;btns.forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-v')==v?'true':'false');});
  try{history.replaceState(null,'','#v'+v);}catch(e){}}
 btns.forEach(function(x){x.addEventListener('click',function(){set(x.getAttribute('data-v'));});});
 var m=/#v([123])/.exec(location.hash);set(m?m[1]:'1');
 var p=document.getElementById('printbtn');if(p)p.addEventListener('click',function(){window.print();});
})();
"""


def gcls(x):
    if x is None:
        return ""
    return "up" if x > 0 else ("down" if x < 0 else "")


def short_url_fn(pages):
    hosts = {(urlsplit(p).scheme, urlsplit(p).netloc) for p in pages}
    if len(hosts) == 1:
        def f(u):
            s = urlsplit(u)
            return (s.path or "/") + (("?" + s.query) if s.query else "")
        return f
    return lambda u: u


def render_chart(R):
    w = R["weekly"]
    if not w or len(w["weeks"]) < 2:
        return None
    weeks = [dt.date.fromisoformat(x) for x in w["weeks"]]
    have_fixes = R["have_fixes"]
    groups = ["fixed", "untouched"] if have_fixes else ["untouched"]
    first_fix = min((f["date"] for f in R["fixes"]), default=None)
    if have_fixes and first_fix:
        pre = [i for i, d in enumerate(weeks) if d < first_fix][-8:]
    else:
        pre = []
    if not pre:
        pre = list(range(min(4, len(weeks))))
    idx = {}
    for g in groups:
        vals = [x["impressions"] for x in w["series"][g]]
        base = sum(vals[i] for i in pre) / len(pre)
        base = base if base > 0 else 1.0
        idx[g] = [v / base * 100 for v in vals]
    W, H, ml, mr, mt, mb = 920, 300, 54, 20, 30, 40
    ymax = max(max(v) for v in idx.values())
    ymax = max(120, ymax * 1.08)
    ymin = 0

    def X(i):
        return ml + (W - ml - mr) * (i / (len(weeks) - 1))

    def Y(v):
        return mt + (H - mt - mb) * (1 - (v - ymin) / (ymax - ymin))

    parts = ['<svg class="chart" viewBox="0 0 %d %d" role="img" aria-label="Weekly impressions index, fixed pages against untouched pages">' % (W, H)]
    step = max(1, int(ymax // 5 // 10 * 10) or 10)
    t = 0
    while t <= ymax:
        parts.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="#e5ebf5"/>' % (ml, W - mr, Y(t), Y(t)))
        parts.append('<text x="%d" y="%.1f" text-anchor="end">%d</text>' % (ml - 6, Y(t) + 4, t))
        t += step
    parts.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="#9aa8c2" stroke-dasharray="2 3"/>' % (ml, W - mr, Y(100), Y(100)))
    lab_every = max(1, len(weeks) // 8)
    for i, d in enumerate(weeks):
        if i % lab_every == 0:
            parts.append('<text x="%.1f" y="%d" text-anchor="middle">%s</text>' % (X(i), H - 16, d.strftime("%d %b")))
    colors = {"fixed": "#1a56db", "untouched": "#8a96ab"}
    names = {"fixed": "Pages we worked on", "untouched": "Untouched pages" if have_fixes else "All pages"}
    for g in groups:
        pts = " ".join("%.1f,%.1f" % (X(i), Y(v)) for i, v in enumerate(idx[g]))
        sw = 3 if g == "fixed" else 2
        parts.append('<polyline fill="none" stroke="%s" stroke-width="%d" stroke-linejoin="round" points="%s"/>' % (colors[g], sw, pts))
        for i, v in enumerate(idx[g]):
            raw = w["series"][g][i]["impressions"]
            parts.append('<circle cx="%.1f" cy="%.1f" r="3" fill="%s"><title>%s, week of %s: %s impressions (index %.0f)</title></circle>' % (
                X(i), Y(v), colors[g], esc(names[g]), weeks[i].isoformat(), fmt(raw), v))
    # fix markers
    lo, hi = weeks[0], weeks[-1] + dt.timedelta(days=6)
    outside = 0
    for n, f in enumerate(R["fixes"], 1):
        if not (lo <= f["date"] <= hi):
            outside += 1
            continue
        frac = (f["date"] - lo).days / max(1, (weeks[-1] - lo).days)
        frac = min(1.0, max(0.0, frac))
        x = ml + (W - ml - mr) * frac
        parts.append('<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke="#d97706" stroke-dasharray="4 3"/>' % (x, x, mt - 6, H - mb))
        parts.append('<circle cx="%.1f" cy="%d" r="8" fill="#d97706"/><text x="%.1f" y="%d" text-anchor="middle" style="fill:#fff;font-weight:700">%d</text>' % (x, mt - 12, x, mt - 8, n))
    parts.append("</svg>")
    leg = '<div class="legend">%s</div>' % "".join(
        '<span><i style="background:%s"></i>%s</span>' % (colors[g], esc(names[g])) for g in groups)
    return "".join(parts) + leg, outside


def table(headers, rows, numeric=()):
    th = "".join('<th class="%s">%s</th>' % ("n" if i in numeric else "", esc(h)) for i, h in enumerate(headers))
    return '<div class="wrap"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (th, "".join(rows))


def how_to_check(R, args):
    be, ae = args.before_label, args.after_label
    out = []
    base = "In Search Console open Performance, Search results. Set the date range to the %s window, then use Compare to add the %s window. Turn on Clicks, Impressions and Average position."
    fx = R["fixed_pages"]
    rx = "^(" + "|".join(re.escape(p) for p in fx) + ")$"
    out.append(("Fixed against untouched", [
        base % (be, ae),
        "Add a Page filter, choose Custom (regex), and paste the regex below. Read the totals at the top of the chart. Then change the filter to Doesn't match regex for the untouched group."
        if fx else "No fixes.csv was given, so this table is not shown. Without the filter the totals at the top are all pages.",
        ("Regex for the fixed pages: <code>%s</code>" % esc(rx)) if fx and len(rx) <= 3500 else
        ("The regex for the fixed pages is longer than Search Console allows. Check the group in two or three batches." if fx else ""),
        "The totals in this report add up the rows of your query and page export. Search Console hides rare queries, so the totals at the top of the Performance report are a little higher. Compare the change in percent, not the raw number.",
    ]))
    out.append(("Searches on the right page and top 20", [
        base % (be, ae),
        "Add a Page filter, choose URL exactly, and paste the page from the row. Open the Queries tab, then add a Query filter with the search from the row. The Position column shows the average. Positions are averages, so one search can sit at 7 for some people and 12 for others.",
        "To see which other pages answer the same search, remove the Page filter and keep the Query filter, then open the Pages tab.",
    ]))
    out.append(("Top 3 countries", [
        "Use the %s window only. Filter Page by URL exactly and Query exactly as above, then open the Countries tab. The report lists the three countries with the most impressions." % ae,
    ]))
    out.append(("Weekly chart", [
        "Open Performance, set the date range to the full period, filter Page with the same regex as above, and read the chart. Search Console shows days. This report adds them into weeks that start on Monday. Fix dates come from fixes.csv.",
    ]))
    if R["estimate"]:
        out.append(("Value estimate", [
            "This is a model, not something you can read off Search Console. The click rate for each position comes from your own exports (clicks divided by impressions, grouped by rounded position). Check the curve in report.json under estimate, curve.",
        ]))
    return out


def render_html(R, args):
    foc = R["focus"]
    fi, fc = foc["impressions"], foc["clicks"]
    allpages = R["all_pages"]
    short = short_url_fn(allpages + [w["page"] for w in R["wins"]])
    qa = build_questions(R, args)
    verdict = build_verdict(R)
    u = R["untouched"]

    def page_cell(p):
        return '<code title="%s">%s</code>' % (esc(p), esc(short(p)))

    title = args.title or "SEO wins report"
    p = []
    p.append('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">')
    p.append("<title>%s</title><style>%s</style></head><body class=\"v1\"><main>" % (esc(title), CSS))

    # hero
    p.append('<section class="hero sec l1"><h1>%s</h1><p class="lead">%s</p>' % (esc(title), esc(verdict)))
    sc = "Pages we worked on" if R["have_fixes"] else "All pages"
    tiles = []
    tiles.append('<div><b>%s to %s</b>%s impressions<small>%s%s</small></div>' % (
        fmt(fi["before"]), fmt(fi["after"]), esc(sc), esc(fmt_pct(fi["growth"])),
        esc(" (untouched: %s)" % fmt_pct(u["impressions"]["growth"])) if u else ""))
    tiles.append('<div><b>%s to %s</b>%s clicks<small>%s%s</small></div>' % (
        fmt(fc["before"]), fmt(fc["after"]), esc(sc), esc(fmt_pct(fc["growth"])),
        esc(" (untouched: %s)" % fmt_pct(u["clicks"]["growth"])) if u else ""))
    t20 = "%d to %d" % (R["top20_before_n"], R["top20_now_n"])
    tsub = "searches on the right page in the top 20"
    if args.target:
        tsub += ", target %d" % args.target
    tiles.append('<div><b>%s</b>%s<small>%s</small></div>' % (esc(t20), esc(tsub), "brand searches not counted"))
    if u and fi["median_growth"] is not None and u["impressions"]["median_growth"] is not None:
        tiles.append('<div><b>%s</b>median page growth<small>untouched median: %s</small></div>' % (
            esc(fmt_pct(fi["median_growth"])), esc(fmt_pct(u["impressions"]["median_growth"]))))
    elif R["estimate"] and R["estimate"]["extra_clicks_high"] is not None:
        e = R["estimate"]
        tiles.append('<div><b>%s to %s</b>estimated extra clicks<small>an estimate, see the value section</small></div>' % (
            fmt(max(0, e["extra_clicks_low"])), fmt(max(0, e["extra_clicks_high"]))))
    else:
        tiles.append('<div><b>%d</b>pages in the report<small>%d worked on</small></div>' % (len(allpages), len(R["fixed_pages"])))
    p.append('<div class="sum">%s</div>' % "".join(tiles))
    p.append('<p class="src">%s window against %s window. Source: Google Search Console exports. Every figure is the sum of exported rows. See How to check.</p>' % (
        esc(args.before_label), esc(args.after_label)))
    p.append('<div class="views noprint"><span>Reader view</span>'
             '<button type="button" data-v="1" aria-pressed="true">Boss</button>'
             '<button type="button" data-v="2" aria-pressed="false">Marketing lead</button>'
             '<button type="button" data-v="3" aria-pressed="false">SEO team</button>'
             '<button type="button" class="pr" id="printbtn">Print or save as PDF</button></div>')
    p.append("</section>")

    # notes
    if R["inferred"]:
        p.append('<div class="note sec l1"><b>No map.csv was given.</b> The right page for each search is the page with the most impressions in the %s window. '
                 'That makes the "right page" a result of the data, not a plan. Add a map.csv (keyword,page) to measure against the pages you meant to rank.</div>' % esc(args.after_label))
    if not R["have_fixes"]:
        p.append('<div class="note sec l1"><b>No fixes.csv was given.</b> Every page is treated as one group, so there is no control group and no fix dates on the chart.</div>')

    # questions
    p.append('<section class="sec l1"><h2>Questions management will ask</h2><div class="qa">')
    for q, a in qa:
        p.append("<div><h3>%s</h3><p>%s</p></div>" % (esc(q), esc(a)))
    p.append("</div></section>")

    # target
    if args.target:
        n = R["top20_now_n"]
        pct = min(100, n / args.target * 100) if args.target else 0
        if n >= args.target:
            line = "%d searches are on the right page in the top 20 (average position), past the target of %d." % (n, args.target)
            foot = "Target reached."
        else:
            line = "%d of %d searches are on the right page in the top 20 (average position)." % (n, args.target)
            foot = "%.0f%% of the target." % pct
        p.append('<section class="sec l1"><h2>Target progress</h2><p class="intro">%s Brand searches are not counted.</p>'
                 '<div class="bar"><i style="width:%.0f%%"></i></div><p class="intro">%s</p></section>' % (line, pct, foot))

    # chart
    ch = render_chart(R)
    p.append('<section class="sec l1"><h2>Week by week, with the dates of the work</h2>')
    if ch:
        svg, outside = ch
        p.append('<p class="intro">Weekly impressions, indexed so 100 is the average week before the first fix. Orange numbers mark fix dates (listed below).%s</p>' %
                 (" %d fix date(s) fall outside the chart range." % outside if outside else ""))
        p.append(svg)
    else:
        p.append('<p class="intro">No weekly chart. Pass <code>--pages-by-date</code> (page, date, clicks, impressions) to add it.</p>')
    if R["fixes"]:
        rows = ["<tr><td class=\"n\">%d</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            i, esc(f["date"].isoformat()), page_cell(f["page"]), esc(f["what"])) for i, f in enumerate(R["fixes"], 1)]
        p.append('<div class="sec l2">%s</div>' % table(["#", "Date", "Page", "What was done"], rows, numeric=(0,)))
    p.append("</section>")

    # fixed vs untouched
    p.append('<section class="sec l2"><h2>Fixed pages against untouched pages</h2>')
    if R["have_fixes"]:
        p.append('<p class="intro">Untouched pages are the control group. If they grew as much, the work did not cause the gain. '
                 'Each group is shown in total and as the median page, with and without its single biggest page.</p>')
        rows = []
        for name, g in (("Fixed", R["fixed"]), ("Untouched", u)):
            if not g:
                continue
            for metric in ("impressions", "clicks"):
                m = g[metric]
                rows.append("<tr><td>%s</td><td>%s</td><td class=\"n\">%d</td><td class=\"n\">%s to %s</td><td class=\"n %s\">%s</td><td class=\"n %s\">%s</td>"
                            "<td class=\"n %s\">%s</td><td class=\"n %s\">%s</td></tr>" % (
                                name, metric.capitalize(), g["pages"], fmt(m["before"]), fmt(m["after"]),
                                gcls(m["growth"]), esc(fmt_pct(m["growth"])),
                                gcls(m["median_growth"]), esc(fmt_pct(m["median_growth"])),
                                gcls(m["growth_without_biggest"]), esc(fmt_pct(m["growth_without_biggest"])),
                                gcls(m["median_growth_without_biggest"]), esc(fmt_pct(m["median_growth_without_biggest"]))))
        p.append(table(["Group", "Metric", "Pages", "Total", "Total growth", "Median page", "Total without biggest page", "Median without biggest page"],
                       rows, numeric=(2, 3, 4, 5, 6, 7)))
        p.append('<p class="src">Median page uses pages that had traffic before. A page that started at zero shows as new and is left out of the median. '
                 'Biggest page is the one with the largest gain in that metric. Fixed: %d. Untouched: %d.</p>' % (len(R["fixed_pages"]), len(R["untouched_pages"])))
        if u:
            fg, ug = fi["growth"], u["impressions"]["growth"]
            if fg is not None and ug is not None and ug >= fg:
                p.append('<div class="note"><b>Untouched pages grew as much as the fixed pages</b> (%s against %s in impressions). Do not present this as an SEO win.</div>' % (esc(fmt_pct(ug)), esc(fmt_pct(fg))))
    else:
        p.append('<p class="intro">Add <code>--fixes fixes.csv</code> (date, page, what) to compare worked on pages with untouched pages.</p>')
    p.append("</section>")

    # wins table
    p.append('<section class="sec l2"><h2>Searches that now land on the right page</h2>')
    p.append('<p class="intro">For each search, how many impressions went to the right page, before and after. Share is the right page\'s part of all impressions for that search. Brand searches are at the bottom.</p>')
    rows = []
    for i, wn in enumerate(R["wins"][:200]):
        cls = ' class="more"' if i >= 15 else ""
        d = wn["impr_after"] - wn["impr_before"]
        rows.append("<tr%s><td>%s%s</td><td>%s</td><td class=\"n\">%s to %s</td><td class=\"n\">%s to %s</td><td class=\"n\">%s to %s</td><td class=\"n\">%s to %s</td></tr>" % (
            cls, esc(wn["query"]), ' <span class="tag">brand</span>' if wn["brand"] else "", page_cell(wn["page"]),
            fmt(wn["impr_before"]), fmt(wn["impr_after"]), fmt(wn["clicks_before"]), fmt(wn["clicks_after"]),
            fmt_pos(wn["pos_before"]), fmt_pos(wn["pos_after"]),
            "n/a" if wn["share_before"] is None else "%.0f%%" % (wn["share_before"] * 100),
            "n/a" if wn["share_after"] is None else "%.0f%%" % (wn["share_after"] * 100)))
    if rows:
        p.append(table(["Search", "Right page", "Impressions", "Clicks", "Position", "Share on right page"], rows, numeric=(2, 3, 4, 5)))
        if len(R["wins"]) > 15:
            p.append('<p class="src">The first 15 searches show here. The SEO team view shows up to 200. All of them are in report.json.</p>')
    else:
        p.append('<p class="intro">No searches matched.</p>')
    p.append("</section>")

    # top 20
    p.append('<section class="sec l2"><h2>Top 20 rankings on the right page</h2>')
    p.append('<p class="intro">Searches where the right page averages position 20 or better in the %s window.%s</p>' % (
        esc(args.after_label), " Top 3 countries come from the country file, by impressions." if R["have_countries"] else " Add <code>--after-countries</code> to see the top 3 countries for each."))
    rows = []
    for i, wn in enumerate(R["top20"][:200]):
        cls = ' class="more"' if i >= 20 else ""
        cc = ", ".join("%s %.0f%%" % (c["country"], c["share"] * 100) for c in wn["countries"]) if R["have_countries"] else ""
        cells = "<td>%s%s</td><td>%s</td><td class=\"n\">%s</td><td class=\"n\">%s to %s</td><td class=\"n\">%s</td>" % (
            esc(wn["query"]), ' <span class="tag">brand</span>' if wn["brand"] else "", page_cell(wn["page"]),
            fmt(wn["impr_after"]), fmt_pos(wn["pos_before"]), fmt_pos(wn["pos_after"]), fmt(wn["clicks_after"]))
        if R["have_countries"]:
            cells += "<td>%s</td>" % (esc(cc) if cc else "n/a")
        rows.append("<tr%s>%s</tr>" % (cls, cells))
    heads = ["Search", "Right page", "Impressions", "Position", "Clicks"] + (["Top 3 countries"] if R["have_countries"] else [])
    if rows:
        p.append(table(heads, rows, numeric=(2, 3, 4)))
    else:
        p.append('<p class="intro">No search averages position 20 or better on its right page.</p>')
    if R["country_note"]:
        p.append('<p class="src">%s</p>' % esc(R["country_note"]))
    p.append("</section>")

    # value estimate
    e = R["estimate"]
    if e:
        p.append('<section class="sec l2"><h2>Value estimate</h2><div class="est">')
        p.append('<p><b>This is an estimate, not a measurement.</b> It uses the click rate at each position taken from your own exports, applied to impressions on the right page, for %d searches%s. '
                 'The low figure pairs the low curve after with the high curve before. The high figure does the reverse.</p>' % (
                     e["searches_used"], " on pages we worked on" if R["have_fixes"] else ""))
        p.append("<p>Extra clicks: <b>%s to %s</b> in the %s window." % (fmt(e["extra_clicks_low"]), fmt(e["extra_clicks_high"]), esc(args.after_label)))
        if e["signups_low"] is not None:
            p.append(" Sign ups at %.1f%%: <b>%s to %s</b>." % (e["signup_rate"] * 100, "{:,.1f}".format(e["signups_low"]), "{:,.1f}".format(e["signups_high"])))
        if e["value_low"] is not None:
            p.append(" Value at %s each: <b>%s to %s</b>." % (fmt(e["value_per_signup"]), fmt(e["value_low"]), fmt(e["value_high"])))
        p.append("</p></div></section>")

    # how to check
    p.append('<section class="sec l3 how"><h2>How to check</h2><p class="intro">Every table can be rebuilt by hand in Search Console. Here is the exact filter for each.</p>')
    for head, lines in how_to_check(R, args):
        p.append("<h3>%s</h3>" % esc(head))
        for ln in lines:
            if ln:
                p.append("<p>%s</p>" % (ln if ln.startswith("Regex for") else esc(ln)))
    p.append("</section>")

    # data notes
    p.append('<section class="sec l3"><h2>Data notes</h2><ul class="plain">')
    p.append("<li>Pages are matched by exact URL. Trailing slash, www and http variants are never merged.</li>")
    p.append("<li>%d pages in the exports. %d fixed, %d untouched.</li>" % (len(allpages), len(R["fixed_pages"]), len(R["untouched_pages"])))
    for v in R["variants"]:
        p.append("<li>These URLs look like the same page but are counted separately: %s.</li>" % esc("; ".join(v)))
    for wmsg in R.get("warnings", []):
        p.append("<li>%s</li>" % esc(wmsg))
    p.append("</ul></section>")

    p.append("<footer>Made with seo-wins-report %s. Runs offline. No data leaves your computer.</footer>" % VERSION)
    p.append("</main><script>%s</script></body></html>" % JS)
    return "".join(p)


# ---------------------------------------------------------------- JSON

def to_json(R, args, questions, verdict):
    def g(x):
        return x

    def win(w):
        return {k: v for k, v in w.items()}

    return {
        "version": VERSION,
        "title": args.title,
        "windows": {"before": args.before_label, "after": args.after_label},
        "verdict": verdict,
        "right_page_inferred": R["inferred"],
        "pages": {"all": len(R["all_pages"]), "fixed": R["fixed_pages"], "untouched": R["untouched_pages"]},
        "fixes": [{"date": f["date"].isoformat(), "page": f["page"], "what": f["what"]} for f in R["fixes"]],
        "url_variants_kept_separate": R["variants"],
        "groups": {"all": R["all"], "fixed": R["fixed"], "untouched": R["untouched"]},
        "questions": [{"question": q, "answer": a} for q, a in questions],
        "searches_on_right_page": [win(w) for w in R["wins"]],
        "top20": [win(w) for w in R["top20"]],
        "top20_counts": {"before": R["top20_before_n"], "after": R["top20_now_n"], "target": args.target},
        "weekly": R["weekly"],
        "estimate": R["estimate"],
        "notes": R.get("warnings", []),
    }


# ---------------------------------------------------------------- main

def build_parser():
    ap = argparse.ArgumentParser(
        description="Turn Search Console exports into a one file HTML wins report.")
    ap.add_argument("--before", required=True, help="query+page export for the BEFORE window (CSV or API JSON)")
    ap.add_argument("--after", required=True, help="query+page export for the AFTER window (CSV or API JSON)")
    ap.add_argument("--map", help="map.csv: keyword,page. Which page should rank for which search")
    ap.add_argument("--fixes", help="fixes.csv: date,page,what. Pages listed here are the fixed group")
    ap.add_argument("--after-countries", help="query+page+country export for the AFTER window")
    ap.add_argument("--pages-by-date", help="page+date export (clicks, impressions) for the weekly chart")
    ap.add_argument("--brand", help="comma separated brand terms. Brand searches go at the bottom")
    ap.add_argument("--site", help="base URL, such as https://example.com. Lets map.csv and fixes.csv use paths")
    ap.add_argument("--target", type=int, help="target number of searches on the right page in the top 20")
    ap.add_argument("--signup-rate", type=float, help="share of clicks that become sign ups, such as 0.02")
    ap.add_argument("--value-per-signup", type=float, help="value of one sign up, for the estimate")
    ap.add_argument("--title", default="SEO wins report")
    ap.add_argument("--before-label", default="before", help="name of the before window, such as 'Jan to Mar'")
    ap.add_argument("--after-label", default="after", help="name of the after window")
    ap.add_argument("--out", default=".", help="output folder (default: current folder)")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    for name in ("signup_rate",):
        v = getattr(args, name)
        if v is not None and v > 1:
            args.signup_rate = v / 100.0
    warnings = []
    R = analyse(args, warnings)
    R["warnings"] = warnings
    questions = build_questions(R, args)
    verdict = build_verdict(R)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.html").write_text(render_html(R, args), encoding="utf-8")
    (out / "report.json").write_text(json.dumps(to_json(R, args, questions, verdict), indent=2, default=str), encoding="utf-8")
    print("Wrote %s and %s" % (out / "report.html", out / "report.json"))
    print(verdict)
    for w in warnings:
        print("note: " + w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
