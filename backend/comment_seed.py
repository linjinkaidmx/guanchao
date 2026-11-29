"""把第一批真实评论样本补进帖子库；只用于有公开评论语料的样片帖。"""
import db

COMMENTS = [
    {"content": "我一直觉得割安全绳这种事情很荒谬，但是感觉割安全绳这种新闻都不是个例了。。。这真的是人类能干出来的吗？", "side": "motive", "likes": 0},
    {"content": "不说各种奇葩案例，单单我追的《车祸警示录》，都有一堆的非人类了", "side": "motive", "likes": 0},
    {"content": "这算谋杀未遂吧", "side": "punish", "likes": 0},
    {"content": "杀人未遂加危害公共安全呗，不判这个那以后大家就可以肆无忌惮的割绳子了", "side": "punish", "likes": 0},
    {"content": "判不了一点，最后活个稀泥顶多拘留15天。", "side": "skeptic", "likes": 0},
    {"content": "这不就是杀人吗", "side": "punish", "likes": 0},
    {"content": "短剧里的脑残恶毒反派现实里真有啊？？？", "side": "motive", "likes": 0},
    {"content": "这个应该是很经典的“间接故意”，就是我知道割绳子会死人，但无所谓，我照做不误。这根绳子是一根加了钢丝的防割绳，所以没被割断。所以应该是属于故意杀人未遂，可以吃上国家饭了。", "side": "punish", "likes": 0},
    {"content": "动机是啥？", "side": "motive", "likes": 0},
    {"content": "谋杀未遂，该咋判咋判呗，有什么讨论的，难道天又黑了？", "side": "punish", "likes": 0},
    {"content": "难道天不黑？", "side": "skeptic", "likes": 0},
    {"content": "不应该是故意杀人未遂吗？", "side": "punish", "likes": 0},
    {"content": "按故意杀人未遂处理", "side": "punish", "likes": 0},
]


def seed():
    c = db._conn_checked()
    row = c.execute(
        "SELECT id, title FROM story_posts WHERE source_url LIKE ?"
        " OR title LIKE ? ORDER BY id DESC LIMIT 1",
        ("%2105992057642865192%", "%割断高空作业工人安全绳%"),
    ).fetchone()
    if not row:
        print("NO_SAMPLE_POST")
        return False
    db.update_story_post_comments(int(row["id"]), COMMENTS, comment_count=271, vote_count=1405)
    print("SEEDED %s %s" % (row["id"], row["title"][:60]))
    return True


if __name__ == "__main__":
    seed()
