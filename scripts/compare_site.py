#!/usr/bin/env python3
"""Read-only snapshot of ANOTHER Search Console property, for comparing with MathLogic.

Needs the service account added to that property (Restricted is enough for
performance data and sitemaps; URL inspection may need Full). Writes
data/compare/<name>/:

  sites.txt        the properties the service account can see
  daily.csv        clicks, impressions, ctr, position per day (up to 16 months)
  monthly.csv      the same, summed per month
  top_pages.csv    the 40 pages with most impressions, whole period
  top_queries.csv  the 40 queries with most impressions, whole period
  sitemaps.json    submitted sitemaps with their counts
  index_sample.csv URL inspection of a random sample of sitemap URLs
  index_summary.csv  counts by page type and coverage state

Environment: COMPARE_HINT (default tnchub.com) picks the property by URL text;
SAMPLE (default 400) is the number of URLs to inspect.
"""

import csv
import datetime as dt
import json
import os
import random
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import requests

from fetch_gsc import API, DATA, ApiError, call, make_session
from inspect_index import FIELDS, INSPECT, NS, inspect, page_type

HINT = os.environ.get('COMPARE_HINT', 'tnchub.com').strip()
SAMPLE = int(os.environ.get('SAMPLE') or 400)


def sitemap_urls(url, depth=0):
    root = ET.fromstring(requests.get(url, timeout=60, headers={'User-Agent': 'Mozilla/5.0'}).content)
    kids = [e.text.strip() for e in root.findall('sm:sitemap/sm:loc', NS)]
    if kids and depth < 3:
        return [u for k in kids for u in sitemap_urls(k, depth + 1)]
    return [e.text.strip() for e in root.findall('sm:url/sm:loc', NS)]


def query(session, site, start, end, dims):
    url = f'{API}/sites/{quote(site, safe="")}/searchAnalytics/query'
    rows, start_row = [], 0
    while True:
        body = {'startDate': start.isoformat(), 'endDate': end.isoformat(), 'dimensions': dims,
                'rowLimit': 25000, 'startRow': start_row, 'dataState': 'final'}
        page = call(session, 'POST', url, body).get('rows', [])
        rows += page
        if len(page) < 25000:
            return rows
        start_row += 25000


def write_csv(path, header, rows):
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(header)
        w.writerows(rows)


def main():
    session = make_session()
    entries = call(session, 'GET', f'{API}/sites').get('siteEntry', [])
    visible = [(e['siteUrl'], e.get('permissionLevel')) for e in entries]
    matches = sorted([u for u, p in visible if HINT in u and p != 'siteUnverifiedUser'], key=lambda u: (not u.startswith('sc-domain:'), u))
    out = DATA / 'compare' / HINT.replace('.', '_')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'sites.txt').write_text('\n'.join(f'{u}\t{p}' for u, p in visible) + '\n', encoding='utf-8')
    if not matches:
        sys.exit(f'No visible property contains {HINT!r}. Visible: {visible}')
    site = matches[0]
    perm = dict(visible)[site]
    print(f'Property: {site} ({perm})')

    end = dt.date.today() - dt.timedelta(days=3)
    start = end - dt.timedelta(days=480)
    daily = query(session, site, start, end, ['date'])
    rows = sorted((r['keys'][0], r['clicks'], r['impressions'], round(r['ctr'], 4), round(r['position'], 2)) for r in daily)
    write_csv(out / 'daily.csv', ['date', 'clicks', 'impressions', 'ctr', 'position'], rows)
    months = defaultdict(lambda: [0, 0])
    for d, c, i, *_ in rows:
        months[d[:7]][0] += c
        months[d[:7]][1] += i
    write_csv(out / 'monthly.csv', ['month', 'clicks', 'impressions'], [(m, *v) for m, v in sorted(months.items())])
    print(f'Daily rows: {len(rows)}; total impressions {sum(r[2] for r in rows)}, clicks {sum(r[1] for r in rows)}')

    for dim, name in (('page', 'top_pages.csv'), ('query', 'top_queries.csv')):
        agg = query(session, site, start, end, [dim])
        agg.sort(key=lambda r: -r['impressions'])
        write_csv(out / name, [dim, 'clicks', 'impressions', 'position'],
                  [(r['keys'][0], r['clicks'], r['impressions'], round(r['position'], 1)) for r in agg[:40]])
        print(f'{dim}s with impressions: {len(agg)}')

    try:
        sm = call(session, 'GET', f'{API}/sites/{quote(site, safe="")}/sitemaps').get('sitemap', [])
    except ApiError as e:
        sm = [{'error': str(e)[:200]}]
    (out / 'sitemaps.json').write_text(json.dumps(sm, indent=2, sort_keys=True) + '\n', encoding='utf-8')

    base = site.replace('sc-domain:', 'https://') if site.startswith('sc-domain:') else site
    sitemap = sm[0]['path'] if sm and sm[0].get('path') else base.rstrip('/') + '/sitemap-index.xml'
    urls = sorted(set(sitemap_urls(sitemap)))
    print(f'Sitemap {sitemap}: {len(urls)} URLs')
    random.Random(7).shuffle(urls)
    sample = urls[:SAMPLE]
    try:
        first = inspect(session, site, sample[0])
    except ApiError as e:
        print(f'URL inspection refused: {str(e)[:200]} (give the service account Full permission to inspect).')
        return
    res = [first]
    with ThreadPoolExecutor(4) as pool:
        res += list(pool.map(lambda u: inspect(session, site, u), sample[1:]))
    with open(out / 'index_sample.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator='\n')
        w.writeheader()
        w.writerows(res)
    counts = defaultdict(int)
    for r in res:
        counts[(r['type'], r.get('coverageState') or ('error' if r.get('error') else 'unknown'))] += 1
    write_csv(out / 'index_summary.csv', ['type', 'coverageState', 'count'], [(t, c, n) for (t, c), n in sorted(counts.items())])
    for (t, c), n in sorted(counts.items()):
        print(f'  {t:9} {c:45} {n}')


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(str(e))
