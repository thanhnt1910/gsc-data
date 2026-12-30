#!/usr/bin/env python3
"""One-off, read-only GA4 breakdown of the idlecookie.com home page (branch home-analysis)."""
import datetime as dt
from fetch_ga4 import DATA_API, SCOPES
from fetch_gsc import ApiError, call, make_session
P = 'properties/568849589'


def eq(f, v):
    return {'filter': {'fieldName': f, 'inListFilter': {'values': v}}}


HOME = eq('landingPage', ['/', '(not set)', ''])
EV = eq('eventName', ['game_start', 'game_play_60s', 'game_play_300s', 'game_fullscreen', 'page_view', 'session_start', 'scroll', 'user_engagement'])
Q = [
    ('home landing by device', ['deviceCategory'], ['sessions', 'engagedSessions', 'bounceRate', 'averageSessionDuration'], eq('landingPage', ['/'])),
    ('home landing by device+OS', ['deviceCategory', 'operatingSystem', 'browser'], ['sessions', 'engagedSessions', 'averageSessionDuration'], eq('landingPage', ['/'])),
    ('home landing by source', ['sessionSource', 'deviceCategory'], ['sessions', 'engagedSessions', 'averageSessionDuration'], eq('landingPage', ['/'])),
    ('home landing by country', ['country'], ['sessions', 'engagedSessions', 'averageSessionDuration'], eq('landingPage', ['/'])),
    ('home landing by source+country', ['sessionSource', 'country'], ['sessions', 'engagedSessions'], eq('landingPage', ['/'])),
    ('home landing new/returning', ['newVsReturning'], ['sessions', 'engagedSessions', 'averageSessionDuration'], eq('landingPage', ['/'])),
    ('events by device (page /)', ['eventName', 'deviceCategory'], ['eventCount', 'sessions', 'activeUsers'], {'andGroup': {'expressions': [EV, eq('pagePath', ['/'])]}}),
    ('events by OS (page /)', ['eventName', 'operatingSystem'], ['eventCount', 'sessions'], {'andGroup': {'expressions': [EV, eq('pagePath', ['/'])]}}),
    ('events by source (page /)', ['eventName', 'sessionSource'], ['eventCount', 'sessions'], {'andGroup': {'expressions': [EV, eq('pagePath', ['/'])]}}),
    ('events by country (page /)', ['eventName', 'country'], ['eventCount', 'sessions'], {'andGroup': {'expressions': [EV, eq('pagePath', ['/'])]}}),
]
s = make_session(SCOPES)
for start in ('2026-12-09', '2026-12-20'):
    print(f'\n# {start} to 2026-12-29')
    for title, dims, mets, flt in Q:
        body = {'dateRanges': [{'startDate': start, 'endDate': '2026-12-29'}], 'dimensions': [{'name': d} for d in dims],
                'metrics': [{'name': m} for m in mets], 'dimensionFilter': flt, 'limit': 60}
        print(f'\n## {title}\n' + ' | '.join(dims + mets))
        try:
            for r in call(s, 'POST', f'{DATA_API}/{P}:runReport', body).get('rows', []):
                print(' | '.join(v['value'][:18] for v in r['dimensionValues'] + r['metricValues']))
        except ApiError as e:
            print('skipped', str(e)[:200])
