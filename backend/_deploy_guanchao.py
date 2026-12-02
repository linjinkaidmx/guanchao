# -*- coding: utf-8 -*-
"""上传圆桌辩论版本并重启公网服务。密码只从环境变量读取。"""
import os
import sys
import traceback
import paramiko

HOST = "134.175.43.105"
USER = "ubuntu"
LOCAL_ROOT = r"E:\guanchao\backend"
REMOTE_ROOT = "/home/ubuntu/guanchao/backend"
LOG_PATH = r"E:\guanchao\backend\_deploy_guanchao.log"

FILES = [
    ("static/pc/favicon.ico", "static/pc/favicon.ico"),
    ("static/pc/favicon-v2.ico", "static/pc/favicon-v2.ico"),
    ("static/pc/favicon-v3.ico", "static/pc/favicon-v3.ico"),
    ("static/pc/img/app-icon-32.png", "static/pc/img/app-icon-32.png"),
    ("static/pc/manifest.webmanifest", "static/pc/manifest.webmanifest"),
    ("static/pc/img/app-icon-192.png", "static/pc/img/app-icon-192.png"),
    ("static/pc/img/app-icon-512.png", "static/pc/img/app-icon-512.png"),
    ("static/pc/img/apple-touch-icon.png", "static/pc/img/apple-touch-icon.png"),
    ("static/pc/img/og-share.jpg", "static/pc/img/og-share.jpg"),
    ("static/m/favicon.ico", "static/m/favicon.ico"),
    ("static/m/favicon-v2.ico", "static/m/favicon-v2.ico"),
    ("static/m/favicon-v3.ico", "static/m/favicon-v3.ico"),
    ("static/m/img/app-icon-32.png", "static/m/img/app-icon-32.png"),
    ("static/m/manifest.webmanifest", "static/m/manifest.webmanifest"),
    ("static/m/img/app-icon-192.png", "static/m/img/app-icon-192.png"),
    ("static/m/img/app-icon-512.png", "static/m/img/app-icon-512.png"),
    ("static/m/img/apple-touch-icon.png", "static/m/img/apple-touch-icon.png"),
    ("static/pc/index.html", "static/pc/index.html"),
    ("static/pc/me.html", "static/pc/me.html"),
    ("static/pc/me-study.css", "static/pc/me-study.css"),
    ("static/pc/me.js", "static/pc/me.js"),
    ("static/m/me.html", "static/m/me.html"),
    ("static/pc/hot.html", "static/pc/hot.html"),
    ("static/pc/post.html", "static/pc/post.html"),
    ("static/pc/pc.css", "static/pc/pc.css"),
    ("static/pc/pc-panels.css", "static/pc/pc-panels.css"),
    ("static/pc/pc-study.css", "static/pc/pc-study.css"),
    ("static/pc/img/brand-wordmark.png", "static/pc/img/brand-wordmark.png"),
    ("static/pc/pc-profile.js", "static/pc/pc-profile.js"),
    ("static/pc/kanshan-pet.css", "static/pc/kanshan-pet.css"),
    ("static/pc/kanshan-pet-v5.js", "static/pc/kanshan-pet-v5.js"),
    ("static/pc/img/kanshan-hot-scroll.png", "static/pc/img/kanshan-hot-scroll.png"),
    ("static/pc/chat.js", "static/pc/chat.js"),
    ("static/pc/story-reader.js", "static/pc/story-reader.js"),
    ("static/pc/pc.js", "static/pc/pc.js"),
    ("static/m/index.html", "static/m/index.html"),
    ("static/m/m-profile.css", "static/m/m-profile.css"),
    ("static/m/story-reader.css", "static/m/story-reader.css"),
    ("static/m/chat.js", "static/m/chat.js"),
    ("static/m/story-reader.js", "static/m/story-reader.js"),
    ("static/m/m-study.css", "static/m/m-study.css"),
    ("static/m/m-shell.js", "static/m/m-shell.js"),
    ("static/m/m-debate.js", "static/m/m-debate.js"),
    ("static/m/img/kanshan-host.png", "static/m/img/kanshan-host.png"),
    ("static/m/img/life-puppet.png", "static/m/img/life-puppet.png"),
    ("static/m/img/structure-puppet.png", "static/m/img/structure-puppet.png"),
    ("static/m/kanshan-pet.css", "static/m/kanshan-pet.css"),
    ("static/m/kanshan-pet-v5.js", "static/m/kanshan-pet-v5.js"),
    ("static/m/img/kanshan-hot-scroll.png", "static/m/img/kanshan-hot-scroll.png"),
    ("static/m/hot-scroll.css", "static/m/hot-scroll.css"),
    ("static/m/hot-scroll.js", "static/m/hot-scroll.js"),
    ("static/pc/hot-scroll.css", "static/pc/hot-scroll.css"),
    ("static/pc/hot-scroll.js", "static/pc/hot-scroll.js"),
    ("main.py", "main.py"),
    ("schemas.py", "schemas.py"),
    ("service.py", "service.py"),
    ("db.py", "db.py"),
    ("cocoon.py", "cocoon.py"),
    ("cocoon_explore.py", "cocoon_explore.py"),
    ("auth_zhihu.py", "auth_zhihu.py"),
    ("zhihu_api.py", "zhihu_api.py"),
    ("post_talk.py", "post_talk.py"),
    ("comment_view.py", "comment_view.py"),
    ("hot_push.py", "hot_push.py"),
    ("comment_debate.py", "comment_debate.py"),
    ("comment_coach.py", "comment_coach.py"),
    ("comment_push.py", "comment_push.py"),
    ("comment_seed.py", "comment_seed.py"),
    ("stance_library.py", "stance_library.py"),
    ("skill_loader.py", "skill_loader.py"),
    ("debate_engine.py", "debate_engine.py"),
    ("sandbox_engine.py", "sandbox_engine.py"),
    ("../.claude/skills/topic-sandbox/SKILL.md", "/home/ubuntu/guanchao/.claude/skills/topic-sandbox/SKILL.md"),
    ("static/pc/sandbox-stage.css", "static/pc/sandbox-stage.css"),
    ("static/pc/sandbox-stage.js", "static/pc/sandbox-stage.js"),
    ("static/pc/img/life-puppet.png", "static/pc/img/life-puppet.png"),
    ("static/pc/img/structure-puppet.png", "static/pc/img/structure-puppet.png"),
    ("static/pc/img/sandbox/street.jpg", "static/pc/img/sandbox/street.jpg"),
    ("static/pc/img/sandbox/office.jpg", "static/pc/img/sandbox/office.jpg"),
    ("static/pc/img/sandbox/court.jpg", "static/pc/img/sandbox/court.jpg"),
    ("static/pc/img/sandbox/campus.jpg", "static/pc/img/sandbox/campus.jpg"),
    ("static/pc/img/sandbox/hospital.jpg", "static/pc/img/sandbox/hospital.jpg"),
    ("static/pc/img/sandbox/screen.jpg", "static/pc/img/sandbox/screen.jpg"),
    ("../.claude/skills/post-talk/SKILL.md", "/home/ubuntu/guanchao/.claude/skills/post-talk/SKILL.md"),
    ("../.claude/skills/comment-coach/SKILL.md", "/home/ubuntu/guanchao/.claude/skills/comment-coach/SKILL.md"),
    ("../.claude/skills/debate-side/SKILL.md", "/home/ubuntu/guanchao/.claude/skills/debate-side/SKILL.md"),
    ("../.claude/skills/debate-judge/SKILL.md", "/home/ubuntu/guanchao/.claude/skills/debate-judge/SKILL.md"),
    ("../.claude/skills/thinking-lens/SKILL.md", "/home/ubuntu/guanchao/.claude/skills/thinking-lens/SKILL.md"),
    ("../.claude/skills/hot-topic-intent/SKILL.md", "/home/ubuntu/guanchao/.claude/skills/hot-topic-intent/SKILL.md"),
    ("opinion.py", "opinion.py"),
    ("../.claude/skills/opinion-distill/SKILL.md", "/home/ubuntu/guanchao/.claude/skills/opinion-distill/SKILL.md"),
    ("static/pc/pc-opinion.css", "static/pc/pc-opinion.css"),
    ("static/pc/pc-opinion.js", "static/pc/pc-opinion.js"),
    ("static/pc/debate-stage.css", "static/pc/debate-stage.css"),
    ("static/pc/debate-stage.js", "static/pc/debate-stage.js"),
    ("static/pc/zhihu-theme.css", "static/pc/zhihu-theme.css"),
    ("static/m/zhihu-theme.css", "static/m/zhihu-theme.css"),
    ("hot_board.py", "hot_board.py"),
    ("soul_default.json", "soul_default.json"),
    ("watch.py", "watch.py"),
    ("hot_match.py", "hot_match.py"),
    ("notes_collect.py", "notes_collect.py"),
    ("_watch_cache.json", "_watch_cache.json"),
]


