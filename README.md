# SEO Wins Report: show your SEO work to management with Search Console data

A free, open-source Python script that turns Google Search Console exports into one HTML page that proves what your SEO work changed. It compares a before window with an after window, checks the pages you worked on against pages you left alone, and answers the questions a manager is likely to ask before they ask them.

> The files in `examples/` come from a **made-up export** for a made-up scheduling app on `example.com`. None of it is real data.

## What you get

- **Before and after:** impressions and clicks on the pages you worked on, with the click rate next to them.
- **Searches on the right page:** for each search, how many impressions went to the page you meant to rank, before and after.
- **Top 20 rankings:** searches where the right page averages position 20 or better, with the top 3 countries for each.
- **Fixed pages against untouched pages:** total growth and the median page for each group, and the same numbers without the single biggest page, so one outlier cannot carry the claim. If the untouched pages grew as much, the report says so.
- **Weekly chart with fix dates:** your fix dates are marked on the line, next to the untouched pages as a control.
- **Questions management will ask:** is it one page, what about clicks, was it seasonal. Each answer is written from your numbers.
- **Target progress** (optional): searches on the right page in the top 20 against a number you set.
- **Value estimate** (optional): extra clicks as a low to high range from a click rate curve built from your own data. Clearly marked as an estimate.
- **How to check:** the exact Search Console filter for every table, so anyone can rebuild a number by hand.
- **Three reader views:** Boss, Marketing lead and SEO team. Boss view prints to one page.

One HTML file, no CDN, no fonts to download. A `report.json` with every figure is written next to it.

## Quick start

You need Python 3.9 or newer. There is nothing to install: the script uses the standard library only.

Try it on the sample data:

```bash
python3 report.py \
  --before examples/before.csv --after examples/after.csv \
  --map examples/map.csv --fixes examples/fixes.csv \
  --after-countries examples/after-countries.csv \
  --pages-by-date examples/pages-by-date.csv \
  --brand "example scheduler" --site https://example.com --target 30 --title "Example scheduler: SEO wins" \
  --before-label "Jan to Feb" --after-label "Mar to Apr" \
  --out sample-out
```

Open `sample-out/report.html` in a browser. Use the buttons at the top to change the view.

With your own data, the two files you need are the before and after exports:

```bash
python3 report.py --before before.csv --after after.csv --fixes fixes.csv --out report-out
```

## Input formats

| File | Flag | Columns | Required |
|---|---|---|---|
| Before window | `--before` | `query,page,clicks,impressions,position` | yes |
| After window | `--after` | same | yes |
| Which page should rank | `--map` | `keyword,page` | no |
| Work done | `--fixes` | `date,page,what` | no |
| After window by country | `--after-countries` | `query,page,country,clicks,impressions,position` | no |
| Weekly chart | `--pages-by-date` | `page,date,clicks,impressions` | no |

- The before and after files can also be the Search Console API JSON: `{"rows":[{"keys":["query","page"],"clicks":1,"impressions":10,"position":4.2}]}`.
- Headers are matched by name, ignoring case and spaces. `Query`, `Top queries` and `Search term` all work. `Landing Page` and `URL` work for the page. Comma, semicolon and tab files work, and so do files with a byte order mark.
- Dates are `YYYY-MM-DD`.
- Use two windows of the same length, for example 8 weeks before the work and 8 weeks after. Leave a gap if the work rolled out over several weeks.

### Without a map.csv

If you do not pass `--map`, the right page for each search is the page with the most impressions in the after window. The report says so at the top. This is weaker than a plan: a search that went to the wrong page will count as right. Write a `map.csv` when you can.

### Without a fixes.csv

Every page is treated as one group. There is no control group and no fix dates on the chart, and the "was it seasonal" answer tells you to add one.

### Exact URLs

Pages are matched by exact URL. `https://example.com/a`, `https://example.com/a/` and `https://www.example.com/a` are three pages here. If the exports hold URLs that look like variants of one page, the report lists them under Data notes and keeps them separate. Make `fixes.csv` and `map.csv` use the same URLs as the export. If they use paths such as `/blog/post/`, pass `--site https://yourdomain.com`.

## How to export from Search Console

You need the query and the page on the same row. The normal download from the Performance report gives two separate lists, so use one of these:

1. **Data Studio (formerly Looker Studio):** connect the Search Console source, choose **URL Impression**, make a table with **Query** and **Landing Page** as dimensions and clicks, impressions and average position as metrics. Set the date range, turn on pagination so every row is exported, and export as CSV. Do this once for the before window and once for the after window.
2. **The Search Console API:** request the `query` and `page` dimensions together and save the rows as CSV or JSON. For the country file, request `query`, `page` and `country`. For the weekly file, request `page` and `date`.
3. **BigQuery bulk export:** select the query, URL, clicks and impressions from the URL level table for each window.

Search Console leaves out rare queries for privacy. Totals built from a query and page export are therefore a little lower than the totals at the top of the Performance report. Compare percent change, not raw totals. The How to check section explains this too.

