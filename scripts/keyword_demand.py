#!/usr/bin/env python3
"""Measure search demand for a list of keywords (usually game names).

For each keyword in KEYWORDS (comma- or newline-separated, at most 60;
without it, the lines of data/keywords/watchlist.txt) it
collects three independent signals and writes them to
data/keywords/YYYY-MM-DD.csv:

  Google autocomplete  How many suggestions Google offers for the keyword,
                       and how many of them carry game intent ("... game",
                       "... online", "play ...", "... free").
  Google Trends        US interest over the last 90 days relative to an
                       anchor keyword (ANCHOR, default "minesweeper"), plus
                       a rising ratio: the last 4 weeks against the 8 weeks
                       before. Keywords too small to register next to the
                       anchor are measured again against a smaller one
                       (LOW_ANCHOR, default "golf solitaire") and scaled
                       back, so small niche games still get a number.
                       Trends sometimes answers 429 to cloud IPs; then the
                       columns say "blocked".
  Bing                 Weekly search impressions on Bing (US, en-US) from
                       the Bing Webmaster keyword API, read with the same
                       BING_API_KEY as fetch_bing.py. Graded on broad-match
                       impressions (every search containing the words), the
                       same scope Google Trends measures; exact-match is kept
                       as a column. Skipped without a key.

EXPAND mode: with EXPAND set to one or more seed keywords, the script first
discovers related keywords for each seed (Google autocomplete for the seed,
"seed a".."seed z" and common game modifiers, plus Bing's related keywords)
then measures the best ones like any other list. Results go to
data/keywords/YYYY-MM-DD-expand.csv so they don't overwrite the watchlist run.

RISING mode: with RISING set to one or more seed keywords, the keyword list
comes from Google Trends instead: the "rising" related queries for each seed
(US, past 30 days), i.e. what people searching around the seed have started
searching for. Those queries are measured like any other list and written to
data/keywords/YYYY-MM-DD-rising.csv; the source column names the seed and
Trends' growth figure ("+250%", "Breakout").

Google and Bing are each graded high / medium / low / none on their own
scale, and the verdict needs both: it is the LOWER of the two grades,
marked "(conflict)" when they are two grades apart. If either source is
missing (Trends blocked, Bing error or no key) the verdict is
"incomplete" and names the grade of the source that did answer.
Autocomplete is shown for context but does not decide the verdict.
"+ rising" is added when Trends shows growth.
The Bing URL carries the API key, so it is never printed.
"""

import csv
import datetime as dt
import json
import os
import re
import statistics
import sys
import time

import requests

from fetch_gsc import DATA

OUT = DATA / 'keywords'
WATCHLIST = OUT / 'watchlist.txt'
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'}
GAME_INTENT = re.compile(r'\b(game|games|online|play|free|app|level|levels|puzzle|2 player|vs computer)\b')
MAX_KEYWORDS = 60
TRENDS_BATCH = 4  # Trends compares at most 5 terms; one slot goes to the anchor


def parse_keywords(raw: str) -> list[str]:
    seen, out = set(), []
    for part in re.split(r'[,\n]', raw or ''):
        kw = ' '.join(part.lower().split())
        if kw and kw not in seen:
            seen.add(kw)
            out.append(kw)
    return out[:MAX_KEYWORDS]


# ---------- Google autocomplete ----------

def autocomplete(session: requests.Session, kw: str) -> tuple[int, int, str]:
    try:
        r = session.get('https://suggestqueries.google.com/complete/search',
                        params={'client': 'firefox', 'hl': 'en', 'gl': 'us', 'q': kw}, timeout=20)
        suggestions = [s.lower() for s in r.json()[1]]
    except Exception as e:  # network hiccup or a non-JSON answer
        print(f'  autocomplete failed for {kw!r}: {e}')
        return 0, 0, ''
    related = [s for s in suggestions if kw in s]
    intent = [s for s in related if GAME_INTENT.search(s.replace(kw, ' '))]
    return len(related), len(intent), ' | '.join(suggestions[:5])


# ---------- Google Trends ----------

def _trends_json(text: str):
    return json.loads(text[text.index('\n') + 1:])  # strip the ")]}'" guard line


def _trends_get(session: requests.Session, url: str, params: dict):
    for wait in (0, 20, 60):
        if wait:
            time.sleep(wait)
        r = session.get(url, params=params, timeout=30)
        if r.status_code != 429:
            r.raise_for_status()
            return _trends_json(r.text)
    raise RuntimeError('429')


