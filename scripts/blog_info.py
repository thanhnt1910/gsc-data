#!/usr/bin/env python3
"""Print name, public URL, language and description of Blogger blogs (read-only).

Env: BLOG_ID (numeric id) and/or BLOG_URLS (comma-separated blog addresses).
"""
import os
from urllib.parse import quote
import requests
import blog_publish as bp

s = requests.Session()
s.headers['Authorization'] = f'Bearer {bp.token()}'
infos = []
if os.environ.get('BLOG_ID', '').strip():
    infos.append(bp.api(s, 'GET', f'{bp.API}/blogs/{os.environ["BLOG_ID"].strip()}'))
for u in [x.strip() for x in os.environ.get('BLOG_URLS', '').split(',') if x.strip()]:
    try:
        infos.append(bp.api(s, 'GET', f'{bp.API}/blogs/byurl?url={quote(u, safe="")}'))
    except RuntimeError as e:
        print(f'{u}: not reachable ({str(e)[:120]})')
print('| blog | language | posts |\n|---|---|---|')
for i in infos:
    print(f'| {i.get("url")} ({i.get("name")}) | {i.get("locale", {}).get("language")} | {i.get("posts", {}).get("totalItems")} |')

if os.environ.get('LIST_POSTS', '').lower() in ('1', 'true', 'yes'):
    for i in infos:
        print(f'\nLive posts of {i.get("url")}:')
        for x in bp.live_posts(s, i['id']):
            print(f'- {x["published"][:10]} | {x["title"]} | {x["url"]}')

# Which of these blogs the signed-in account can write to (read-only call).
print('\nBlogs of the signed-in account:')
for i in bp.api(s, 'GET', f'{bp.API}/users/self/blogs?fetchUserInfo=true&view=ADMIN').get('items', []):
    x = i.get('blog', i)
    print(f'- {x.get("url")} | role {i.get("blog_user_info", {}).get("role") or i.get("blogUserInfo", {}).get("role") or x.get("status", "?")}')
