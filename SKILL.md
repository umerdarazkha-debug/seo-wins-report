---
name: seo-wins-report
description: Turn Google Search Console exports into a one file HTML wins report that proves SEO work to management. Shows before and after impressions and clicks on the pages you worked on, searches that now land on the right page, top 20 rankings with top 3 countries, fixed pages against untouched pages (control group), fix dates on a weekly chart, and a questions panel. Use when the user wants to show SEO results, report wins to a boss or client, prove a content refresh worked, or answer "was it seasonal?".
---

# SEO wins report

Runs `report.py` on Search Console exports and writes `report.html` (one file, works offline, prints to one page in Boss view) and `report.json`.

## When to use

- The user did SEO work (rewrites, merges, internal links, title changes) and needs to show it worked.
- The user has, or can export, Search Console data for a window before and a window after the work.
- Not for finding problems. Use it after the work, not before.

## Steps

1. Ask for the files, in this order of importance:
   - `before.csv` and `after.csv`: Search Console rows with query and page together (columns `query,page,clicks,impressions,position`). API JSON `{"rows":[{"keys":[query,page],...}]}` also works. Use two windows of the same length.
   - `fixes.csv` (`date,page,what`): every page the user worked on. Pages in it are the fixed group, all others are the control group.
   - `map.csv` (`keyword,page`): which page should rank for which search. Optional. Without it the report infers the right page as the one with the most impressions after, and says so.
   - Optional: `after-countries.csv` (`query,page,country,clicks,impressions,position`), `pages-by-date.csv` (`page,date,clicks,impressions`).
2. Use exact URLs everywhere. Trailing slash, www and http variants are different pages here and are never merged. If `fixes.csv` or `map.csv` use paths, pass `--site https://yourdomain`.
3. Run:

   ```bash
   python3 report.py --before before.csv --after after.csv --fixes fixes.csv --map map.csv \
     --after-countries after-countries.csv --pages-by-date pages-by-date.csv \
     --brand "brand name" --site https://example.com --target 30 \
     --before-label "Jan to Feb" --after-label "Mar to Apr" --out out
   ```

   Add `--signup-rate 0.02 --value-per-signup 40` only if the user gives real figures. The value section is an estimate and is labelled that way.
4. Read the console output and `out/report.json` notes. Fix warnings such as fixed pages that are not in the exports.
5. Tell the user plainly what the report says. If the untouched pages grew as much as the fixed pages, say that the gain cannot be credited to the work. If one page carries most of the gain, say so. Never round the story up.
6. Point the user to `out/report.html`. The buttons Boss, Marketing lead and SEO team change how much shows. Boss view prints to one page.

## Rules

- Do not invent numbers. Every figure comes from the exports. The "How to check" section lists the Search Console filter for each table.
- Brand searches (`--brand`) sit at the bottom of lists and are not counted toward the target.
- Do not publish or upload the report. It contains the user's queries and URLs.