def trends_batch(session: requests.Session, terms: list[str]) -> dict[str, list[int]]:
    req = {'comparisonItem': [{'keyword': t, 'geo': 'US', 'time': 'today 3-m'} for t in terms],
           'category': 0, 'property': ''}
    explore = _trends_get(session, 'https://trends.google.com/trends/api/explore',
                          {'hl': 'en-US', 'tz': '0', 'req': json.dumps(req)})
    widget = next(w for w in explore['widgets'] if w['id'] == 'TIMESERIES')
    data = _trends_get(session, 'https://trends.google.com/trends/api/widgetdata/multiline',
                       {'hl': 'en-US', 'tz': '0', 'req': json.dumps(widget['request']), 'token': widget['token']})
    points = data['default']['timelineData']
    return {t: [p['value'][i] for p in points] for i, t in enumerate(terms)}


def _summarise(values: list[int], base_mean: float, scale: float) -> tuple:
    recent, before = values[-28:], values[:-28]
    rising = (statistics.mean(recent) / statistics.mean(before)) if before and statistics.mean(before) else None
    return round(statistics.mean(values) / base_mean * scale, 4), round(rising, 2) if rising else ''


def trends(keywords: list[str], anchor: str, low_anchor: str) -> dict[str, tuple]:
    """keyword -> (interest relative to the anchor, rising ratio), or ('blocked', reason)."""
    session = requests.Session()
    session.headers.update(UA)
    try:
        session.get('https://trends.google.com/trends/explore', params={'geo': 'US'}, timeout=30)  # sets the NID cookie
    except requests.RequestException:
        pass
    result = {}
    for i in range(0, len(keywords), TRENDS_BATCH):
        batch = keywords[i:i + TRENDS_BATCH]
        try:
            series = trends_batch(session, [anchor, *batch])
        except Exception as e:
            reason = str(e)[:60]
            print(f'  Trends unavailable ({reason}); marking the rest as blocked.')
            for kw in keywords[i:]:
                result[kw] = ('blocked', reason)
            return result
        anchor_mean = statistics.mean(series[anchor]) or 1
        for kw in batch:
            result[kw] = _summarise(series[kw], anchor_mean, 1.0)
        time.sleep(5)  # stay well under Trends' rate limit

    # Second pass: next to the big anchor, small keywords round down to 0.
    small = [kw for kw in keywords if result[kw][0] < 0.01]
    if not small:
        return result
    try:
        series = trends_batch(session, [anchor, low_anchor])
        scale = statistics.mean(series[low_anchor]) / (statistics.mean(series[anchor]) or 1)
        for i in range(0, len(small), TRENDS_BATCH):
            time.sleep(5)
            batch = small[i:i + TRENDS_BATCH]
            series = trends_batch(session, [low_anchor, *batch])
            low_mean = statistics.mean(series[low_anchor]) or 1
            for kw in batch:
                result[kw] = _summarise(series[kw], low_mean, scale)
    except Exception as e:
        print(f'  Trends second pass stopped ({str(e)[:60]}); small keywords keep their first-pass values.')
    return result


# ---------- Bing keyword stats ----------

def _bing_get(session: requests.Session, key: str, method: str, params: dict):
    url = f'https://ssl.bing.com/webmaster/api.svc/json/{method}'
    try:
        r = session.get(url, params={**params, 'apikey': key}, timeout=30)
    except requests.RequestException as e:
        return f'error: {type(e).__name__}'
    if r.status_code != 200:
        return f'error: HTTP {r.status_code}'  # never echo the URL: it carries the key
    return r.json().get('d') or []


def bing_weekly(session: requests.Session, key: str, kw: str):
    """(exact, broad) average weekly impressions, or an error string."""
    rows = _bing_get(session, key, 'GetKeywordStats', {'q': kw, 'country': 'us', 'language': 'en-US'})
    if isinstance(rows, str):
        return rows
    rows = [row for row in rows if isinstance(row, dict)]
    if not rows:
        return 0, 0
    exact = round(statistics.mean(row.get('Impressions', 0) or 0 for row in rows))
    broad = round(statistics.mean(row.get('BroadImpressions', 0) or 0 for row in rows))
    return exact, max(broad, exact)


def bing_related(session: requests.Session, key: str, seed: str) -> list[tuple[str, int]]:
    end = dt.date.today()
    rows = _bing_get(session, key, 'GetRelatedKeywords', {
        'q': seed, 'country': 'us', 'language': 'en-US',
        'startDate': (end - dt.timedelta(days=90)).isoformat(), 'endDate': end.isoformat()})
    if isinstance(rows, str):
        print(f'  Bing related keywords for {seed!r}: {rows}')
        return []
    return [(str(r.get('Query', '')).lower(), int(r.get('BroadImpressions') or r.get('Impressions') or 0))
            for r in rows if isinstance(r, dict) and r.get('Query')]


