# -*- coding: utf-8 -*-
import os
import sys
import traceback
import paramiko

HOST = "134.175.43.105"
USER = "ubuntu"
REMOTE_ROOT = "/home/ubuntu/tongzhou/backend/static/pc"
LOG_PATH = r"E:\tongzhou\backend\_deploy_pet_host.log"

FILES = [
    ("static/pc/index.html", "index.html"),
    ("static/pc/kanshan-pet.css", "kanshan-pet.css"),
    ("static/pc/kanshan-pet-v5.js", "kanshan-pet-v5.js"),
    ("static/pc/img/kanshan-host.png", "img/kanshan-host.png"),
    ("static/pc/img/life-puppet.png", "img/life-puppet.png"),
    ("static/pc/img/structure-puppet.png", "img/structure-puppet.png"),
]


def get_password():
    pwd = os.environ.get("TZ_SSH_PASS")
    if pwd:
        return pwd
    candidates = [
        os.path.join(os.environ.get("TEMP", ""), "tz_ssh_pass.txt"),
        os.path.join(os.environ.get("TMP", ""), "tz_ssh_pass.txt"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                value = f.read().strip()
            if value:
                return value
    return ""


def write_log(lines):
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    lines = []
    pwd = get_password()
    if not pwd:
        write_log(["MISSING_CREDENTIAL"])
        print("MISSING_CREDENTIAL")
        return 2

    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(HOST, 22, username=USER, password=pwd, timeout=20)
        lines.append("connected")
        sftp = paramiko.SFTPClient.from_transport(client.get_transport())

        for rel, name in FILES:
            local = os.path.join(r"E:\tongzhou\backend", rel.replace("/", os.sep))
            remote = f"{REMOTE_ROOT}/{name}"
            sftp.put(local, remote)
            stat = sftp.stat(remote)
            lines.append(f"uploaded {name} {stat.st_size}")
            print(f"uploaded {name} {stat.st_size}")

        sftp.close()
        stdin, stdout, stderr = client.exec_command(
            f"chmod 644 {REMOTE_ROOT}/index.html {REMOTE_ROOT}/kanshan-pet.css "
            f"{REMOTE_ROOT}/kanshan-pet-v5.js {REMOTE_ROOT}/img/kanshan-host.png "
            f"{REMOTE_ROOT}/img/life-puppet.png {REMOTE_ROOT}/img/structure-puppet.png"
        )
        stdout.channel.recv_exit_status()
        client.close()
        lines.append("DEPLOY_OK")
        write_log(lines)
        print("DEPLOY_OK")
        return 0
    except Exception as exc:
        lines.append(f"{type(exc).__name__}: {exc}")
        lines.append(traceback.format_exc())
        write_log(lines)
        print(f"FAILED {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
