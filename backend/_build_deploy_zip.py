# -*- coding: utf-8 -*-
import os, shutil, sqlite3, zipfile, tempfile
from pathlib import Path

root = Path(r'E:\tongzhou')
be = root / 'backend'
stage = Path(tempfile.mkdtemp(prefix='tz_deploy_')) / 'tongzhou'
out = Path(r'C:\Users\ASUS\AppData\Local\Temp\tongzhou_deploy.zip')
(stage / 'backend' / 'data').mkdir(parents=True, exist_ok=True)
(stage / '.claude' / 'skills').mkdir(parents=True, exist_ok=True)

# Python sources (skip private helper scripts and caches)
for p in be.glob('*.py'):
    if p.name.startswith('_'):
        continue
    shutil.copy2(p, stage / 'backend' / p.name)
for name in ('requirements.txt', '.env', 'soul_default.json', 'persona_default.json', 'token-key.json'):
    p = be / name
    if p.exists():
        shutil.copy2(p, stage / 'backend' / name)

# Static pages used by mobile + desktop
for d in ('m', 'pc'):
    shutil.copytree(be / 'static' / d, stage / 'backend' / 'static' / d)
# root static files occasionally referenced
for name in ('index.html', 'kanshan-phone.png', 'kanshan-reader.png'):
    p = be / 'static' / name
    if p.exists():
        shutil.copy2(p, stage / 'backend' / 'static' / name)

# Clean SQLite snapshot
src = sqlite3.connect(str(be / 'data' / 'zhiyi.db'))
dst = sqlite3.connect(str(stage / 'backend' / 'data' / 'zhiyi.db'))
with dst:
    src.backup(dst)
dst.close(); src.close()

# Project skill needed by main.py
sk = root / '.claude' / 'skills' / 'hot-topic-intent'
if sk.exists():
    shutil.copytree(sk, stage / '.claude' / 'skills' / 'hot-topic-intent')

with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for p in stage.rglob('*'):
        if p.is_file():
            z.write(p, p.relative_to(stage))
print(out, round(out.stat().st_size / 1024 / 1024, 1), 'MB')
print('entries', len(zipfile.ZipFile(out).namelist()))
shutil.rmtree(stage.parent, ignore_errors=True)
