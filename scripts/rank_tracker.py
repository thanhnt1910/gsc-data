#!/usr/bin/env python3
"""Track Google and Bing positions of chosen keywords for chosen pages.

Run every two days by .github/workflows/rank-tracker.yml. For every page in
PAGES it records, per search query:

  Google  Search Console, last 7 days including fresh (not yet final) days:
          clicks, impressions and average position.
  Bing    Bing Webmaster GetPageQueryStats, rows from the last 14 days:
          clicks, impressions and average impression position.

Writes:
  data/rank/<name>/history.csv   one row per run, engine, page and query
  data/rank/<name>/latest.md     the report for this run, with the change
                                 since the previous run

Positions are averages across all impressions in the window, the same
number the GSC web UI shows. A tracked keyword with no impressions has no
position: it means the page was not shown for it, not that it ranks 100+.

Configuration (environment, all optional):
  RANK_NAME      folder name under data/rank; a name in GROUPS uses that group's pages and
                 keywords, empty runs every group (default: empty)
  RANK_PAGES     comma-separated URLs (default: PAGES below)
  RANK_KEYWORDS  comma-separated keywords to always report (default: KEYWORDS)
"""

import csv
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from urllib.parse import quote

from fetch_gsc import API, DATA, ApiError, call, make_session, pick_site

SITE = 'https://mathlogicgames.com'
PAGES = [
    f'{SITE}/games/2048-number-merge/',
    f'{SITE}/games/2048/',
    f'{SITE}/2048-games/',
    f'{SITE}/blog/the-history-of-2048-why-its-still-popular/',
    f'{SITE}/blog/how-to-win-2048/',
]
KEYWORDS = [
    '2048', '2048 game', 'play 2048', '2048 online', '2048 game online', '2048 online free',
    '2048 number merge', 'number merge', '2048 merge', '2048 puzzle', 'merge numbers game',
    'who made 2048', 'when did 2048 come out', 'how to win 2048', '2048 strategy',
]
MINESWEEPER_PAGES = [
    f'{SITE}/games/minesweeper/',
    f'{SITE}/games/minesweeper-infinite/',
    f'{SITE}/games/explainable-minesweeper/',
    f'{SITE}/games/minesweeper-duel/',
    f'{SITE}/minesweeper-games/',
    f'{SITE}/blog/how-to-play-minesweeper/',
    f'{SITE}/blog/is-minesweeper-luck-or-skill/',
]
MINESWEEPER_KEYWORDS = [
    'minesweeper', 'minesweeper online', 'play minesweeper', 'minesweeper game', 'minesweeper free',
    'free minesweeper', 'how to play minesweeper', 'is minesweeper luck', 'is minesweeper luck based',
    'does minesweeper require luck', 'is minesweeper a game of luck', 'minesweeper strategy',
]
MULTIPLICATION_PAGES = [
    f'{SITE}/multiplication-games/',
    f'{SITE}/games/multiplication-table/',
    f'{SITE}/games/multiplication-simulator/',
]
MULTIPLICATION_KEYWORDS = [
    'multiplication games', 'multiplication games online', 'free multiplication games', 'multiplication game',
    'multiplication games for kids', 'multiplication table game', 'multiplication practice game',
]
TIMES_TABLES_PAGES = [
    f'{SITE}/multiplication-games/',
    f'{SITE}/games/multiplication-table/',
    f'{SITE}/games/multiplication-simulator/',
    f'{SITE}/blog/times-tables-games-learn-in-the-right-order/',
]
TIMES_TABLES_KEYWORDS = [
    'times tables games', 'times table games', 'times tables game', 'times tables practice',
    'learn times tables', 'times tables online', 'times tables game online',
]
# Groups tracked when RANK_NAME is empty: folder name -> (pages, keywords).
GROUPS = {
    '2048': (PAGES, KEYWORDS),
    'minesweeper': (MINESWEEPER_PAGES, MINESWEEPER_KEYWORDS),
    'multiplication': (MULTIPLICATION_PAGES, MULTIPLICATION_KEYWORDS),
    'times-tables': (TIMES_TABLES_PAGES, TIMES_TABLES_KEYWORDS),
}
BING_API = 'https://ssl.bing.com/webmaster/api.svc/json'
BING_SITE = 'https://mathlogicgames.com/'
HISTORY_COLS = ['run', 'engine', 'page', 'query', 'clicks', 'impressions', 'position']


