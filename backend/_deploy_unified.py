# -*- coding: utf-8 -*-
import os, paramiko
host='134.175.43.105'; user='ubuntu'; pwd=os.environ['TZ_SSH_PASS']
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host,22,username=user,password=pwd,timeout=20)
sftp=paramiko.SFTPClient.from_transport(c.get_transport())
files = [
 ('main.py', '/home/ubuntu/tongzhou/backend/main.py'),
 ('requirements.txt', '/home/ubuntu/tongzhou/backend/requirements.txt'),
 ('static/pc/index.html', '/home/ubuntu/tongzhou/backend/static/pc/index.html'),
 ('static/pc/hot.html', '/home/ubuntu/tongzhou/backend/static/pc/hot.html'),
 ('static/pc/me.html', '/home/ubuntu/tongzhou/backend/static/pc/me.html'),
 ('static/pc/post.html', '/home/ubuntu/tongzhou/backend/static/pc/post.html'),
 ('static/pc/pc.css', '/home/ubuntu/tongzhou/backend/static/pc/pc.css'),
 ('static/pc/pc.js', '/home/ubuntu/tongzhou/backend/static/pc/pc.js'),
 ('static/pc/story-reader.js', '/home/ubuntu/tongzhou/backend/static/pc/story-reader.js'),
]
for src, dst in files:
    local = os.path.join(r'E:\tongzhou\backend', src.replace('/', os.sep))
    sftp.put(local, dst)
    print('uploaded', src, sftp.stat(dst).st_size)
sftp.close(); c.close()
