#!/usr/bin/env python3
"""List scheduled and draft posts of one Blogger blog (read-only; titles and dates only)."""
import os
from urllib.parse import quote

import requests

import blog_publish as bp

s = requests.Session()
s.headers['Authorization'] = f'Bearer {bp.token()}'
blog = os.environ['BLOG_URL'].strip()
bid = bp.api(s, 'GET', f'{bp.API}/blogs/byurl?url={quote(blog, safe="")}')['id']
for status in ('scheduled', 'draft'):
    items, tok = [], None
    while True:
        url = f'{bp.API}/blogs/{bid}/posts?maxResults=100&fetchBodies=false&status={status}&view=ADMIN'
        try:
            page = bp.api(s, 'GET', url + (f'&pageToken={tok}' if tok else ''))
        except RuntimeError as e:
            print(f'{status}: cannot read ({str(e)[:160]})')
            break
        items += page.get('items', [])
        tok = page.get('nextPageToken')
        if not tok:
            break
    print(f'\n{status}: {len(items)} posts')
    for x in sorted(items, key=lambda p: p.get('published') or p.get('updated') or ''):
        print(f'- {(x.get("published") or "no date")[:16]} | {x["title"]}')
