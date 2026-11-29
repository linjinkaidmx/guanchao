# -*- coding: utf-8 -*-
import os, time, paramiko
from pathlib import Path

host = '134.175.43.105'
user = 'ubuntu'
pwd = os.environ['TZ_SSH_PASS']
local = r'C:\Users\ASUS\AppData\Local\Temp\tongzhou_deploy.zip'
remote = '/home/ubuntu/tongzhou_deploy.zip'

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host, 22, username=user, password=pwd, timeout=20)
t = c.get_transport()
t.set_keepalive(15)
sftp = paramiko.SFTPClient.from_transport(t)
sftp.put(local, remote)
print('uploaded', sftp.stat(remote).st_size)
sftp.close()
cmd = 'ls -lh /home/ubuntu/tongzhou_deploy.zip; df -h /home | tail -1; ps -ef | grep -E "uvicorn|nginx" | grep -v grep | head -10'
stdin, stdout, stderr = c.exec_command(cmd, timeout=30)
print(stdout.read().decode('utf-8','replace'))
print('ERR', stderr.read().decode('utf-8','replace')[:1000])
c.close()