def trends_rising(session: requests.Session, seed: str) -> list[tuple[str, str]]:
    """Trends' rising related queries for a seed (US, past 30 days): [(query, growth)]."""
    req = {'comparisonItem': [{'keyword': seed, 'geo': 'US', 'time': 'today 1-m'}], 'category': 0, 'property': ''}
    explore = _trends_get(session, 'https://trends.google.com/trends/api/explore',
                          {'hl': 'en-US', 'tz': '0', 'req': json.dumps(req)})
    widget = next(w for w in explore['widgets'] if w['id'] == 'RELATED_QUERIES')
    data = _trends_get(session, 'https://trends.google.com/trends/api/widgetdata/relatedsearches',
                       {'hl': 'en-US', 'tz': '0', 'req': json.dumps(widget['request']), 'token': widget['token']})
    ranked = data['default']['rankedList']
    rising = ranked[1]['rankedKeyword'] if len(ranked) > 1 else []
    return [(k['query'].lower(), k.get('formattedValue', '')) for k in rising]


def discover_rising(seeds: list[str], budget: int) -> list[tuple[str, str]]:
    """Rising related queries for every seed, most-growing first, minus noise."""
    session = requests.Session()
    session.headers.update(UA)
    try:
        session.get('https://trends.google.com/trends/explore', params={'geo': 'US'}, timeout=30)  # sets the NID cookie
    except requests.RequestException:
        pass
    found: dict[str, tuple[int, str]] = {}
    for seed in seeds:
        try:
            rows = trends_rising(session, seed)
        except Exception as e:
            print(f'  Trends rising for {seed!r} unavailable ({str(e)[:60]})')
            rows = []
        print(f'  {seed!r}: {len(rows)} rising queries')
        for q, growth in rows:
            if NOISE.search(q) or q in seeds:
                continue
            g = 10**6 if growth.lower() == 'breakout' else int(re.sub(r'[^0-9]', '', growth) or 0)
            if q not in found or g > found[q][0]:
                found[q] = (g, f'trends rising {growth} ({seed})')
        time.sleep(5)  # stay well under Trends' rate limit
    ranked = sorted(found, key=lambda q: -found[q][0])[:budget]
    print(f'  discovered {len(found)} rising queries, measuring {len(ranked)}')
    return [(q, found[q][1]) for q in ranked]


# ---------- keyword discovery (EXPAND) ----------
NOISE = re.compile(r'\b(near me|restaurant|menu|mall|stock|lyrics|movie|cast|apk|mod|hack|unblocked|'
                   r'casino|real money|cash|legit|tattoo|shirt|necklace|ring|set for sale|amazon|'
                   # other sites' brand names: useful to know, never ours to target
                   r'arkadium|crazy ?games|poki|aarp|usa today|kristanix|microsoft|msn|pogo|247|coolmath)\b')
MODIFIERS = ['{s} online', '{s} free', 'free {s}', 'play {s}', '{s} game', '{s} no download',
             '{s} for seniors', '{s} for kids', 'best {s}', 'how to play {s}', '{s} rules', '{s} printable']


def expand(session: requests.Session, key: str, seeds: list[str], budget: int) -> list[tuple[str, str]]:
    """Discover related keywords; returns [(keyword, source)] with each seed first."""
    found: dict[str, list] = {}
    for seed in seeds:
        core = seed.split()[0]
        queries = [seed] + [f'{seed} {c}' for c in 'abcdefghijklmnopqrstuvwxyz'] + [m.format(s=seed) for m in MODIFIERS]
        for rank_base, q in enumerate(queries):
            try:
                r = session.get('https://suggestqueries.google.com/complete/search',
                                params={'client': 'firefox', 'hl': 'en', 'gl': 'us', 'q': q}, timeout=20)
                suggestions = [s.lower() for s in r.json()[1]]
            except Exception:
                continue
            for i, s in enumerate(suggestions):
                if core in s and not NOISE.search(s):
                    score = 10 - i + (5 if GAME_INTENT.search(s.replace(seed, ' ')) else 0)
                    best = found.setdefault(s, [0, 'autocomplete'])
                    best[0] = max(best[0], score)
            time.sleep(0.2)
        if key:
            for q, impressions in bing_related(session, key, seed):
                if core in q and not NOISE.search(q):
                    best = found.setdefault(q, [0, 'bing related'])
                    best[0] = max(best[0], 10 + min(impressions, 50_000) / 1000)
                    if best[1] == 'autocomplete':
                        best[1] = 'autocomplete + bing related'
    ranked = sorted((kw for kw in found if kw not in seeds), key=lambda kw: -found[kw][0])
    picked = [(s, 'seed') for s in seeds]
    for kw in ranked:
        if len(picked) >= budget:
            break
        picked.append((kw, found[kw][1]))
    print(f'  discovered {len(found)} related keywords, measuring {len(picked)}')
    return picked


# ---------- verdict ----------
# The two scales were matched on the first run (2/10/2026): keywords at
# about 0.05 of minesweeper on Trends drew about 5,000 weekly Bing
# impressions (freecell solitaire 0.051 / 10,610), and about 0.01 matched
# about 500 (golf solitaire 0.008 / 658).
LEVELS = ['none', 'low', 'medium', 'high']


