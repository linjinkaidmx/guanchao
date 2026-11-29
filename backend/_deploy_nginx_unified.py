# -*- coding: utf-8 -*-
import os, paramiko
host='134.175.43.105'; user='ubuntu'; pwd=os.environ['TZ_SSH_PASS']
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host,22,username=user,password=pwd,timeout=20)
sftp=paramiko.SFTPClient.from_transport(c.get_transport())
sftp.put(r'C:\Users\ASUS\AppData\Local\Temp\rensheng_tongzhou.conf','/home/ubuntu/rensheng_tongzhou.conf')
sftp.close()
def run(cmd, timeout=120):
    i,o,e=c.exec_command(cmd,timeout=timeout)
    out=o.read().decode('utf-8','replace'); err=e.read().decode('utf-8','replace')
    print('$',cmd[:160]);
    if out: print(out[-3000:])
    if err: print('ERR:',err[-2000:])
run('set -e; sudo cp /etc/nginx/sites-available/rensheng /etc/nginx/sites-available/rensheng.bak.single.$(date +%Y%m%d_%H%M%S); sudo install -m 644 /home/ubuntu/rensheng_tongzhou.conf /etc/nginx/sites-available/rensheng; sudo nginx -t && sudo systemctl reload nginx; echo NGINX_OK')
run('sudo systemctl restart tongzhou; sleep 5; systemctl is-active tongzhou; curl -sS -o /dev/null -w "root=%{http_code}\\n" http://127.0.0.1:8141/; curl -sS -o /dev/null -w "entry=%{http_code}\\n" http://127.0.0.1/tongzhou/; curl -sS -o /dev/null -w "oldpc=%{http_code} loc=%{redirect_url}\\n" http://127.0.0.1/tongzhou/pc/; curl -sS -o /dev/null -w "oldhot=%{http_code} loc=%{redirect_url}\\n" http://127.0.0.1/tongzhou/pc/hot; curl -sS -o /dev/null -w "view=%{http_code}\\n" "http://127.0.0.1/tongzhou/view/hot?embed=1"')
c.close()
