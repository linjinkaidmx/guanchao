# -*- coding: utf-8 -*-
import os, paramiko
host='134.175.43.105'; user='ubuntu'; pwd=os.environ['TZ_SSH_PASS']
c=paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host,22,username=user,password=pwd,timeout=20)
sftp=paramiko.SFTPClient.from_transport(c.get_transport())
sftp.put(r'E:\tongzhou\backend\static\pc\post.html','/home/ubuntu/tongzhou/backend/static/pc/post.html')
sftp.close(); c.close(); print('post.html uploaded')