def google_level(rel) -> str | None:
    if not isinstance(rel, float):
        return None
    return 'high' if rel >= 0.05 else 'medium' if rel >= 0.01 else 'low' if rel > 0 else 'none'


def bing_level(n) -> str | None:
    if isinstance(n, tuple):
        n = n[1]  # grade on broad-match impressions
    if not isinstance(n, int):
        return None
    return 'high' if n >= 5000 else 'medium' if n >= 500 else 'low' if n > 0 else 'none'


def verdict(g: str | None, b: str | None) -> str:
    # SEO here is Google-only: without a Bing key the verdict is the Google (Trends) grade alone.
    if b is None and g is not None and not os.environ.get('BING_API_KEY', '').strip():
        return g
    if g is None or b is None:
        have = f'google {g}' if g else f'bing {b}' if b else 'no data'
        return f'incomplete ({have})'
    gi, bi = LEVELS.index(g), LEVELS.index(b)
    return LEVELS[min(gi, bi)] + (' (conflict)' if abs(gi - bi) >= 2 else '')


def main() -> None:
    keywords = parse_keywords(os.environ.get('KEYWORDS', ''))
    seeds = parse_keywords(os.environ.get('EXPAND', ''))
    rising_seeds = parse_keywords(os.environ.get('RISING', ''))
    key = os.environ.get('BING_API_KEY', '').strip()
    sources = {kw: 'input' for kw in keywords}
    if rising_seeds:
        for kw, src in discover_rising(rising_seeds, MAX_KEYWORDS - len(keywords)):
            if kw not in sources:
                keywords.append(kw)
                sources[kw] = src
    if seeds:
        session = requests.Session()
        session.headers.update(UA)
        for kw, src in expand(session, key, seeds, MAX_KEYWORDS - len(keywords)):
            if kw not in sources:
                keywords.append(kw)
                sources[kw] = src
    if not keywords and WATCHLIST.exists():
        # Scheduled runs pass no list: track the standing watchlist instead.
        lines = [ln.split('#')[0] for ln in WATCHLIST.read_text(encoding='utf-8').splitlines()]
        keywords = parse_keywords('\n'.join(lines))
    if not keywords:
        sys.exit('No keywords: pass KEYWORDS or fill data/keywords/watchlist.txt.')
    anchor = (os.environ.get('ANCHOR') or 'minesweeper').strip().lower()
    low_anchor = (os.environ.get('LOW_ANCHOR') or 'golf solitaire').strip().lower()
    print(f'{len(keywords)} keywords, Trends anchor "{anchor}", Bing {"on" if key else "off (no BING_API_KEY)"}')

    session = requests.Session()
    session.headers.update(UA)
    trend = trends(keywords, anchor, low_anchor)

    rows = []
    for kw in keywords:
        ac_n, ac_intent, ac_top = autocomplete(session, kw)
        bing = bing_weekly(session, key, kw) if key else ''
        t = trend.get(kw, ('', ''))
        rising = isinstance(t[1], float) and t[1] >= 1.3
        g, b = google_level(t[0]), bing_level(bing)
        rows.append({
            'keyword': kw,
            'verdict': verdict(g, b) + (' + rising' if rising else ''),
            'google_level': g or '',
            'bing_level': b or '',
            'trends_vs_anchor': t[0],
            'trends_rising_ratio': t[1],
            'bing_weekly_broad': bing[1] if isinstance(bing, tuple) else bing,
            'bing_weekly_exact': bing[0] if isinstance(bing, tuple) else '',
            'source': sources.get(kw, 'watchlist'),
            'autocomplete_related': ac_n,
            'autocomplete_game_intent': ac_intent,
            'autocomplete_top': ac_top,
        })
        time.sleep(0.3)

    order = {'high': 0, 'medium': 1, 'low': 2, 'none': 3, 'incomplete': 4}
    rows.sort(key=lambda r: (order[r['verdict'].split()[0]], r['keyword']))
    OUT.mkdir(parents=True, exist_ok=True)
    suffix = '-rising' if rising_seeds else '-expand' if seeds else ''
    path = OUT / f'{dt.date.today().isoformat()}{suffix}.csv'
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    for r in rows:
        print(f"  {r['verdict']:28} G={r['google_level']:6} B={r['bing_level']:6} trends={r['trends_vs_anchor']!s:8} rising={r['trends_rising_ratio']!s:5} "
              f"bing={r['bing_weekly_broad']!s:7} ac={r['autocomplete_game_intent']}/{r['autocomplete_related']}  {r['keyword']}  [{r['source']}]")
    print(f'Wrote {path.relative_to(DATA.parent)}')


if __name__ == '__main__':
    main()
