#!/usr/bin/env python3
"""Anh Hoa rank snapshot (read-only). Prints CSV lines for every (query, page) with impressions.

Environment: PROP (property hint), DAYS (window, default 28). Uses finalized data only (ends 3 days ago).
Lines: CSV|window_start|window_end|query|page|clicks|impressions|position
"""
import datetime as dt
import os
from urllib.parse import quote

from fetch_gsc import API, call, make_session


def main():
    hint, days = os.environ['PROP'], int(os.environ.get('DAYS', '28'))
    session = make_session()
    entries = call(session, 'GET', f'{API}/sites').get('siteEntry', [])
    site = sorted((e['siteUrl'] for e in entries if hint in e['siteUrl']), key=lambda u: not u.startswith('sc-domain:'))[0]
    mode = os.environ.get('PHRASE', '')
    fresh = mode in ('fresh', 'detail')
    if mode == 'total':  # totals without the query dimension, so anonymized queries are counted
        end = dt.date.today()
        start = end - dt.timedelta(days=days - 1)
        for dims in (['date'], ['date', 'page'], ['date', 'country', 'device']):
            body = {'startDate': start.isoformat(), 'endDate': end.isoformat(), 'dimensions': dims, 'dataState': 'all', 'rowLimit': 25000}
            for r in call(session, 'POST', f'{API}/sites/{quote(site, safe="")}/searchAnalytics/query', body).get('rows', []):
                print(f"TOT|{len(dims)}|{'|'.join(r['keys'])}|{int(r['clicks'])}|{int(r['impressions'])}|{r['position']:.1f}")
        return
    end = dt.date.today() - dt.timedelta(days=0 if fresh else 3)
    start = end - dt.timedelta(days=days - 1)
    rows, start_row = [], 0
    while True:
        body = {'startDate': start.isoformat(), 'endDate': end.isoformat(), 'dimensions': (['date', 'query', 'page'] + (['device', 'country'] if mode == 'detail' else [])) if fresh else ['query', 'page'], 'dataState': 'all' if fresh else 'final',
                'rowLimit': 25000, 'startRow': start_row}
        page = call(session, 'POST', f'{API}/sites/{quote(site, safe="")}/searchAnalytics/query', body).get('rows', [])
        rows += page
        if len(page) < 25000:
            break
        start_row += 25000
    print(f'## {site} {start}..{end} rows={len(rows)}')
    for r in rows:
        extra = '|'.join(r['keys'][3:])
        *day, q, p = r['keys'][:3]
        print(f'CSV|{day[0] if day else start}|{end}|{q}|{p}|{int(r["clicks"])}|{int(r["impressions"])}|{r["position"]:.1f}' + (f'|{extra}' if extra else ''))


if __name__ == '__main__':
    main()
