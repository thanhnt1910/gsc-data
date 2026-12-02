#!/usr/bin/env python3
"""Publish the scheduled Blogspot posts in data/blogs/queue.json.

Run daily by .github/workflows/blog-publish.yml. A post is published when
its `date` (Vietnam time) has come and no live post on its blog has the
same title. Before publishing it:

  - replaces each <!-- HÌNH: file.png --> with an <img> served from
    IMAGE_BASE (the Blogger API cannot upload images), after checking that
    the image is live;
  - replaces each LINK_BAI_x_y with the URL of post x.y, found among the
    blog's live posts by that post's title. If post x.y is not live yet,
    the post waits for a later run.

Authenticates as the blog owner with an OAuth refresh token
(BLOGGER_CLIENT_ID, BLOGGER_CLIENT_SECRET, BLOGGER_REFRESH_TOKEN). With
SPACING_MINUTES=N publishes every due post in one run, N minutes apart
(instead of one post per blog per run). With DRY_RUN=true nothing is published: it prints what it would do.
Only published posts are logged, so a day with nothing to publish changes no file.
Appends to data/blogs/publish-log.csv.

Per-post gates in queue.json:
  approved: false   the post is never published until it is set to true (a missing key counts as approved)
  not_before: 'YYYY-MM-DDTHH:MM' (Vietnam time)   not published before that moment; with WAIT_MAX_MINUTES=N a run
                    sleeps until it (when it is at most N minutes away) instead of skipping the post
"""

import csv
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / 'data' / 'blogs' / 'queue.json'
LOG = ROOT / 'data' / 'blogs' / ('publish-log-%s.csv' % os.environ['TOPIC'].strip() if os.environ.get('TOPIC', '').strip() else 'publish-log.csv')
API = 'https://www.googleapis.com/blogger/v3'
IMAGE_BASE = 'https://mathlogicgames.com/blog-assets/'
# Posts of these topics use images hosted on their own site (the repo of that site holds public/blog-assets/).
IMAGE_BASES = {'blockblast': 'https://tnchub.com/blog-assets/'}


def image_base(post):
    return IMAGE_BASES.get(post.get('topic', ''), IMAGE_BASE)
VN = dt.timezone(dt.timedelta(hours=7))
SPACING = int(os.environ.get('SPACING_MINUTES') or 0)
MAX_PER_RUN = int(os.environ.get('MAX_PER_RUN') or 5)  # 0 = no cap
WAIT_MAX = int(os.environ.get('WAIT_MAX_MINUTES') or 0)  # sleep up to this long for a post's not_before
TOPIC = (os.environ.get('TOPIC') or '').strip()  # only posts of this topic (a keyword); empty = all


def token() -> str:
    need = ['BLOGGER_CLIENT_ID', 'BLOGGER_CLIENT_SECRET', 'BLOGGER_REFRESH_TOKEN']
    missing = [n for n in need if not os.environ.get(n, '').strip()]
    if len(missing) == len(need):
        print('Blogger publishing is not set up yet (no BLOGGER_* secrets). Nothing to do.')
        sys.exit(0)
    if missing:
        sys.exit('Missing secrets: ' + ', '.join(missing) + ' (add them in the repo Settings > Secrets > Actions).')
    r = requests.post('https://oauth2.googleapis.com/token', timeout=30, data={
        'client_id': os.environ['BLOGGER_CLIENT_ID'].strip(),
        'client_secret': os.environ['BLOGGER_CLIENT_SECRET'].strip(),
        'refresh_token': os.environ['BLOGGER_REFRESH_TOKEN'].strip(),
        'grant_type': 'refresh_token',
    })
    if r.status_code != 200:
        sys.exit(f'Could not get an access token (HTTP {r.status_code}): {r.text[:300]}\n'
                 'If it says invalid_grant, the refresh token expired or was revoked: create a new one.')
    return r.json()['access_token']


def api(session, method, url, **kw):
    r = session.request(method, url, timeout=60, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f'{method} {url.split("?")[0]}: HTTP {r.status_code} {r.text[:400]}')
    return r.json() if r.content else {}


def live_posts(session, blog_id):
    out, tok = [], None
    while True:
        url = f'{API}/blogs/{blog_id}/posts?maxResults=100&fetchBodies=false&status=live'
        page = api(session, 'GET', url + (f'&pageToken={tok}' if tok else ''))
        out += page.get('items', [])
        tok = page.get('nextPageToken')
        if not tok:
            return out


def norm(t):
    return ' '.join(t.lower().split())


