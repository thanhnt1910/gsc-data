#!/usr/bin/env python3
"""Monthly Google search volume for a list of keywords (Google Ads API, read-only).

Uses KeywordPlanIdeaService.GenerateKeywordHistoricalMetrics over REST, the same
numbers Keyword Planner shows under "Get search volume and forecasts".
Nothing is created or changed in the Ads account.

Secrets (GitHub Actions, never in the repo):
  GOOGLE_ADS_DEVELOPER_TOKEN   from the manager account: Admin > API Center
  GOOGLE_ADS_CLIENT_ID         OAuth client from Google Cloud Console
  GOOGLE_ADS_CLIENT_SECRET
  GOOGLE_ADS_REFRESH_TOKEN     scope https://www.googleapis.com/auth/adwords
  GOOGLE_ADS_LOGIN_CUSTOMER_ID manager account id, digits only
  GOOGLE_ADS_CUSTOMER_ID       client account id, digits only
Inputs (env): KEYWORDS (newline or comma separated), GEO (all, us, vn, gb...),
  KW_LANG (en, vi).
Prints a markdown table; writes data/keywords/ads-volume-latest.csv.
"""
import csv, os, re, sys, datetime as dt
import requests

GEO = {'all': None, 'us': 2840, 'gb': 2826, 'ca': 2124, 'au': 2036, 'in': 2356, 'vn': 2704}
LANG = {'en': 1000, 'vi': 1040}
VERSIONS = ['v23', 'v22', 'v21', 'v20', 'v19']


def env(name):
    v = os.environ.get(name, '').strip()
    if not v:
        sys.exit(f'Missing secret {name}. Add it in GitHub: Settings > Secrets and variables > Actions.')
    return v


def access_token():
    r = requests.post('https://oauth2.googleapis.com/token', data={
        'client_id': env('GOOGLE_ADS_CLIENT_ID'),
        'client_secret': env('GOOGLE_ADS_CLIENT_SECRET'),
        'refresh_token': env('GOOGLE_ADS_REFRESH_TOKEN'),
        'grant_type': 'refresh_token'}, timeout=30)
    if r.status_code != 200:
        sys.exit(f'OAuth refresh failed ({r.status_code}): {r.text[:300]}')
    return r.json()['access_token']


def main():
    kws = [k.strip() for k in re.split(r'[\n,]+', os.environ.get('KEYWORDS', '')) if k.strip()]
    if not kws:
        sys.exit('No keywords given.')
    if len(kws) > 1000:
        sys.exit('At most 1000 keywords per run.')
    geo = GEO.get(os.environ.get('GEO', 'all').lower().strip(), None)
    lang = LANG.get(os.environ.get('KW_LANG', 'en').lower().strip()[:2], 1000)
    cid = re.sub(r'\D', '', env('GOOGLE_ADS_CUSTOMER_ID'))
    login = re.sub(r'\D', '', env('GOOGLE_ADS_LOGIN_CUSTOMER_ID'))
    headers = {'Authorization': f'Bearer {access_token()}',
               'developer-token': env('GOOGLE_ADS_DEVELOPER_TOKEN'),
               'login-customer-id': login, 'Content-Type': 'application/json'}
    body = {'keywords': kws, 'language': f'languageConstants/{lang}',
            'keywordPlanNetwork': 'GOOGLE_SEARCH'}
    if geo:
        body['geoTargetConstants'] = [f'geoTargetConstants/{geo}']
    res = None
    for v in VERSIONS:
        r = requests.post(f'https://googleads.googleapis.com/{v}/customers/{cid}:generateKeywordHistoricalMetrics',
                          headers=headers, json=body, timeout=60)
        if r.status_code == 404:
            continue
        if r.status_code != 200:
            sys.exit(f'Google Ads API error ({v}, {r.status_code}): {r.text[:800]}')
        res = r.json(); break
    if res is None:
        sys.exit('No supported Google Ads API version answered (tried ' + ', '.join(VERSIONS) + ').')
    rows = []
    for item in res.get('results', []):
        m = item.get('keywordMetrics', {})
        months = m.get('monthlySearchVolumes', [])
        last3 = [int(x.get('monthlySearches', 0)) for x in months[-3:]]
        rows.append({'keyword': item.get('text', ''),
                     'avg_monthly_searches': int(m.get('avgMonthlySearches', 0) or 0),
                     'last_3_months': ' / '.join(map(str, last3)),
                     'competition': m.get('competition', ''),
                     'variants': ', '.join(item.get('closeVariants', []))})
    rows.sort(key=lambda r: -r['avg_monthly_searches'])
    where = 'all locations' if not geo else os.environ.get('GEO', '').upper()
    print(f'## Google Ads keyword volume ({where}, language {lang}), {dt.date.today()}\n')
    print('| Keyword | Avg monthly searches | Last 3 months | Competition | Close variants |')
    print('|---|---|---|---|---|')
    for r in rows:
        print(f"| {r['keyword']} | {r['avg_monthly_searches']} | {r['last_3_months']} | {r['competition']} | {r['variants']} |")
    missing = set(k.lower() for k in kws) - set(r['keyword'].lower() for r in rows)
    if missing:
        print('\nNo data (merged into a close variant or too small): ' + ', '.join(sorted(missing)))
    os.makedirs('data/keywords', exist_ok=True)
    with open('data/keywords/ads-volume-latest.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ['keyword'])
        w.writeheader(); w.writerows(rows)


if __name__ == '__main__':
    main()
