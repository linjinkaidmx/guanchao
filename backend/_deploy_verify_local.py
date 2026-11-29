# -*- coding: utf-8 -*-
import os, time, paramiko

host='134.175.43.105'; user='ubuntu'; pwd=os.environ['TZ_SSH_PASS']
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host,22,username=user,password=pwd,timeout=20)
def run(cmd, timeout=120):
    i,o,e=c.exec_command(cmd,timeout=timeout)
    out=o.read().decode('utf-8','replace'); err=e.read().decode('utf-8','replace')
    print('$',cmd[:180]);
    if out: print(out[-4000:])
    if err: print('ERR:',err[-2000:])
    return out,err

run('pkill -f "uvicorn main:app.*8141" || true; sleep 1; cd /home/ubuntu/tongzhou/backend && nohup .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8141 > /tmp/tz_uvicorn.log 2>&1 & echo started; sleep 6; tail -30 /tmp/tz_uvicorn.log')
run('curl -sS -o /tmp/pc.html -w "pc=%{http_code} size=%{size_download}\\n" http://127.0.0.1:8141/pc/; head -c 300 /tmp/pc.html; echo; curl -sS -o /dev/null -w "hot=%{http_code}\\n" http://127.0.0.1:8141/pc/hot; curl -sS -o /dev/null -w "me=%{http_code}\\n" http://127.0.0.1:8141/pc/me; curl -sS -o /tmp/hot.json -w "api_hot=%{http_code}\\n" "http://127.0.0.1:8141/api/hot?period=live&limit=8"; head -c 300 /tmp/hot.json; echo')
run('cd /home/ubuntu/tongzhou/backend && .venv/bin/python - <<"PY"\nimport sqlite3\nc=sqlite3.connect("data/zhiyi.db")\nfor t in ("story_posts","companion_sessions","profiles"):\n print(t,c.execute(f"select count(*) from {t}").fetchone()[0])\nPY')
c.close()