def main():
    dry = os.environ.get('DRY_RUN', '').lower() in ('1', 'true', 'yes')
    q = json.loads(QUEUE.read_text(encoding='utf-8'))
    posts, alts = q['posts'], q['images']
    if TOPIC:
        posts = [p for p in posts if p.get('topic', '2048') == TOPIC]
        print(f'Topic {TOPIC}: {len(posts)} posts in the queue.')
    titles = {p['id']: p['title'] for p in posts}
    today = dt.datetime.now(VN).date().isoformat()
    if dry and not any(p['date'] <= today for p in posts):
        # Preview the first scheduled day, so a dry run before it still tests access.
        today = min(p['date'] for p in posts)
        print(f'Dry run: previewing the first scheduled day, {today}.')
    due = sorted((p for p in posts if p['date'] <= today and p.get('approved', True) is not False),
                 key=lambda p: (p['date'], p.get('not_before', '')))  # oldest day first, then by time
    print(f'Today (Vietnam): {today}. Due posts: {len(due)} of {len(posts)}.')
    if not due:
        return

    session = requests.Session()
    session.headers['Authorization'] = f'Bearer {token()}'
    blog_ids, lives, log = {}, {}, []
    done_today = set()  # at most one post per blog per run, so a late start never floods a blog
    published = 0
    for p in due:
        blog = p['blog']
        nb = p.get('not_before')
        if nb:
            at = dt.datetime.fromisoformat(nb).replace(tzinfo=VN)
            now = dt.datetime.now(VN)
            if at > now:
                secs = (at - now).total_seconds()
                if dry:
                    print(f'{p["id"]}: would wait until {nb} (Vietnam time)')
                elif WAIT_MAX and secs <= WAIT_MAX * 60:
                    print(f'{p["id"]}: waiting until {nb} (Vietnam time), {int(secs // 60)} minutes', flush=True)
                    time.sleep(secs)
                    session.headers['Authorization'] = f'Bearer {token()}'
                else:
                    print(f'{p["id"]}: not before {nb} (Vietnam time)')
                    continue
        if blog in done_today and not SPACING and not nb:
            print(f'{p["id"]}: waiting, one post per blog per day')
            continue
        if MAX_PER_RUN and published >= MAX_PER_RUN:
            print(f'{p["id"]}: waiting for the next run (cap of {MAX_PER_RUN} posts per run reached)')
            continue
        if blog not in blog_ids:
            try:
                info = api(session, 'GET', f'{API}/blogs/byurl?url={quote(blog, safe="")}')
                blog_ids[blog] = info['id']
                lives[blog] = live_posts(session, info['id'])
            except RuntimeError as e:
                blog_ids[blog] = None
                print(f'{p["id"]}: waiting, blog not reachable ({blog}): {str(e)[:160]}')
                continue
        if blog_ids[blog] is None:
            print(f'{p["id"]}: waiting, blog not reachable ({blog})')
            continue
        by_title = {norm(x['title']): x['url'] for x in lives[blog]}
        if norm(p['title']) in by_title:
            print(f'{p["id"]}: already live at {by_title[norm(p["title"])]}')
            continue

        html, problem = p['content'], None
        for ph in sorted(set(re.findall(r'LINK_BAI_(\d+)_(\d+)', html))):
            ref = f'{ph[0]}.{ph[1]}'
            url = by_title.get(norm(titles.get(ref, '')))
            if not url:
                problem = f'post {ref} is not live yet (needed for LINK_BAI_{ph[0]}_{ph[1]})'
                break
            html = html.replace(f'LINK_BAI_{ph[0]}_{ph[1]}', url)
        for img in re.findall(r'<!-- HÌNH: ([^ ]+) -->', html):
            src = image_base(p) + img
            if requests.head(src, timeout=30, allow_redirects=True).status_code != 200:
                problem = problem or f'image not live yet: {src}'
                break
            tag = (f'<div class="separator" style="text-align:center"><img src="{src}" '
                   f'alt="{alts.get(img, "").replace(chr(34), "&quot;")}" style="max-width:100%;height:auto" /></div>')
            html = html.replace(f'<!-- HÌNH: {img} -->', tag)
        if problem:
            print(f'{p["id"]}: waiting, {problem}')
            continue
        if dry:
            print(f'{p["id"]}: would publish "{p["title"]}" on {blog} ({len(html)} chars)')
            done_today.add(blog)
            continue
        if SPACING and published:
            print(f'Waiting {SPACING} minutes before the next post...', flush=True)
            time.sleep(SPACING * 60)
            # Access tokens last an hour: get a fresh one after every wait.
            session.headers['Authorization'] = f'Bearer {token()}'
        body = {'kind': 'blogger#post', 'title': p['title'], 'content': html, 'labels': p.get('labels', [])}
        res = api(session, 'POST', f'{API}/blogs/{blog_ids[blog]}/posts/?isDraft=false', json=body)
        print(f'{p["id"]}: published {res.get("url")}', flush=True)
        lives[blog].append({'title': p['title'], 'url': res.get('url')})
        log.append([today, p['id'], blog, p['title'], 'published', res.get('url', '')])
        done_today.add(blog)
        published += 1

    if log and not dry:
        new = not LOG.exists()
        with open(LOG, 'a', newline='', encoding='utf-8') as f:
            w = csv.writer(f, lineterminator='\n')
            if new:
                w.writerow(['date', 'post', 'blog', 'title', 'result', 'detail'])
            w.writerows(log)


if __name__ == '__main__':
    main()
