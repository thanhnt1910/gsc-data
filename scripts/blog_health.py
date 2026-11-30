#!/usr/bin/env python3
"""Check that our Blogspot blogs are still alive and still working for us.

For every blog it checks, in this order:

  1. The Blogger API (www.googleapis.com, not blocked by the rate limit that
     Google puts on blogspot.com pages): the blog still exists and is
     readable, how many posts are live, and which posts in data/blogs/queue.json
     that were due by now are NOT live (deleted, or never published).
  2. Every live post's body: does it still link to mathlogicgames.com, and
     with which rel (dofollow unless nofollow/ugc/sponsored).
  3. The public pages, fetched like a visitor: home page, robots.txt, and
     every live post. A 404/410 is dead, 403 blocked, 429/5xx is only
     "unknown" (Google rate-limiting a bot is not proof the blog is down).
     Also looks for noindex, a blanket "Disallow: /", and the Blogger
     notices shown on removed, locked or restricted blogs.

Verdict per blog: OK, WARN (works but something needs a look) or PROBLEM.
Writes data/blogs/health.csv and data/blogs/health.md and prints the md.
Needs the same service account as blog_status.py (Blogger API enabled).
"""

import csv
import datetime as dt
import json
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import requests

from fetch_gsc import DATA, ApiError, call, make_session
from blog_status import API, SCOPES, DEFAULT_BLOGS, TARGET, Links, follow_state

import os

OUT = DATA / 'blogs'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
      'Chrome/124.0 Safari/537.36')
# Texts Blogger shows when a blog is removed, locked or restricted.
BAD_TEXT = [
    'blog has been removed', 'blog has been locked', 'blog has been blocked',
    'violated our terms of service', 'open to invited readers only',
    'blog you were looking for does not exist',
]
NOINDEX = re.compile(r'<meta[^>]+name=["\']robots["\'][^>]+content=["\'][^"\']*noindex', re.I)
NOINDEX2 = re.compile(r'<meta[^>]+content=["\'][^"\']*noindex[^"\']*["\'][^>]+name=["\']robots["\']', re.I)


def norm(t):
    return ' '.join((t or '').lower().split())


def fetch(url, tries=3):
    """GET like a visitor. Returns (status, text, final_url, error)."""
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers={'User-Agent': UA, 'Accept-Language': 'en'},
                             timeout=25, allow_redirects=True)
            if r.status_code in (429, 500, 502, 503, 504) and i < tries - 1:
                time.sleep(4 * (i + 1))
                continue
            return r.status_code, r.text, r.url, ''
        except requests.RequestException as e:
            last = str(e)[:120]
            time.sleep(3)
    return 0, '', url, last or 'no answer'


def page_state(status, text, final_url, err):
    """-> (state, note). state: ok | dead | blocked | unknown | restricted | noindex"""
    if status in (404, 410):
        return 'dead', f'HTTP {status}'
    if status == 403:
        return 'blocked', 'HTTP 403'
    if status == 0:
        return 'unknown', f'no answer: {err}'
    if status in (429, 500, 502, 503, 504):
        return 'unknown', f'HTTP {status} (rate limit or server error, not proof it is down)'
    if status != 200:
        return 'unknown', f'HTTP {status}'
    low = text.lower()
    for bad in BAD_TEXT:
        if bad in low:
            return 'restricted', f'page says "{bad}"'
    if 'blogger.com/blog/' in final_url or 'accounts.google.com' in final_url:
        return 'restricted', f'redirected to {final_url[:80]}'
    if NOINDEX.search(text) or NOINDEX2.search(text):
        return 'noindex', 'meta robots noindex (check Settings > "Allow search engines to find your blog")'
    return 'ok', ''


def blog_ids(session, blog):
    try:
        info = call(session, 'GET', f'{API}/blogs/byurl?url={quote(blog, safe="")}')
        return info, ''
    except ApiError as e:
        if e.status == 403 and ('has not been used' in str(e) or 'disabled' in str(e)):
            sys.exit('The Blogger API is not enabled for this Google Cloud project.\n' + str(e)[:600])
        return None, f'API: not found or not readable (HTTP {e.status})'


def live_posts(session, blog_id):
    out, tok = [], None
    while True:
        url = f'{API}/blogs/{blog_id}/posts?maxResults=100&fetchBodies=true&status=live'
        page = call(session, 'GET', url + (f'&pageToken={tok}' if tok else ''))
        out += page.get('items', [])
        tok = page.get('nextPageToken')
        if not tok:
            return out