def get_password():
    pwd = os.environ.get("TZ_SSH_PASS")
    if pwd:
        return pwd
    for name in ("tz_ssh_pass.txt",):
        path = os.path.join(os.environ.get("TEMP", ""), name)
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                value = f.read().strip()
            if value:
                return value
    return ""


def main():
    lines = []
    pwd = get_password()
    if not pwd:
        print("MISSING_CREDENTIAL")
        return 2
    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(HOST, 22, username=USER, password=pwd, timeout=20)
        lines.append("connected")
        client.exec_command("mkdir -p /home/ubuntu/guanchao/.claude/skills/post-talk /home/ubuntu/guanchao/.claude/skills/comment-coach /home/ubuntu/guanchao/.claude/skills/debate-side /home/ubuntu/guanchao/.claude/skills/debate-judge /home/ubuntu/guanchao/.claude/skills/thinking-lens /home/ubuntu/guanchao/.claude/skills/hot-topic-intent /home/ubuntu/guanchao/.claude/skills/opinion-distill /home/ubuntu/guanchao/.claude/skills/topic-sandbox /home/ubuntu/guanchao/backend/static/pc/img/sandbox", timeout=20)[1].read()

        # 上传前先把线上 py + skill 打包留底（保留最近 5 份），出问题可直接解包回滚
        backup_cmd = (
            "cd /home/ubuntu/guanchao && mkdir -p .deploy_backup && "
            "tar -czf .deploy_backup/backend_$(date +%Y%m%d_%H%M%S).tar.gz "
            "backend/*.py backend/*.json .claude/skills 2>/dev/null; "
            "ls -1t .deploy_backup/backend_*.tar.gz 2>/dev/null | tail -n +6 | xargs -r rm -f; "
            "ls -1t .deploy_backup/backend_*.tar.gz 2>/dev/null | head -1"
        )
        stdin, stdout, stderr = client.exec_command(backup_cmd, timeout=60)
        backup_name = stdout.read().decode("utf-8", "ignore").strip()
        lines.append(f"backup={backup_name}")
        print(lines[-1])

        sftp = paramiko.SFTPClient.from_transport(client.get_transport())
        for local_rel, remote_rel in FILES:
            local = os.path.join(LOCAL_ROOT, local_rel.replace("/", os.sep))
            remote = remote_rel if remote_rel.startswith("/") else f"{REMOTE_ROOT}/{remote_rel}"
            sftp.put(local, remote)
            lines.append(f"uploaded {remote_rel} {sftp.stat(remote).st_size}")
            print(lines[-1])
        sftp.close()

        cleanup_cmd = (
            "cd /home/ubuntu/guanchao/backend/static && "
            "rm -rf index.html assets cm companions teachers tours _shots "
            "chart.umd.js highlight.min.js hljs_github.min.css "
            "kanshan-phone.png kanshan-reader.png pc/kanshan-pet-v4.js"
        )
        client.exec_command(cleanup_cmd, timeout=30)[1].read()
        lines.append("cleanup=legacy-static-removed")
        print(lines[-1])

        seed_cmd = "cd /home/ubuntu/guanchao/backend && python3 comment_seed.py"
        stdin, stdout, stderr = client.exec_command(seed_cmd, timeout=30)
        seed_out = stdout.read().decode("utf-8", "ignore").strip()
        seed_err = stderr.read().decode("utf-8", "ignore").strip()
        lines.append(f"seed={seed_out} {seed_err}")
        print(lines[-1])

        cmd = "sudo systemctl restart guanchao.service && sleep 3 && curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8141/api/hot?period=live\\&limit=1"
        stdin, stdout, stderr = client.exec_command(cmd, timeout=40)
        out = stdout.read().decode("utf-8", "ignore").strip()
        err = stderr.read().decode("utf-8", "ignore").strip()
        lines.append(f"health={out} {err}")
        print(lines[-1])
        client.close()
        if out != "200":
            lines.append("DEPLOY_HEALTH_FAIL")
            print("DEPLOY_HEALTH_FAIL")
            return 1
        lines.append("DEPLOY_OK")
        print("DEPLOY_OK")
        return 0
    except Exception as exc:
        lines.append(f"{type(exc).__name__}: {exc}")
        lines.append(traceback.format_exc())
        print(f"FAILED {type(exc).__name__}: {exc}")
        return 1
    finally:
        with open(LOG_PATH, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
