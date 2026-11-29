# -*- coding: utf-8 -*-
import os, time, paramiko

host='134.175.43.105'; user='ubuntu'; pwd=os.environ['TZ_SSH_PASS']
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host,22,username=user,password=pwd,timeout=20)
t=c.get_transport(); t.set_keepalive(15)
sftp=paramiko.SFTPClient.from_transport(t)
sftp.put(r'C:\Users\ASUS\AppData\Local\Temp\tongzhou.service','/home/ubuntu/tongzhou.service')
sftp.put(r'C:\Users\ASUS\AppData\Local\Temp\rensheng_tongzhou.conf','/home/ubuntu/rensheng_tongzhou.conf')
sftp.close()

def run(cmd, timeout=120):
    i,o,e=c.exec_command(cmd,timeout=timeout)
    out=o.read().decode('utf-8','replace'); err=e.read().decode('utf-8','replace')
    print('$',cmd[:160]);
    if out: print(out[-4000:])
    if err: print('ERR:',err[-2500:])
    return out,err

run('set -e; sudo cp /etc/nginx/sites-available/rensheng /etc/nginx/sites-available/rensheng.bak.$(date +%Y%m%d_%H%M%S); sudo install -m 644 /home/ubuntu/rensheng_tongzhou.conf /etc/nginx/sites-available/rensheng; sudo nginx -t && sudo systemctl reload nginx; echo NGINX_OK')
run('set -e; sudo install -m 644 /home/ubuntu/tongzhou.service /etc/systemd/system/tongzhou.service; sudo systemctl daemon-reload; sudo systemctl enable --now tongzhou; sleep 5; systemctl --no-pager --full status tongzhou | head -20')
run('curl -sS -o /dev/null -w "local_pc=%{http_code}\\n" http://127.0.0.1:8141/pc/; curl -sS -o /dev/null -w "public_pc=%{http_code}\\n" http://127.0.0.1/tongzhou/pc/; curl -sS -o /dev/null -w "public_hot=%{http_code}\\n" http://127.0.0.1/tongzhou/pc/hot; curl -sS -o /dev/null -w "public_me=%{http_code}\\n" http://127.0.0.1/tongzhou/pc/me; curl -sS -o /tmp/api_hot.json -w "api_hot=%{http_code}\\n" "http://127.0.0.1/tongzhou/api/hot?period=live&limit=8"; head -c 200 /tmp/api_hot.json; echo')
c.close()
