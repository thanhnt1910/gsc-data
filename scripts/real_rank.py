#!/usr/bin/env python3
"""Real Google positions of idlecookie.com, read from live result pages (SerpApi free plan).

Unlike Search Console (an average over impressions), this looks at the actual US
desktop results. For each keyword it reads up to PAGES result pages (10 results each)
and stops at the first page that contains the site.

Writes:
  data-idlecookie/rank/history.csv  one row per run and keyword
  data-idlecookie/rank/latest.md    this run, with the change since the previous one

Environment:
  SERPAPI_KEY  repository secret (required)
  KEYWORDS     comma-separated keywords (default: the list below)
  PAGES        result pages per keyword, 1 to 3 (default 3)
  RESERVE      searches to leave unused in the monthly quota (default 10)
"""
import csv
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SITE = 'idlecookie.com'
KEYWORDS = [
    'cookie clicker', 'cookie clicker unblocked', 'play cookie clicker online',
    'cookie clicker golden cookie', 'golden cookie effects cookie clicker',
    'cookie clicker christmas', 'when does cookie clicker christmas start',
    'what does final claus do in cookie clicker', 'cookie clicker cheats',
    'cookie clicker ascension guide', 'cookie clicker heavenly upgrades order',
    'cookie clicker beginner guide', 'cookie clicker achievements',
    'cookie clicker save code', 'cookie clicker mobile',
]
OUT = Path(__file__).resolve().parent.parent / 'data-idlecookie' / 'rank'
COLS = ['date', 'keyword', 'position', 'url', 'checked', 'top3']
API = 'https://serpapi.com/'


def get(path, **params):
    """Call SerpApi. Errors never include the URL, because it carries the key."""
    url = API + path + '?' + urllib.parse.urlencode({**params, 'api_key': os.environ['SERPAPI_KEY'].strip()})
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f'SerpApi HTTP {e.code}') from None
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise RuntimeError(f'SerpApi request failed: {type(e).__name__}') from None


def host(url):
    h = (urllib.parse.urlparse(url).hostname or '').lower()
    return h[4:] if h.startswith('www.') else h


def check(keyword, pages, fetch=get):
    """Position counts ordinary results only, in order, across pages."""
    seen, top = 0, []
    for page in range(pages):
        data = fetch('search.json', engine='google', q=keyword, google_domain='google.com', gl='us', hl='en',
                     location='United States', device='desktop', start=page * 10)
        results = data.get('organic_results') or []
        if not results:
            if page == 0:
                raise RuntimeError('no results returned: ' + str(data.get('error', ''))[:120])
            break
        for r in results:
            seen += 1
            h = host(r.get('link', ''))
            if len(top) < 3:
                top.append(h)
            if h == SITE:
                return {'position': seen, 'url': r['link'], 'checked': seen, 'top3': ' '.join(top)}
    return {'position': '', 'url': '', 'checked': seen, 'top3': ' '.join(top)}


def report(date, rows, before):
    lines = [f'# Google positions, {date}', '', 'US, desktop, ordinary results only.', '',
             '| Keyword | Position | Previous | Page | Top 3 |', '|---|---|---|---|---|']
    for r in rows:
        now = r['position'] or f"not in the first {r['checked']}"
        old = before.get(r['keyword'])
        prev = '–' if old is None else (old['position'] or f"not in the first {old['checked']}")
        page = urllib.parse.urlparse(r['url']).path if r['url'] else '–'
        lines.append(f"| {r['keyword']} | {now} | {prev} | {page} | {r['top3']} |")
    return '\n'.join(lines) + '\n'


def main():
    if not os.environ.get('SERPAPI_KEY', '').strip():
        sys.exit('SERPAPI_KEY is not set. Add it under Settings > Secrets and variables > Actions.')
    raw = os.environ.get('KEYWORDS', '').strip()
    keywords = [k.strip() for k in raw.split(',') if k.strip()] if raw else KEYWORDS
    pages = min(3, max(1, int(os.environ.get('PAGES') or 3)))
    left = int(get('account.json').get('total_searches_left', 0))
    need, reserve = len(keywords) * pages, int(os.environ.get('RESERVE') or 10)
    print(f'Searches left this month: {left}. This run uses at most {need}.\n')
    if left - need < reserve:
        sys.exit('Stopped: not enough free searches left. Nothing was used.')
    date = dt.date.today().isoformat()
    path = OUT / 'history.csv'
    history = list(csv.DictReader(open(path, encoding='utf-8'))) if path.exists() else []
    before = {r['keyword']: r for r in history if r['date'] < date}
    rows, failed = [], []
    for k in keywords:
        try:
            rows.append({'date': date, 'keyword': k, **check(k, pages)})
        except RuntimeError as e:
            failed.append(f'{k}: {e}')
    if rows:
        done = {r['keyword'] for r in rows}
        history = [r for r in history if not (r['date'] == date and r['keyword'] in done)] + rows
        OUT.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, COLS)
            w.writeheader()
            w.writerows(history)
        text = report(date, rows, before)
        (OUT / 'latest.md').write_text(text, encoding='utf-8')
        print(text)
    if failed:
        print('Not measured:\n- ' + '\n- '.join(failed))
    if not rows:
        sys.exit(1)


if __name__ == '__main__':
    main()
