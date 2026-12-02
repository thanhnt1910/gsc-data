#!/usr/bin/env python3
"""Print name, public URL and description of a Blogger blog from its numeric id (read-only). Env: BLOG_ID."""
import os
import requests
import blog_publish as bp

s = requests.Session()
s.headers['Authorization'] = f'Bearer {bp.token()}'
info = bp.api(s, 'GET', f'{bp.API}/blogs/{os.environ["BLOG_ID"].strip()}')
for k in ('id', 'name', 'url', 'description', 'locale'):
    print(f'{k}: {info.get(k)}')
print('posts:', info.get('posts', {}).get('totalItems'))