def env_list(name, default):
    raw = os.environ.get(name, '').strip()
    return [x.strip() for x in raw.split(',') if x.strip()] if raw else default


def norm(q):
    return ' '.join(q.lower().split())


def short(url):
    return url.replace(SITE, '') or '/'


# ---------- Google ----------

def google_rows(pages):
    session = make_session()
    site = pick_site(session)
    end = dt.date.today()
    regex = '^(' + '|'.join(re.escape(p) for p in pages) + ')$'
    body = {
        'startDate': (end - dt.timedelta(days=7)).isoformat(), 'endDate': end.isoformat(),
        'dimensions': ['page', 'query'], 'type': 'web', 'dataState': 'all', 'rowLimit': 5000,
        'dimensionFilterGroups': [{'filters': [
            {'dimension': 'page', 'operator': 'includingRegex', 'expression': regex}]}],
    }
    rows = call(session, 'POST', f'{API}/sites/{quote(site, safe="")}/searchAnalytics/query', body).get('rows', [])
    return [{'engine': 'google', 'page': r['keys'][0], 'query': norm(r['keys'][1]),
             'clicks': int(r['clicks']), 'impressions': int(r['impressions']),
             'position': round(r['position'], 1)} for r in rows]


# ---------- Bing ----------

def bing_date(value):
    m = re.fullmatch(r'/Date\((-?\d+)([+-]\d{4})?\)/', value or '')
    return dt.datetime.fromtimestamp(int(m.group(1)) / 1000, dt.timezone.utc).date() if m else None


def bing_rows(pages):
    key = os.environ.get('BING_API_KEY', '').strip()
    if not key:
        print('BING_API_KEY not set; skipping Bing.')
        return []
    since = dt.date.today() - dt.timedelta(days=14)
    out = []
    for page in pages:
        url = f'{BING_API}/GetPageQueryStats?' + urllib.parse.urlencode(
            {'siteUrl': BING_SITE, 'page': page, 'apikey': key})
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'Accept': 'application/json'}),
                                        timeout=60) as r:
                items = json.load(r).get('d') or []
        except urllib.error.HTTPError as e:
            # Never print the URL: it carries the API key.
            print(f'Bing {short(page)}: HTTP {e.code} {e.read(300).decode("utf-8", "replace")}')
            continue
        except urllib.error.URLError as e:
            print(f'Bing {short(page)}: {e.reason}')
            continue
        agg = defaultdict(lambda: [0, 0, 0.0])  # clicks, impressions, position*impressions
        for it in items:
            d = bing_date(it.get('Date', ''))
            imp = int(it.get('Impressions') or 0)
            pos = float(it.get('AvgImpressionPosition') or -1)
            if not d or d < since or imp <= 0 or pos <= 0:
                continue
            a = agg[norm(it.get('Query', ''))]
            a[0] += int(it.get('Clicks') or 0)
            a[1] += imp
            a[2] += pos * imp
        for q, (c, i, w) in agg.items():
            out.append({'engine': 'bing', 'page': page, 'query': q, 'clicks': c, 'impressions': i,
                        'position': round(w / i, 1)})
    return out


# ---------- history and report ----------

def load_history(path):
    if not path.exists():
        return []
    with open(path, encoding='utf-8') as f:
        return list(csv.DictReader(f))


def best_by_query(rows):
    """Per engine and query, the row of the page with the most impressions."""
    best = {}
    for r in rows:
        k = (r['engine'], r['query'])
        if k not in best or int(r['impressions']) > int(best[k]['impressions']):
            best[k] = r
    return best


def fmt_pos(r):
    return f"{float(r['position']):.1f}" if r else '–'


def change(now, before):
    if not now and not before:
        return ''
    if now and not before:
        return 'mới'
    if before and not now:
        return 'mất'
    d = float(before['position']) - float(now['position'])
    if abs(d) < 0.5:
        return '='
    return f'▲{d:.1f}' if d > 0 else f'▼{-d:.1f}'


