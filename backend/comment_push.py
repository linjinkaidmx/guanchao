"""评论争议卡的主动推送：只负责把好奇心勾起来，不把立场摊在卡上。"""
import re

import db
import comment_debate


def _clean_title(value):
    t = re.sub(r"\s*[-—|]\s*知乎.*$", "", str(value or "").strip())
    return t.strip()[:110]


def _card(post, analysis):
    views = (analysis or {}).get("views") or (analysis or {}).get("stances") or []
    return {
        "type": "comment",
        "post_id": int(post.get("id") or 0),
        "title": _clean_title(post.get("title") or "这条帖子"),
        "post_summary": str((analysis or {}).get("summary") or post.get("summary") or "").strip()[:180],
        "conflict_focus": str((analysis or {}).get("focus") or "").strip()[:120],
        "stance_count": len(views),
        "view_count": len(views),
        "sample_n": int((analysis or {}).get("sample_n") or 0),
        "comment_total": int((analysis or {}).get("comment_total") or 0),
        "source_url": str(post.get("source_url") or ""),
        "cta": "进去看看他们吵什么",
    }


def build_bundle(uid):
    """挑一条有真实评论、且没给这个用户推过的帖子。没有就返回 None。"""
    for post in db.list_comment_posts(30):
        pid = int(post.get("id") or 0)
        if not pid or db.story_pushed_before(uid, pid):
            continue
        analysis = comment_debate.analysis(post)
        if not analysis:
            continue
        n = len(analysis.get("views") or analysis.get("stances") or [])
        if n < 2:
            continue
        card = _card(post, analysis)
        message = ("这条帖子评论区吵起来了。不是一条观点，是几种说法各说各的。"
                   "你先看看他们在争什么，看完我想听你的看法。")
        return {
            "mode": "comment",
            "topic_key": "comment:%d" % pid,
            "topic_title": _clean_title(post.get("title") or "")[:120],
            "message": message,
            "cards": [card],
            "post_ids": [pid],
        }
    return None
