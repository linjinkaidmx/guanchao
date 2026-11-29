# -*- coding: utf-8 -*-
"""观潮回归集（离线层）：不调模型、不连网、不读写数据库。

用法（在 backend 目录下）：
    .\\venv\\Scripts\\python.exe -m unittest discover -s tests -p "_test_*.py" -v

设计原则
--------
1. 只测"结构契约"和"纯函数"，不测模型输出内容 —— 模型每次措辞不同，断言文案必然抖动。
2. 每个断言都对应一个真实线上契约（前端上屏上限、缓存失效、失败兜底），
   改代码时如果打破契约，这里先红。
3. 新增改动的验收点直接追加到对应 TestCase，不新建文件。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND = os.path.dirname(_HERE)
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)


class SkillContractTest(unittest.TestCase):
    """5 个 SKILL.md 必须可读、长度达标、关键小节还在。"""

    FLOOR = {
        "hot-topic-intent": 1000,
        "comment-coach": 3500,
        "post-talk": 6500,
        "debate-side": 3500,
        "debate-judge": 4500,
    }

    def test_all_skills_readable(self):
        import skill_loader
        for name, floor in self.FLOOR.items():
            text = skill_loader.read_skill(name) or ""
            self.assertGreaterEqual(len(text), floor,
                                    "%s 读取失败或过短：%d 字" % (name, len(text)))

    def test_skill_cache_hit(self):
        import skill_loader
        a = skill_loader.read_skill("debate-side")
        b = skill_loader.read_skill("debate-side")
        self.assertEqual(a, b)
        self.assertIs(a, b, "缓存未命中：每次都在重读文件")

    def test_debate_skill_keeps_roles(self):
        import skill_loader
        side = skill_loader.read_skill("debate-side") or ""
        self.assertIn("独立上下文", side, "辩论席 Skill 又写回 Agent 措辞了")
        judge = skill_loader.read_skill("debate-judge") or ""
        self.assertIn("独立上下文", judge)

    def test_skill_text_preserves_newlines_for_prompt(self):
        """B2 回归：注入 prompt 的 Skill 文本必须保留换行（表格/JSON 示例不能压平）。"""
        import comment_coach
        fn = getattr(comment_coach, "_skill_text", None)
        if fn is None:
            self.skipTest("_skill_text 尚未引入（B2 未修）")
        raw = comment_coach._txt  # 对照：旧的压白版
        import skill_loader
        text = skill_loader.read_skill("comment-coach") or ""
        out = fn(text, 9000)
        self.assertIn("\n", out, "Skill 文本换行被压掉了")


class DebateEngineContractTest(unittest.TestCase):
    """前端舞台硬约束：4 幕、每幕 ≤10 条、每条 ≤100 字。"""

    def test_act_titles(self):
        import debate_engine
        self.assertEqual(len(debate_engine._ACT_TITLE), 4)
        joined = "".join(debate_engine._ACT_TITLE)
        for kw in ("立论", "驳论", "质询", "收束"):
            self.assertIn(kw, joined, "四幕合同被改了：缺 %s" % kw)

    def test_max_chars_is_screen_limit(self):
        import debate_engine
        self.assertEqual(debate_engine._MAX_CHARS, 100, "上屏上限被改，前端会截断丢句")

    def test_clean_truncates_without_dangling_comma(self):
        import debate_engine
        long_text = "这个问题的关键在于" + "我们必须承认代价最终由最弱的人承担，" * 12
        out = debate_engine._clean(long_text)
        self.assertLessEqual(len(out), 100)
        self.assertFalse(out.endswith(("，", "、", "；")),
                         "截断停在逗号上：%r" % out[-3:])
        self.assertTrue(out)

    def test_clean_strips_ordinal_prefix(self):
        import debate_engine
        self.assertNotIn("首先", debate_engine._clean("首先，这不是道德问题，而是成本问题"))
        self.assertNotIn("其次", debate_engine._clean("其次，谁来承担"))

    def test_clean_strips_markdown(self):
        import debate_engine
        out = debate_engine._clean("**加粗** 和 `代码` 还有 # 标题")
        for mark in ("**", "`", "# "):
            self.assertNotIn(mark, out)


class CommentViewContractTest(unittest.TestCase):
    """评论观点：无评论返回 None、缓存按内容失效、seed 样本可用。"""

    def test_no_comments_returns_none(self):
        import comment_view
        self.assertIsNone(comment_view.analysis({"id": 0, "comments": []}))
        self.assertIsNone(comment_view.analysis({"id": 0}))

    def test_content_hash_stable_and_order_sensitive(self):
        import comment_view
        a = [{"text": "样本一"}, {"text": "样本二"}]
        b = [{"text": "样本二"}, {"text": "样本一"}]
        self.assertEqual(comment_view._content_hash(a), comment_view._content_hash(a))
        self.assertNotEqual(comment_view._content_hash(a), comment_view._content_hash(b))
        self.assertEqual(len(comment_view._content_hash(a)), 40)

    def test_seed_sample_452_alive(self):
        import comment_view
        seed = comment_view._seed_for(
            {"title": "割断高空作业工人安全绳", "source_url": "https://www.zhihu.com/question/2105992057642865192"})
        self.assertTrue(seed, "452 的 seed 样本丢了，线上唯一有质量保证的路径会断")
        views = seed.get("stances") or seed.get("views") if isinstance(seed, dict) else None
        self.assertTrue(views, "seed 里既没有 stances 也没有 views")
        self.assertGreaterEqual(len(views), 2, "seed 观点少于 2 面，辩论无法对冲")

    def test_seed_sample_marks_source(self):
        """A2 回归：seed 必须自报来源，下游不能把它当真实评论聚类。"""
        import comment_view
        seed = comment_view._seed_views(
            {"title": "割断高空作业工人安全绳"},
            [{"text": "这种就该按故意杀人未遂重判", "likes": 3},
             {"text": "估计又是拘留赔钱了事", "likes": 2}])
        self.assertTrue(seed and seed.get("demo_sample"))
        self.assertTrue(seed.get("views"))
        self.assertEqual(seed["views"][0].get("source"), "seed")


class PostTalkContractTest(unittest.TestCase):
    """读帖共思：总问题不能被 5 条模板锁死。"""

    def test_core_questions_shape(self):
        import post_talk
        qs = post_talk._CORE_QUESTIONS
        self.assertGreaterEqual(len(qs), 4, "模板库被削到不足 4 类")
        for shape, q in qs.items():
            self.assertIsInstance(q, str)
            self.assertTrue(q.strip(), "shape=%s 的模板句为空" % shape)
            self.assertLessEqual(len(q), 80, "shape=%s 模板句过长，会被上屏截断" % shape)

    def test_core_question_source_switch(self):
        """B1 回归：开关在、且提示词随来源变化（模板才允许改一次）。"""
        import post_talk
        self.assertTrue(hasattr(post_talk, "_CORE_FROM_MODEL"))
        tpl = post_talk._turn_system("s", "stance",
                                     {"core_question": "这事的代价该谁承担？",
                                      "core_question_source": "template"}, ("stance",))
        mdl = post_talk._turn_system("s", "stance",
                                     {"core_question": "这事的代价该谁承担？",
                                      "core_question_source": "model"}, ("stance",))
        self.assertIn("模板兜底", tpl)
        self.assertNotIn("模板兜底", mdl)

    def test_keep_one_question_post_talk(self):
        """C1 回归：读帖共思的多问号回复应修剪，不该整条换模板。"""
        import post_talk
        out = post_talk._keep_one_question(
            "这一步你说得对，但代价被转移了。那你觉得最后该谁承担？还有别的可能吗？", 260)
        self.assertLessEqual(out.count("？") + out.count("?"), 1, out)
        self.assertIn("代价被转移了", out, "修剪把主判断句删了")


class CommentCoachContractTest(unittest.TestCase):
    """评论教练：立场判别正则仍能命中典型表述。"""

    def test_side_and_none_regex(self):
        import comment_coach
        self.assertTrue(comment_coach._SIDE_RE.search("我觉得应该支持，代价太低"))
        self.assertTrue(comment_coach._NONE_RE.search("我还没想好，两边都有道理"))
        self.assertTrue(comment_coach._SIDE_RE.search("我反对，风险太大"))

    def test_keep_one_question(self):
        """C1 回归：多问号应被修剪成一句，而不是整条打回模板。"""
        import comment_coach
        fn = getattr(comment_coach, "_keep_one_question", None)
        if fn is None:
            self.skipTest("_keep_one_question 尚未引入（C1 未修）")
        out = fn("这一步你说得对。那你觉得代价该谁承担？还有别的可能吗？", 100)
        self.assertLessEqual(out.count("？") + out.count("?"), 1, out)
        self.assertIn("代价该谁承担", out, "修剪把主句也删了")


class LensLibraryContractTest(unittest.TestCase):
    """视角卡：按话题检索、渲染必带盲点、字段齐全。"""

    def test_pick_by_topic(self):
        import stance_library
        cards = stance_library.pick("35 岁被裁了，投简历两个月没人要")
        self.assertTrue(cards, "年龄话题没命中任何卡")
        self.assertEqual(cards[0]["id"], "age-costline")

    def test_pick_empty_or_short(self):
        import stance_library
        self.assertEqual(stance_library.pick(""), [])
        self.assertEqual(stance_library.pick("你好"), [])

    def test_render_keeps_blindspot(self):
        import stance_library
        text = stance_library.render(stance_library.pick("天天加班，活越干越多"))
        self.assertIn("解释不了", text, "渲染时把盲点丢了")
        self.assertLessEqual(len(text), 420)

    def test_cards_wellformed(self):
        import stance_library
        for card in stance_library.CARDS:
            for key in ("id", "topics", "claim", "path", "blind", "quote", "source"):
                self.assertIn(key, card, "卡 %s 缺字段 %s" % (card.get("id"), key))
            self.assertTrue(card["topics"])
            self.assertLessEqual(len(card["claim"]), 40, "主张过长，prompt 会超预算")

    def test_lens_switch_wired(self):
        import comment_coach
        self.assertTrue(hasattr(comment_coach, "_LENS_ENABLED"))

    def test_pick_returns_opposing_side(self):
        """对冲契约：命中一张卡时必须同时给出它的对立卡。"""
        import stance_library
        cards = stance_library.pick("公司用 AI 把应届生的岗位砍了")
        ids = [c["id"] for c in cards]
        self.assertGreaterEqual(len(ids), 2, "只给了一张卡，模型会只拿单边立场")
        self.assertTrue(any(c.get("pair") in ids for c in cards), ids)

    def test_pair_ids_all_resolve(self):
        import stance_library
        for card in stance_library.CARDS:
            pair = card.get("pair")
            if pair:
                self.assertIn(pair, stance_library._BY_ID, "%s 的 pair 指向不存在的卡" % card["id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