def report(name, run, rows, prev_run, prev_rows, pages, keywords, engines_ok):
    now, before = best_by_query(rows), best_by_query(prev_rows)
    lines = [f'# Thứ hạng từ khoá ({name}), ngày {run}', '',
             f'So với lần chạy trước: {prev_run or "chưa có"}. '
             'Google: 7 ngày gần nhất (tính cả ngày chưa chốt). Bing: 14 ngày gần nhất. '
             'Vị trí là trung bình; "–" nghĩa là trang không được hiển thị cho từ khoá đó.', '']
    if not engines_ok.get('bing'):
        lines += ['_Bing: không lấy được dữ liệu lần này._', '']
    lines += ['## Từ khoá theo dõi', '',
              '| Từ khoá | Google | Đổi | Hiển thị G | Bing | Đổi | Hiển thị B | Trang (Google) |',
              '|---|---|---|---|---|---|---|---|']
    for kw in keywords:
        k = norm(kw)
        g, gb = now.get(('google', k)), before.get(('google', k))
        b, bb = now.get(('bing', k)), before.get(('bing', k))
        lines.append(f"| {kw} | {fmt_pos(g)} | {change(g, gb)} | {g['impressions'] if g else 0} | "
                     f"{fmt_pos(b)} | {change(b, bb)} | {b['impressions'] if b else 0} | "
                     f"{short(g['page']) if g else ''} |")
    for engine in ('google', 'bing'):
        er = [r for r in rows if r['engine'] == engine]
        lines += ['', f'## {engine.capitalize()}: tất cả truy vấn theo trang', '']
        if not er:
            lines.append('Không có truy vấn nào.')
            continue
        for page in pages:
            pr = sorted((r for r in er if r['page'] == page), key=lambda r: -int(r['impressions']))
            if not pr:
                continue
            tot = sum(int(r['impressions']) for r in pr)
            lines += [f'### {short(page)} ({tot} lượt hiển thị)', '',
                      '| Truy vấn | Vị trí | Đổi | Hiển thị | Click |', '|---|---|---|---|---|']
            prev = {(r['query']): r for r in prev_rows if r['engine'] == engine and r['page'] == page}
            for r in pr[:30]:
                lines.append(f"| {r['query']} | {fmt_pos(r)} | {change(r, prev.get(r['query']))} | "
                             f"{r['impressions']} | {r['clicks']} |")
            lines.append('')
        shown = {r['page'] for r in er}
        missing = [short(p) for p in pages if p not in shown]
        if missing:
            lines.append(f"Không có lượt hiển thị: {', '.join(missing)}")
    return '\n'.join(lines) + '\n'


def main():
    name = os.environ.get('RANK_NAME', '').strip()
    if name:
        pages_default, keywords_default = GROUPS.get(name, (PAGES, KEYWORDS))
        track(name, env_list('RANK_PAGES', pages_default), env_list('RANK_KEYWORDS', keywords_default))
    else:
        for group, (pages, keywords) in GROUPS.items():
            track(group, pages, keywords)


def track(name, pages, keywords):
    out = DATA / 'rank' / name
    out.mkdir(parents=True, exist_ok=True)
    run = dt.date.today().isoformat()

    rows, ok = [], {}
    try:
        g = google_rows(pages)
        rows += g
        ok['google'] = True
        print(f'Google: {len(g)} rows')
    except ApiError as e:
        sys.exit(str(e))
    b = bing_rows(pages)
    rows += b
    ok['bing'] = bool(b)
    print(f'Bing: {len(b)} rows')

    hist_path = out / 'history.csv'
    history = [r for r in load_history(hist_path) if r['run'] != run]
    prev_run = max((r['run'] for r in history), default=None)
    prev_rows = [r for r in history if r['run'] == prev_run]

    with open(hist_path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, HISTORY_COLS, lineterminator='\n')
        w.writeheader()
        w.writerows(history)
        w.writerows({'run': run, **r} for r in sorted(rows, key=lambda r: (r['engine'], r['page'], r['query'])))

    md = report(name, run, rows, prev_run, prev_rows, pages, keywords, ok)
    (out / 'latest.md').write_text(md, encoding='utf-8')
    print(md)


if __name__ == '__main__':
    main()
