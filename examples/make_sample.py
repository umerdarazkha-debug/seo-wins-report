#!/usr/bin/env python3
"""Builds the made-up sample files for a fictional scheduling app on example.com.

    python examples/make_sample.py

Every number here is invented. Nothing comes from a real site.
"""
import csv
import datetime as dt
import random
from pathlib import Path

random.seed(7)
HERE = Path(__file__).resolve().parent
SITE = "https://example.com"

# page, title of the work, fixed?, (before weekly impressions, after weekly impressions) scale
PAGES = {
    "/": ("home", False, 1.0),
    "/pricing/": ("pricing", False, 1.05),
    "/blog/meeting-scheduler-guide/": ("guide", True, 2.4),
    "/blog/time-zone-meeting-planner/": ("tz", True, 1.7),
    "/blog/team-availability-calendar/": ("avail", True, 1.45),
    "/blog/booking-page-examples/": ("booking", True, 1.3),
    "/blog/reduce-no-shows/": ("noshow", True, 0.95),
    "/blog/calendar-sync-tips/": ("sync", False, 1.08),
    "/blog/remote-team-rituals/": ("rituals", False, 1.1),
    "/blog/interview-scheduling/": ("interview", False, 1.04),
    "/features/group-polls/": ("polls", False, 1.12),
    "/features/reminders/": ("reminders", False, 1.0),
}

# query, intended page, brand?
QUERIES = [
    ("example scheduler", "/", True),
    ("meeting scheduler", "/blog/meeting-scheduler-guide/", False),
    ("how to schedule a meeting", "/blog/meeting-scheduler-guide/", False),
    ("meeting scheduling tips", "/blog/meeting-scheduler-guide/", False),
    ("best meeting scheduler app", "/blog/meeting-scheduler-guide/", False),
    ("time zone meeting planner", "/blog/time-zone-meeting-planner/", False),
    ("meeting time across time zones", "/blog/time-zone-meeting-planner/", False),
    ("world clock meeting planner", "/blog/time-zone-meeting-planner/", False),
    ("team availability calendar", "/blog/team-availability-calendar/", False),
    ("see team availability", "/blog/team-availability-calendar/", False),
    ("shared team calendar", "/blog/team-availability-calendar/", False),
    ("booking page examples", "/blog/booking-page-examples/", False),
    ("online booking page", "/blog/booking-page-examples/", False),
    ("appointment booking page design", "/blog/booking-page-examples/", False),
    ("reduce no shows", "/blog/reduce-no-shows/", False),
    ("appointment reminder text", "/blog/reduce-no-shows/", False),
    ("scheduler pricing", "/pricing/", False),
    ("calendar sync not working", "/blog/calendar-sync-tips/", False),
    ("sync two calendars", "/blog/calendar-sync-tips/", False),
    ("remote team rituals", "/blog/remote-team-rituals/", False),
    ("interview scheduling template", "/blog/interview-scheduling/", False),
    ("group poll for meeting time", "/features/group-polls/", False),
    ("automatic meeting reminders", "/features/reminders/", False),
]

# secondary pages that also show for some queries
SECOND = {
    "meeting scheduler": "/features/group-polls/",
    "how to schedule a meeting": "/blog/interview-scheduling/",
    "online booking page": "/pricing/",
    "see team availability": "/blog/calendar-sync-tips/",
}


def position(base, boost):
    return max(1.0, base - boost + random.uniform(-0.6, 0.6))


def ctr(pos):
    table = {1: .28, 2: .15, 3: .10, 4: .07, 5: .05, 6: .04, 7: .03, 8: .025, 9: .02, 10: .017}
    return table.get(int(round(pos)), 0.008 if pos < 20 else 0.003)


qp_before, qp_after, qpc = [], [], []
COUNTRIES = [("USA", .45), ("GBR", .2), ("IND", .15), ("CAN", .1), ("AUS", .1)]

for q, page, brand in QUERIES:
    scale = PAGES[page][2]
    fixed = PAGES[page][1]
    base_pos = random.uniform(9, 24) if fixed else random.uniform(5, 14)
    boost = random.uniform(2, 5) if fixed else random.uniform(-0.5, 0.5)
    impr_b = random.randint(120, 900)
    if brand:
        impr_b, base_pos, boost = 1500, 1.2, 0
    impr_a = int(impr_b * scale * random.uniform(0.9, 1.15)) if not fixed else int(impr_b * scale * random.uniform(1.0, 1.5))
    pb, pa = position(base_pos, 0), position(base_pos, boost)
    cb, ca = int(impr_b * ctr(pb)), int(impr_a * ctr(pa))
    qp_before.append([q, SITE + page, cb, impr_b, round(pb, 1)])
    qp_after.append([q, SITE + page, ca, impr_a, round(pa, 1)])
    if q in SECOND:
        other = SITE + SECOND[q]
        ib, ia = random.randint(80, 300), random.randint(5, 60) if fixed else random.randint(80, 300)
        qp_before.append([q, other, int(ib * .02), ib, round(random.uniform(9, 16), 1)])
        qp_after.append([q, other, int(ia * .02), ia, round(random.uniform(9, 18), 1)])
    rest = impr_a
    for c, share in COUNTRIES:
        n = int(impr_a * share)
        qpc.append([q, SITE + page, c, int(n * ctr(pa)), n, round(pa + random.uniform(-1, 1), 1)])

# a trailing slash variant of one page, to show the variant note
qp_after.append(["meeting scheduler", SITE + "/blog/meeting-scheduler-guide", 2, 90, 14.0])


def write(name, header, rows):
    with open(HERE / name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


H = ["query", "page", "clicks", "impressions", "position"]
write("before.csv", H, qp_before)
write("after.csv", H, qp_after)
write("after-countries.csv", ["query", "page", "country", "clicks", "impressions", "position"], qpc)
write("map.csv", ["keyword", "page"], [[q, SITE + p] for q, p, _ in QUERIES])

fix_dates = {
    "/blog/meeting-scheduler-guide/": ("2026-02-09", "Rewrote the intro and headings around the search"),
    "/blog/time-zone-meeting-planner/": ("2026-02-12", "Added a comparison table and a worked example"),
    "/blog/team-availability-calendar/": ("2026-02-19", "Merged two thin posts and fixed internal links"),
    "/blog/booking-page-examples/": ("2026-02-23", "Rewrote title and meta description"),
    "/blog/reduce-no-shows/": ("2026-03-02", "Added reminder templates and a short FAQ"),
}
write("fixes.csv", ["date", "page", "what"], [[d, SITE + p, w] for p, (d, w) in fix_dates.items()])

# weekly page+date file: 8 weeks before, 8 weeks after, daily rows
start = dt.date(2026, 1, 5)  # a Monday
rows = []
for p, (_, fixed, scale) in PAGES.items():
    base = {"/": 900, "/pricing/": 400}.get(p, random.randint(120, 380))
    fix_day = None
    if p in fix_dates:
        fix_day = dt.date.fromisoformat(fix_dates[p][0])
    for d in range(16 * 7):
        day = start + dt.timedelta(days=d)
        if fixed and fix_day:
            ramp = min(1.0, max(0.0, (day - fix_day).days / 28.0))
            s = 1 + (scale - 1) * ramp
        else:
            s = 1 + (scale - 1) * (d / (16 * 7))
        impr = max(0, int(base / 7 * s * random.uniform(0.8, 1.2)))
        rows.append([SITE + p, day.isoformat(), int(impr * 0.03), impr])
write("pages-by-date.csv", ["page", "date", "clicks", "impressions"], rows)
print("sample files written")