## How it decides

- **Fixed pages:** the pages listed in `fixes.csv`. A page in the file that is not in the exports is left out and a note says so.
- **Untouched pages:** every other page in the exports. They are the control group.
- **Total growth:** the sum for the group after, against before.
- **Median page:** the middle page growth. A page with no traffic before shows as new and is left out of the median.
- **Without the biggest page:** the page with the largest gain is removed, then total and median are worked out again.
- **Right page:** from `map.csv`, or inferred (see above).
- **Position:** average position from the export, weighted by impressions. An average is not a rank. One search can sit at 7 for some people and 12 for others.
- **Weekly chart:** days are added into weeks that start on Monday. A short week at the start or end is dropped. The line shows an index where 100 is the average week before the first fix, so groups of different sizes share one scale.
- **Brand searches:** pass `--brand "name, other name"`. Matching searches go to the bottom of every list and are not counted toward the target.
- **Value estimate:** a click rate is worked out for each rounded position from the clicks and impressions in your two exports (the middle value, with a low and a high from the 25th and 75th percentile of the rows at that position). Extra clicks are the after impressions at the after position, minus the before impressions at the before position. The low figure pairs the low curve after with the high curve before, and the high figure does the reverse. Sign ups and value use `--signup-rate` and `--value-per-signup`. It is a model, so treat the range as a rough guide.

## Options

| Flag | What it does |
|---|---|
| `--before`, `--after` | The two query and page exports. Required. |
| `--map` | `keyword,page` file. Which page should rank for which search. |
| `--fixes` | `date,page,what` file. Pages in it are the fixed group. |
| `--after-countries` | Query, page and country export for the after window. |
| `--pages-by-date` | Page and date export for the weekly chart. |
| `--brand` | Comma separated brand terms. |
| `--site` | Base URL. Lets `map.csv` and `fixes.csv` use paths. |
| `--target` | Number of searches you want on the right page in the top 20. |
| `--signup-rate` | Share of clicks that become sign ups, `0.02` or `2`. |
| `--value-per-signup` | Value of one sign up. |
| `--title` | Title at the top of the report. |
| `--before-label`, `--after-label` | Names for the two windows, for example `"Jan to Feb"`. |
| `--out` | Output folder. Default is the current folder. |

## Use it as a Claude Code skill

Copy this folder to `.claude/skills/seo-wins-report/` (or `~/.claude/skills/`). Then ask Claude Code to "make an SEO wins report from these Search Console exports". `SKILL.md` tells it what to ask for and how to run the script.

## What the data cannot tell you

- **Correlation is not cause.** The control group helps with seasonality and site wide changes. It cannot rule out a change that hit only some pages, such as a Google update that favours one type of page.
- **Pages you worked on may not be a fair sample.** People tend to fix pages that were already close to ranking. Say so if it applies.
- **Averages hide swaps.** Average position can hide a page moving up and down within the window.
- **Hidden queries are missing.** Rows with an empty query are skipped and counted in the notes.
- **The estimate is an estimate.** It uses your own click rates, which depend on your titles, results page features and brand.

## What was tested

- The sample files in `examples/`, which you can rebuild with `python3 examples/make_sample.py`.
- Runs with no map, with no fixes, with no country file, with no weekly file, with API JSON input, with a bad date, and with a missing file. Each exits cleanly.
- 6 unit tests: `python3 -m unittest discover tests`.
- The HTML parses with Python's `html.parser`, has no external requests and uses no dashes in its copy.
- Python 3.9.

**Not tested:** a real export from Data Studio, the API or BigQuery, and printing to PDF from every browser. Boss view is built to fit one page in Chrome. If a real export trips the reader, an issue with just the header row (no data needed) is welcome.

## Privacy

The script runs on your computer and makes no network requests. The report loads nothing from the internet. Your queries and URLs are written into `report.html` and `report.json`, so treat those like the export itself. The `.gitignore` keeps CSV files and reports out of git, except the sample files.

## FAQ

**How do I show SEO results to my boss?**
Send the Boss view: one page with before and after, the comparison with untouched pages and three answers. Keep the SEO team view for the people who will check your work.

**Why compare with pages I did not touch?**
Seasonality, a Google update or a change in demand lifts or drops many pages at once. If your fixed pages grew and the others did not, the work is the likely reason. If both grew the same, it is not.

**What if the report says my pages did not beat the untouched pages?**
Then say that. It is better to hear it from you than to have it found. Look at the median and the without biggest page numbers: sometimes a few pages did work and others did not.

**Can I use a date range from the Search Console interface instead?**
Yes for the weekly file, if you export the Dates tab per page with the API or Data Studio. The interface alone cannot give query and page together.

**Does it work for a site with several languages?**
Yes. Pages are exact URLs, so `/fr/` pages are separate pages. Use `fixes.csv` to say which were worked on.

## License

MIT. See [LICENSE](LICENSE).
