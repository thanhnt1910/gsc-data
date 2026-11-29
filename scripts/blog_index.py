#!/usr/bin/env python3
"""Check Google's index status of every live post on our Blogspot blogs.

Needs each blog added to Search Console as a URL-prefix property
(https://<name>.blogspot.com/) with the service account added as a user
(Full permission, which the URL Inspection API requires). Blogs the
service account cannot see are listed with the reason, not skipped silently.

Reads data/blogs/status.csv (written by blog_status.py), writes
data/blogs/index.csv and data/blogs/index.md, and prints the md.
"""

import csv
import datetime as dt
import sys

from fetch_gsc import API, DATA, ApiError, call, make_session

INSPECT = 'https://searchconsole.googleapis.com/v1/urlInspection/index:inspect'
COLS = ['checked', 'blog', 'url', 'verdict', 'coverageState', 'lastCrawlTime', 'googleCanonical', 'error']


def main():
    posts = list(csv.DictReader(open(DATA / 'blogs' / 'status.csv', encoding='utf-8')))
    blogs = sorted({p['blog'] for p in posts})
    session = make_session()
    entries = call(session, 'GET', f'{API}/sites').get('siteEntry', [])
    visible = {e['siteUrl']: e.get('permissionLevel', '') for e in entries}
    print('Properties visible to the service account:', ', '.join(sorted(visible)) or 'none')
    today = dt.date.today().isoformat()
    rows, notes = [], []
    for blog in blogs:
        site = next((s for s in (blog, blog.rstrip('/'), 'sc-domain:' + blog.split('//')[1].strip('/')) if s in visible), None)
        if not site:
            notes.append(f'{blog}: not added to Search Console, or the service account is not a user of it')
            continue
        if visible[site] == 'siteRestrictedUser':
            notes.append(f'{blog}: permission is Restricted; URL inspection needs Full')
            continue
        for p in (x for x in posts if x['blog'] == blog):
            row = {'checked': today, 'blog': blog, 'url': p['url']}
            try:
                r = call(session, 'POST', INSPECT, {'inspectionUrl': p['url'], 'siteUrl': site, 'languageCode': 'en-US'})
                s = r.get('inspectionResult', {}).get('indexStatusResult', {})
                row.update({k: s.get(k, '') for k in ('verdict', 'coverageState', 'lastCrawlTime', 'googleCanonical')})
            except ApiError as e:
                row['error'] = str(e).splitlines()[0][:200]
            rows.append(row)
    with open(DATA / 'blogs' / 'index.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, COLS, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    md = [f'# Blog index status, checked {today}', '', '| Blog | Post | Google says | Last crawl |', '|---|---|---|---|']
    md += [f"| {r['blog'].split('//')[1].split('.')[0]} | {r['url'].rsplit('/', 1)[-1]} | {r.get('coverageState') or r.get('error', '')} | {r.get('lastCrawlTime', '')[:10]} |" for r in rows]
    md += ['', '## Not checked', ''] + [f'- {n}' for n in notes] if notes else []
    text = '\n'.join(md) + '\n'
    (DATA / 'blogs' / 'index.md').write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(str(e))
