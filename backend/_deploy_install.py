# -*- coding: utf-8 -*-
import os, paramiko

host='134.175.43.105'; user='ubuntu'; pwd=os.environ['TZ_SSH_PASS']
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host,22,username=user,password=pwd,timeout=20)
t=c.get_transport(); t.set_keepalive(15)

def run(cmd, timeout=300, sudo=False):
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout, get_pty=False)
    if sudo:
        stdin.write(pwd+'\n'); stdin.flush()
    out=stdout.read().decode('utf-8','replace')
    err=stderr.read().decode('utf-8','replace')
    print('$', cmd[:200])
    if out: print(out[-4000:])
    if err: print('ERR:', err[-1500:])
    return out, err

run('set -e; rm -rf /home/ubuntu/tongzhou_stage; mkdir -p /home/ubuntu/tongzhou_stage; unzip -q /home/ubuntu/tongzhou_deploy.zip -d /home/ubuntu/tongzhou_stage; ls -la /home/ubuntu/tongzhou_stage; ls /home/ubuntu/tongzhou_stage/backend | head')
run('python3 -m venv /home/ubuntu/tongzhou/backend/.venv 2>&1 || true; ls -l /home/ubuntu/tongzhou/backend/.venv/bin/python3 2>&1 || true')
run('set -e; mkdir -p /home/ubuntu/tongzhou; cp -a /home/ubuntu/tongzhou_stage/backend /home/ubuntu/tongzhou/; cp -a /home/ubuntu/tongzhou_stage/.claude /home/ubuntu/tongzhou/; ls -la /home/ubuntu/tongzhou; ls -l /home/ubuntu/tongzhou/backend/data/zhiyi.db')
run('/home/ubuntu/tongzhou/backend/.venv/bin/python -m pip install -U pip -q', timeout=180)
run('/home/ubuntu/tongzhou/backend/.venv/bin/python -m pip install -r /home/ubuntu/tongzhou/backend/requirements.txt -q', timeout=600)
run('/home/ubuntu/tongzhou/backend/.venv/bin/python -c "import fastapi,uvicorn,openai;print(fastapi.__version__,uvicorn.__version__)"')
c.close()
