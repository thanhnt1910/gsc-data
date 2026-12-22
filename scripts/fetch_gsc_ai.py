#!/usr/bin/env python3
"""Download Search Console data for Google's generative AI features only.

Uses the `scope` field of searchAnalytics.query (values OVERALL and
GENERATIVE_AI in the API discovery document). Overall figures already include
the generative AI ones, so "other search" = overall - AI. The API gives no
queries and no position for this scope.

Writes, next to the files of fetch_gsc.py (same GSC_* variables):

  ai/totals.csv     per day: AI clicks/impressions, finalized days only
  ai/pages.csv      per page per day, finalized days only
  ai/devices.csv    per device per day, finalized days only
  ai/fresh.csv      last 10 days, overall vs AI, including unfinished days;
                    rewritten on every run
  ai/hourly.csv     last 10 days per hour and page, overall vs AI, with the
                    overall position; rewritten on every run
  ai/fresh_queries.csv  last 10 days per day, query and page (overall),
                    including unfinished days; rewritten on every run

Each run re-downloads the last AI_DAYS days (default 35).
"""

import csv
import datetime as dt
import os
import sys
from urllib.parse import quote

from fetch_gsc import API, DATA, ROW_LIMIT, ApiError, call, make_session, merge, pick_site

TABLES = {'totals': [], 'pages': ['page'], 'devices': ['device']}


def fetch(session, site, start, end, dims, scope='GENERATIVE_AI', state='final', by='date'):
    url = f'{API}/sites/{quote(site, safe="")}/searchAnalytics/query'
    rows, start_row = [], 0
    while True:
        body = {'startDate': start.isoformat(), 'endDate': end.isoformat(), 'dimensions': [by, *dims],
                'type': 'web', 'scope': scope, 'dataState': state, 'rowLimit': ROW_LIMIT, 'startRow': start_row}
        batch = call(session, 'POST', url, body).get('rows', [])
        rows.extend(batch)
        if len(batch) < ROW_LIMIT:
            return rows
        start_row += ROW_LIMIT


def record(row, dims):
    return {'date': row['keys'][0], **dict(zip(dims, row['keys'][1:])),
            'clicks': int(row['clicks']), 'impressions': int(row['impressions'])}


def write(path, header, rows):
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(header)
        w.writerows(rows)
    print(f'  ai/{path.stem}: {len(rows)} rows')


def main():
    session = make_session()
    site = pick_site(session)
    today = dt.date.today()
    end = today - dt.timedelta(days=1)
    start = end - dt.timedelta(days=int(os.environ.get('AI_DAYS') or 35) - 1)

    for table, dims in TABLES.items():
        rows = [record(r, dims) for r in fetch(session, site, start, end, dims)]
        merge(DATA / 'ai' / f'{table}.csv', ['date', *dims, 'clicks', 'impressions'],
              start.isoformat(), end.isoformat(), rows)
        print(f'  ai/{table}: {len(rows)} rows')

    first = today - dt.timedelta(days=9)
    overall, ai = ({r['keys'][0]: r for r in fetch(session, site, first, today, [], scope, 'all')}
                   for scope in ('OVERALL', 'GENERATIVE_AI'))
    zero = {'clicks': 0, 'impressions': 0}
    path = DATA / 'ai' / 'fresh.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['date', 'clicks', 'impressions', 'aiClicks', 'aiImpressions'])
        for d in sorted(overall):
            o, a = overall[d], ai.get(d, zero)
            w.writerow([d, int(o['clicks']), int(o['impressions']), int(a['clicks']), int(a['impressions'])])
    print(f'  ai/fresh: {len(overall)} rows')

    o, a = ({tuple(r['keys']): r for r in fetch(session, site, first, today, ['page'], scope, 'hourly_all', 'hour')}
            for scope in ('OVERALL', 'GENERATIVE_AI'))
    write(DATA / 'ai' / 'hourly.csv', ['hour', 'page', 'clicks', 'impressions', 'position', 'aiClicks', 'aiImpressions'],
          [[*k, int(o[k]['clicks']), int(o[k]['impressions']), f"{o[k]['position']:.1f}",
            int(a.get(k, zero)['clicks']), int(a.get(k, zero)['impressions'])] for k in sorted(o)])
    write(DATA / 'ai' / 'fresh_queries.csv', ['date', 'query', 'page', 'clicks', 'impressions', 'position'],
          [[*r['keys'], int(r['clicks']), int(r['impressions']), f"{r['position']:.1f}"]
           for r in sorted(fetch(session, site, first, today, ['query', 'page'], 'OVERALL', 'all'), key=lambda r: r['keys'])])


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(str(e))
