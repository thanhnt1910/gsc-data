#!/usr/bin/env python3
"""Show Google Search Console positions for queries containing a phrase (read-only).

Environment: PROP (property hint, e.g. tnchub.com), PHRASE (query contains, e.g. "block blast"),
DAYS (default 90). Prints totals, the matching queries with their average position and the
pages that ranked, and the position by week.
"""
import datetime as dt
import os
from collections import defaultdict
from urllib.parse import quote

from fetch_gsc import API, call, make_session


def main():
    hint, phrase, days = os.environ['PROP'], os.environ['PHRASE'].lower(), int(os.environ.get('DAYS', '90'))
    session = make_session()
    entries = call(session, 'GET', f'{API}/sites').get('siteEntry', [])
    props = sorted((e['siteUrl'] for e in entries if hint in e['siteUrl']), key=lambda u: not u.startswith('sc-domain:'))
    site = props[0]
    end = dt.date.today() - dt.timedelta(days=1)
    start = end - dt.timedelta(days=days)
    rows, start_row = [], 0
    while True:
        body = {'startDate': start.isoformat(), 'endDate': end.isoformat(), 'dimensions': ['query', 'page', 'date'],
                'dimensionFilterGroups': [{'filters': [{'dimension': 'query', 'operator': 'contains', 'expression': phrase}]}],
                'rowLimit': 25000, 'startRow': start_row}
        page = call(session, 'POST', f'{API}/sites/{quote(site, safe="")}/searchAnalytics/query', body).get('rows', [])
        rows += page
        if len(page) < 25000:
            break
        start_row += 25000
    print(f'## {site}: queries containing "{phrase}", {start} to {end}, {len(rows)} rows')
    if not rows:
        print('No impressions for this phrase in the period.')
        return
    q = defaultdict(lambda: [0, 0, 0.0]); pg = defaultdict(lambda: [0, 0, 0.0]); wk = defaultdict(lambda: [0, 0, 0.0])
    for r in rows:
        qu, pa, da = r['keys']; c, i, p = r['clicks'], r['impressions'], r['position']
        week = (dt.date.fromisoformat(da) - dt.timedelta(days=dt.date.fromisoformat(da).weekday())).isoformat()
        for d, k in ((q, qu), (pg, pa), (wk, week)):
            d[k][0] += c; d[k][1] += i; d[k][2] += p * i
    def show(title, d, n=15):
        print(f'\n{title}\n| key | clicks | impressions | avg position |\n|---|---|---|---|')
        for k, (c, i, ps) in sorted(d.items(), key=lambda kv: -kv[1][1])[:n]:
            print(f'| {k} | {c} | {i} | {ps / i:.1f} |')
    show('Queries', q, 20); show('Pages', pg); show('Weeks (Monday)', dict(sorted(wk.items())), 20)


if __name__ == '__main__':
    main()