def main():
    blogs = [b.strip() for b in os.environ.get('BLOGS', '').split(',') if b.strip()] or DEFAULT_BLOGS
    skip_web = os.environ.get('SKIP_WEB', '').lower() in ('1', 'true', 'yes')
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).date().isoformat()
    queue = json.loads((OUT / 'queue.json').read_text(encoding='utf-8'))['posts']
    session = make_session(SCOPES)
    post_rows, blog_rows = [], []

    for blog in blogs:
        problems, warns, notes = [], [], []
        info, err = blog_ids(session, blog)
        name = ''
        live = []
        if info is None:
            problems.append(err)
        else:
            name = info.get('name', '')
            live = live_posts(session, info['id'])
        live_titles = {norm(p.get('title')) for p in live}
        due = [p for p in queue if p['blog'].rstrip('/') == blog.rstrip('/') and p['date'] <= today]
        missing = [p for p in due if norm(p['title']) not in live_titles]
        if info is not None and missing:
            warns.append(f'{len(missing)} post(s) due by {today} not live: ' + ', '.join(p['id'] for p in missing))

        # public pages
        home_state, home_note, robots_state, robots_note = 'skipped', '', 'skipped', ''
        if not skip_web:
            st = fetch(blog)
            home_state, home_note = page_state(*st)
            if home_state in ('dead', 'blocked', 'restricted'):
                problems.append(f'home page {home_state}: {home_note}')
            elif home_state == 'noindex':
                problems.append(f'home page: {home_note}')
            elif home_state == 'unknown':
                notes.append(f'home page unknown: {home_note}')
            rs, rtext, _, rerr = fetch(blog.rstrip('/') + '/robots.txt', tries=2)
            robots_state = 'ok'
            if rs == 200:
                # a rule block for all bots that disallows the whole site
                blocks = re.split(r'(?im)^user-agent:', rtext)
                for b in blocks[1:]:
                    first = b.splitlines()[0].strip() if b.splitlines() else ''
                    if first == '*' and re.search(r'(?im)^disallow:\s*/\s*$', b):
                        robots_state, robots_note = 'blocks everything', 'robots.txt: Disallow: /'
                        problems.append('robots.txt blocks the whole blog')
                        break
            elif rs in (404, 410):
                robots_state = 'missing'
            else:
                robots_state = 'unknown'

        n_ok = n_nolink = n_nofollow = n_bad = 0
        for p in live:
            parser = Links()
            parser.feed(p.get('content') or '')
            fs = follow_state(parser.links)
            state, note = 'skipped', ''
            if not skip_web:
                time.sleep(1)
                state, note = page_state(*fetch(p.get('url', '')))
            if fs == 'none':
                n_nolink += 1
            elif fs == 'nofollow':
                n_nofollow += 1
            if state in ('dead', 'blocked', 'restricted', 'noindex'):
                n_bad += 1
            elif state in ('ok', 'skipped'):
                n_ok += 1
            post_rows.append({
                'checked': today, 'blog': info.get('url', blog) if info else blog, 'title': p.get('title', ''),
                'url': p.get('url', ''), 'page': state, 'page_note': note, 'links_to_us': fs,
                'link_count': len(parser.links),
            })
        if n_nolink:
            warns.append(f'{n_nolink} live post(s) no longer link to {TARGET}')
        if n_nofollow:
            warns.append(f'{n_nofollow} live post(s) link with nofollow')
        if n_bad:
            problems.append(f'{n_bad} live post(s) not reachable or noindex on the public page')
        if info is not None and not live and not missing:
            notes.append('no posts yet')

        verdict = 'PROBLEM' if problems else ('WARN' if warns else 'OK')
        blog_rows.append({
            'checked': today, 'blog': blog, 'name': name, 'verdict': verdict,
            'live_posts': len(live), 'due_not_live': len(missing), 'home': home_state, 'robots': robots_state,
            'issues': ' | '.join(problems + warns + notes),
        })

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / 'health.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, ['checked', 'blog', 'name', 'verdict', 'live_posts', 'due_not_live', 'home', 'robots', 'issues'], lineterminator='\n')
        w.writeheader()
        w.writerows(blog_rows)
    with open(OUT / 'health-posts.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, ['checked', 'blog', 'title', 'url', 'page', 'page_note', 'links_to_us', 'link_count'], lineterminator='\n')
        w.writeheader()
        w.writerows(post_rows)
    icon = {'OK': 'OK', 'WARN': 'WARN', 'PROBLEM': 'PROBLEM'}
    md = [f'# Blog health, checked {today}', '', '| Blog | Verdict | Live posts | Due, not live | Home | Robots | Issues |', '|---|---|---|---|---|---|---|']
    md += [f"| {r['name'] or r['blog']} | {icon[r['verdict']]} | {r['live_posts']} | {r['due_not_live']} | {r['home']} | {r['robots']} | {r['issues'] or '-'} |" for r in blog_rows]
    bad_posts = [r for r in post_rows if r['page'] in ('dead', 'blocked', 'restricted', 'noindex', 'unknown') or r['links_to_us'] in ('none', 'nofollow')]
    if bad_posts:
        md += ['', '## Posts to look at', '', '| Title | Public page | Link to us | URL |', '|---|---|---|---|']
        md += [f"| {r['title']} | {r['page']} {r['page_note']} | {r['links_to_us']} | {r['url']} |" for r in bad_posts]
    text = '\n'.join(md) + '\n'
    (OUT / 'health.md').write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
