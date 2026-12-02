"""观潮 · SQLite 存储层。

用标准库 sqlite3 实现（零新增依赖），存储账号、对话、故事、热榜、画像与共思数据。
- WAL 模式 + 单连接 + 全局线程锁，MVP 并发量下安全可靠
- JSON 字段统一落在 TEXT 列，后续加字段无需频繁迁移表结构
"""
import json
import os
import re
import sqlite3
import threading
import time
import uuid

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
# 允许用环境变量指定库文件：测试用独立库，避免污染本地开发数据
DB_FILE = os.environ.get("ZHIYI_DB") or os.path.join(DATA_DIR, "zhiyi.db")

# 用可重入锁：create_profile / update_profile_password 在持锁状态下会再调用
# 同样带锁的 find_profile_by_nickname，普通 Lock 会死锁，RLock 允许同线程重入。
_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def init_db():
    global _conn
    os.makedirs(DATA_DIR, exist_ok=True)
    _conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode=WAL")
    _conn.execute("PRAGMA busy_timeout=5000")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nickname TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            auth_nonce TEXT NOT NULL,
            recovery_hash TEXT,
            phone TEXT DEFAULT '',
            client_id TEXT DEFAULT '',
            registered_at INTEGER DEFAULT 0,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS errorbook (
            id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            data TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0,
            PRIMARY KEY (user_id, id)
        )
        """
    )
    # 原表以 id 全局唯一，会让不同账号相同 id 相互覆盖。事务迁移保留现存数据。
    pk = [r['name'] for r in sorted(_conn.execute('PRAGMA table_info(errorbook)').fetchall(), key=lambda r: r['pk']) if r['pk']]
    if pk != ['user_id', 'id']:
        with _conn:
            _conn.execute('CREATE TABLE errorbook_scoped (id TEXT NOT NULL, user_id TEXT NOT NULL, data TEXT NOT NULL, updated_at INTEGER DEFAULT 0, PRIMARY KEY(user_id,id))')
            _conn.execute('INSERT INTO errorbook_scoped SELECT id,user_id,data,updated_at FROM errorbook')
            _conn.execute('DROP TABLE errorbook')
            _conn.execute('ALTER TABLE errorbook_scoped RENAME TO errorbook')
    _conn.execute('CREATE TABLE IF NOT EXISTS errorbook_deleted (user_id TEXT NOT NULL, id TEXT NOT NULL, deleted_at INTEGER NOT NULL, PRIMARY KEY(user_id,id))')
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_errorbook_user ON errorbook(user_id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            normalized TEXT NOT NULL,
            subject TEXT DEFAULT '',
            knowledge_points TEXT DEFAULT '[]',
            answer TEXT DEFAULT '',
            result TEXT NOT NULL,
            hit_count INTEGER DEFAULT 0,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_stats (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_profile (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT DEFAULT '',
            content TEXT NOT NULL,
            contact TEXT DEFAULT '',
            version TEXT DEFAULT '',
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analysis_cache (
            hash TEXT PRIMARY KEY,
            result TEXT NOT NULL,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS variant_cache (
            hash TEXT PRIMARY KEY,
            result TEXT NOT NULL,
            hit_count INTEGER DEFAULT 0,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_courses (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_sessions (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_exams (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_bank_subject ON question_bank(subject)")
    # 2026-10-08 精准出题：用户知识点画像状态（伴学讲崩/讲通计数 + 方向轮换游标 + 近期去重）
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_kp_state (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    # ---------------- 社区（学习小组 + 论坛） ----------------
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS groups (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            owner_id TEXT NOT NULL,
            invite_code TEXT UNIQUE NOT NULL,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS group_members (
            group_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            role TEXT DEFAULT 'member',
            joined_at INTEGER DEFAULT 0,
            PRIMARY KEY (group_id, user_id)
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_group_members_user ON group_members(user_id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS group_messages (
            id TEXT PRIMARY KEY,
            group_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            type TEXT DEFAULT 'text',
            content TEXT NOT NULL,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_group_messages_group ON group_messages(group_id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS forum_posts (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            type TEXT DEFAULT 'thought',
            title TEXT DEFAULT '',
            content TEXT DEFAULT '',
            card TEXT DEFAULT '',
            created_at INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_forum_posts_created ON forum_posts(created_at)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS forum_comments (
            id TEXT PRIMARY KEY,
            post_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_forum_comments_post ON forum_comments(post_id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS forum_likes (
            post_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            created_at INTEGER DEFAULT 0,
            PRIMARY KEY (post_id, user_id)
        )
        """
    )
    # ---------------- 班级模块（作业 / 提交 / 报告） ----------------
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS homework (
            id TEXT PRIMARY KEY,
            class_id TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT DEFAULT '',
            reference TEXT DEFAULT '',
            due_at INTEGER DEFAULT 0,
            created_by TEXT NOT NULL,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_homework_class ON homework(class_id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS homework_submissions (
            id TEXT PRIMARY KEY,
            homework_id TEXT NOT NULL,
            class_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            image TEXT DEFAULT '',
            note TEXT DEFAULT '',
            transcript TEXT DEFAULT '',
            score REAL DEFAULT -1,
            feedback TEXT DEFAULT '',
            graded_at INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0,
            UNIQUE(homework_id, user_id)
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_hsub_homework ON homework_submissions(homework_id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS homework_report (
            homework_id TEXT PRIMARY KEY,
            report TEXT DEFAULT '',
            created_at INTEGER DEFAULT 0
        )
        """
    )
    # 老师布置作业的题目图片（最多 9 张；独立表避免列表/详情接口把大图带出来）
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS homework_images (
            id TEXT PRIMARY KEY,
            homework_id TEXT NOT NULL,
            idx INTEGER DEFAULT 0,
            image TEXT NOT NULL
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_hwimg_hw ON homework_images(homework_id)")
    # 班级笔记 / 知识点（老师发布，学生可保存到错题学习）
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS class_notes (
            id TEXT PRIMARY KEY,
            class_id TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT DEFAULT '',
            created_by TEXT NOT NULL,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_class_notes_class ON class_notes(class_id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS note_images (
            id TEXT PRIMARY KEY,
            note_id TEXT NOT NULL,
            idx INTEGER DEFAULT 0,
            image TEXT NOT NULL
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_noteimg_note ON note_images(note_id)")
    # 班级测试（选择 + 填空，限时，排名）。paper 存完整题目（含答案，不下发学生端）
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS class_tests (
            id TEXT PRIMARY KEY,
            class_id TEXT NOT NULL,
            title TEXT NOT NULL,
            duration_sec INTEGER DEFAULT 600,
            paper TEXT DEFAULT '[]',
            question_count INTEGER DEFAULT 0,
            total_score REAL DEFAULT 0,
            created_by TEXT NOT NULL,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_class_tests_class ON class_tests(class_id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS class_test_attempts (
            id TEXT PRIMARY KEY,
            test_id TEXT NOT NULL,
            class_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            answers TEXT DEFAULT '[]',
            score REAL DEFAULT 0,
            correct_count INTEGER DEFAULT 0,
            duration_sec INTEGER DEFAULT 0,
            started_at INTEGER DEFAULT 0,
            submitted_at INTEGER DEFAULT 0,
            is_timeout INTEGER DEFAULT 0,
            UNIQUE(test_id, user_id)
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_cta_test ON class_test_attempts(test_id)")
    # ---------------- 伴学角色（聊天历史 + 个性化偏好） ----------------
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS companion_msgs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            character_id TEXT NOT NULL,
            role TEXT NOT NULL,            -- 'user' | 'assistant'
            kind TEXT DEFAULT 'chat',      -- 'chat' | 'quiz'
            content TEXT NOT NULL,
            meta TEXT DEFAULT '',          -- JSON：{source, question_id, ...}
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_comp_msgs_user ON companion_msgs(user_id, character_id, created_at)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS companion_pref (
            user_id TEXT NOT NULL,
            character_id TEXT NOT NULL,
            name TEXT DEFAULT '',
            size_scale REAL DEFAULT 1.0,
            updated_at INTEGER DEFAULT 0,
            PRIMARY KEY (user_id, character_id)
        )
        """
    )
    _ensure_columns(_conn, "companion_pref", {"memory": "TEXT DEFAULT ''"})
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS companion_intimacy (
            user_id TEXT NOT NULL,
            character_id TEXT NOT NULL,
            exp INTEGER DEFAULT 0,          -- 累计经验（每 50 点升一级，Lv1-7 封顶）
            updated_at INTEGER DEFAULT 0,
            PRIMARY KEY (user_id, character_id)
        )
        """
    )
    # ---------------- p20 多会话聊天记录（每次进入伙伴页新开一条，记忆按会话隔离） ----------------
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS companion_sessions (
            id TEXT PRIMARY KEY,           -- uuid hex
            user_id TEXT NOT NULL,
            character_id TEXT NOT NULL,
            title TEXT DEFAULT '',         -- 自动取首句前 18 字 / 用户重命名
            msg_count INTEGER DEFAULT 0,   -- 冗余计数（抽屉列表展示 + 长期记忆触发）
            created_at INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_comp_sess_user ON companion_sessions(user_id, character_id, updated_at)")
    # ---------------- 思考档案：每场读帖/思辨会话沉淀成一个“问题域”目录条目 ----------------
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS thought_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            character_id TEXT NOT NULL DEFAULT 'default',
            session_id TEXT NOT NULL,
            topic_key TEXT DEFAULT '',
            title TEXT DEFAULT '',
            question TEXT DEFAULT '',
            source_title TEXT DEFAULT '',
            source_label TEXT DEFAULT '',
            turn_count INTEGER DEFAULT 0,
            material_count INTEGER DEFAULT 0,
            msg_count INTEGER DEFAULT 0,
            confidence REAL DEFAULT 0,
            created_at INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0,
            UNIQUE(user_id, character_id, session_id)
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_thought_user ON thought_records(user_id, character_id, updated_at)")
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_thought_topic ON thought_records(user_id, character_id, topic_key)")
    # ---------------- 观潮 P2 故事记忆库（AI 研友的人格素材，全部来自真实上岸经验贴，可溯源） ----------------
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS story_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            source_url TEXT DEFAULT '',
            source_author TEXT DEFAULT '知乎用户',
            summary TEXT DEFAULT '',        -- 300 字内全文摘要（共读卡片展示用）
            content TEXT DEFAULT '',        -- 原帖全文（共读 + 蒸馏素材）
            author_avatar TEXT DEFAULT '',   -- 作者头像
            vote_count INTEGER DEFAULT 0,    -- 赞同数
            comment_count INTEGER DEFAULT 0, -- 评论总数
            comments TEXT DEFAULT '',        -- 热评 JSON（[{content, author}]）
            tags TEXT DEFAULT '',            -- 分类标签，逗号分隔
            source_kind TEXT DEFAULT '',      -- zhuanlan / answer / question
            content_kind TEXT DEFAULT '',     -- full / summary / video
            word_count INTEGER DEFAULT 0,
            quality_score REAL DEFAULT 0,
            domain TEXT DEFAULT '',           -- 一级领域（库存内容分类）
            subdomain TEXT DEFAULT '',        -- 二级模块
            published_at TEXT DEFAULT '',     -- 原帖/视频真实发布时间
            batch TEXT DEFAULT '',            -- 库存批次
            analysis TEXT DEFAULT '',         -- 刘看山式分析/可讨论点
            created_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _ensure_columns(_conn, "story_posts", {
        "author_avatar": "TEXT DEFAULT ''", "vote_count": "INTEGER DEFAULT 0",
        "comment_count": "INTEGER DEFAULT 0", "comments": "TEXT DEFAULT ''",
        "tags": "TEXT DEFAULT ''", "source_kind": "TEXT DEFAULT ''",
        "content_kind": "TEXT DEFAULT ''", "word_count": "INTEGER DEFAULT 0",
        "quality_score": "REAL DEFAULT 0", "domain": "TEXT DEFAULT ''",
        "subdomain": "TEXT DEFAULT ''", "published_at": "TEXT DEFAULT ''",
        "batch": "TEXT DEFAULT ''", "analysis": "TEXT DEFAULT ''"})
    # 每日一条主动推送（同一天同一用户只落一条，靠唯一索引兜底）
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS story_push (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT NOT NULL DEFAULT '',
            push_date TEXT NOT NULL DEFAULT '',
            post_id INTEGER NOT NULL DEFAULT 0,
            reason TEXT DEFAULT '',
            unread INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            read_at TEXT DEFAULT ''
        )
        """
    )
    _conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_story_push_uid_date ON story_push(uid, push_date)"
    )
    # 每日热点推送：一天一条，记录话题和一篇帖子，供去重/复盘
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS hot_push (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT NOT NULL DEFAULT '',
            push_date TEXT NOT NULL DEFAULT '',
            topic_key TEXT DEFAULT '',
            topic_title TEXT DEFAULT '',
            score REAL DEFAULT 0,
            post_ids TEXT DEFAULT '',
            message TEXT DEFAULT '',
            source_kind TEXT DEFAULT '',
            content_kind TEXT DEFAULT '',
            word_count INTEGER DEFAULT 0,
            quality_score REAL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            read_at TEXT DEFAULT ''
        )
        """
    )
    _ensure_columns(_conn, "hot_push", {
        "source_kind": "TEXT DEFAULT ''", "content_kind": "TEXT DEFAULT ''",
        "word_count": "INTEGER DEFAULT 0", "quality_score": "REAL DEFAULT 0"})
    _conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_hot_push_uid_date ON hot_push(uid, push_date)"
    )
    # 推送负反馈：用户点“不感兴趣”后，按领域降权/停推，避免越推越偏
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS push_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT NOT NULL DEFAULT '',
            post_id INTEGER NOT NULL DEFAULT 0,
            domain TEXT DEFAULT '',
            feedback TEXT DEFAULT 'not_interested',
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_push_feedback_uid_time"
        " ON push_feedback(uid, created_at)"
    )
    # 热榜历史快照：知乎公开接口只有实时总榜，周/月/年由本地按日期累积后聚合
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS hot_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_date TEXT NOT NULL DEFAULT '',
            snapshot_at INTEGER NOT NULL DEFAULT 0,
            topic_key TEXT NOT NULL DEFAULT '',
            rank INTEGER NOT NULL DEFAULT 0,
            title TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            summary TEXT DEFAULT '',
            heat_text TEXT DEFAULT '',
            heat_value REAL DEFAULT 0,
            created_at INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    _conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_hot_date_topic"
        " ON hot_history(snapshot_date, topic_key)"
    )
    _conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_hot_date_rank"
        " ON hot_history(snapshot_date, rank)"
    )
    # 共思会话：刘看山陪用户把一篇帖子的判断想透（不是辩论，不记录输赢）
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS thinking_session (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT NOT NULL DEFAULT '',
            post_id INTEGER NOT NULL DEFAULT 0,
            stage TEXT NOT NULL DEFAULT 'open',
            round INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now','localtime')),
            updated_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_thinking_uid_post ON thinking_session(uid, post_id)"
    )
    # 读帖深聊：单篇帖子回到对话页后的 3—5 轮会话，整段 state 以 JSON 落库
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS post_talk_session (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT NOT NULL DEFAULT '',
            post_id INTEGER NOT NULL DEFAULT 0,
            chat_session_id TEXT NOT NULL DEFAULT '',
            stage TEXT NOT NULL DEFAULT 'open',
            user_turns INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now','localtime')),
            updated_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_post_talk_uid_chat"
        " ON post_talk_session(uid, chat_session_id, status)"
    )
    # 评论观点：按帖子内容哈希缓存结构化 multi-view 结果
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS comment_view (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL DEFAULT 0,
            content_hash TEXT NOT NULL DEFAULT '',
            sample_n INTEGER NOT NULL DEFAULT 0,
            comment_total INTEGER NOT NULL DEFAULT 0,
            data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT DEFAULT (datetime('now','localtime')),
            updated_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_comment_view_post_hash"
        " ON comment_view(post_id, content_hash)"
    )
    # 评论共思回流：只存用户这次说过的话，不生成永久立场标签
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS comment_reflection (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT NOT NULL DEFAULT '',
            session_id TEXT NOT NULL DEFAULT '',
            post_id INTEGER NOT NULL DEFAULT 0,
            user_text TEXT NOT NULL DEFAULT '',
            side TEXT NOT NULL DEFAULT '',
            reply TEXT NOT NULL DEFAULT '',
            created_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_comment_reflection_uid ON comment_reflection(uid, created_at)"
    )
    # 热榜快照：全局一份，避免每个用户/每次重启都去烧有限的 hot_list 额度
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS hot_snapshot (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            fetched_at INTEGER NOT NULL DEFAULT 0,
            items TEXT NOT NULL DEFAULT '[]'
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS story_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            character_id TEXT NOT NULL DEFAULT 'default',   -- 绑定到哪个 AI 研友
            post_id INTEGER DEFAULT 0,                      -- 关联 story_posts.id
            source_title TEXT DEFAULT '',
            source_url TEXT DEFAULT '',
            source_author TEXT DEFAULT '知乎用户',
            event TEXT DEFAULT '',          -- 发生了什么
            emotion TEXT DEFAULT '',        -- 情绪基调
            lesson TEXT DEFAULT '',         -- 学到什么/教训
            quote TEXT DEFAULT '',          -- 原帖金句
            tags TEXT DEFAULT '',           -- 逗号分隔：二战,数学,心态崩,逆袭...
            created_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_story_mem_char ON story_memory(character_id, id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS companion_proactive (
            user_id TEXT PRIMARY KEY,       -- 观潮 P3：研友主动分享频控（每天每用户最多 1 条）
            last_date TEXT DEFAULT ''       -- 最近一次主动分享的日期 YYYY-MM-DD
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS interview_session (
            id INTEGER PRIMARY KEY AUTOINCREMENT,   -- 观潮 P7：AI 模拟面试会话（对话模式，非工具）
            user_id TEXT NOT NULL,
            character_id TEXT NOT NULL DEFAULT 'default',
            interview_type TEXT DEFAULT '综合面试',  -- 综合面试 / 专业课面试 / 英语面试
            status TEXT DEFAULT 'ongoing',           -- ongoing / finished / stopped
            q_index INTEGER DEFAULT 0,               -- 当前第几题（0=还没出题）
            q_total INTEGER DEFAULT 5,               -- 计划题数
            questions TEXT DEFAULT '[]',             -- JSON: [{q, answer, comment}] 每题问答与点评
            report TEXT DEFAULT '',                  -- 结束后的总评报告
            created_at TEXT,                         -- 毫秒时间戳
            updated_at TEXT
        )
        """
    )
    _conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_interview_uid ON interview_session(user_id, character_id, status)"
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS companion_profile (
            user_id TEXT NOT NULL,
            character_id TEXT NOT NULL DEFAULT 'default',
            profile_json TEXT DEFAULT '{}', -- 观潮 P7：结构化用户画像 {profile:{...}, recent, concerns:[...], last_distill_at}
            version INTEGER DEFAULT 0,      -- 每次保存 +1（并发防覆盖的乐观标记）
            updated_at TEXT DEFAULT '',
            PRIMARY KEY (user_id, character_id)
        )
        """
    )
    # 首次进入的信息食谱：用户自述的兴趣、话题关系、面对异见的反应和想要的帮助。
    # 只存用户自己选的标签，不存自由文本；可随时重选或删除。
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS onboarding_profile (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL DEFAULT '{}',
            skipped INTEGER DEFAULT 0,
            created_at INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0
        )
        """
    )

    # 信息茧房画像：只落派生结论，不落收藏原文；可随时重建。
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cocoon_profile (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    # 换一个视角：一次检索计划 + 结果卡片；可按用户和画像版本缓存。
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cocoon_explore_runs (
            run_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            gap TEXT DEFAULT '',
            query_plan TEXT DEFAULT '{}',
            cards TEXT DEFAULT '[]',
            status TEXT DEFAULT '',
            profile_updated_at INTEGER DEFAULT 0,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_cocoon_explore_runs_user
        ON cocoon_explore_runs (user_id, gap, created_at)
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cocoon_explore_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            run_id TEXT DEFAULT '',
            url TEXT DEFAULT '',
            feedback TEXT DEFAULT '',
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_cocoon_explore_feedback_user
        ON cocoon_explore_feedback (user_id, created_at)
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_plan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            character_id TEXT DEFAULT 'default',
            target_school TEXT DEFAULT '',  -- 目标院校
            target_major TEXT DEFAULT '',   -- 目标专业
            subjects TEXT DEFAULT '',       -- 考试科目，逗号分隔
            exam_date TEXT DEFAULT '',      -- 初试日期 YYYY-MM-DD
            daily_hours REAL DEFAULT 3,     -- 每天可投入小时数
            foundation TEXT DEFAULT '',     -- 基础情况与薄弱项
            plan_text TEXT DEFAULT '',      -- 计划全文（对话里展示的版本）
            phases TEXT DEFAULT '[]',       -- JSON: [{name, range, focus}]
            active INTEGER DEFAULT 1,       -- 当前生效计划（新建自动顶掉旧计划）
            created_at TEXT DEFAULT (datetime('now','localtime')),
            updated_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    # 计划表（学习栏）：总目标 + 分科进度（后续由 skill 填充）
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_curriculum (
            user_id TEXT PRIMARY KEY,
            overall_goal TEXT DEFAULT '',     -- 总目标描述
            overall_progress INTEGER DEFAULT 0, -- 总进度 0-100
            subjects TEXT DEFAULT '[]',        -- JSON: [{name, progress, note}] 每门课进度
            daily_minutes_target INTEGER DEFAULT 0, -- 今日预计学习分钟数
            created_at TEXT DEFAULT (datetime('now','localtime')),
            updated_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    # 今日计划条目（可打勾完成）；按日期隔离
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_task (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            task_date TEXT DEFAULT '',         -- YYYY-MM-DD
            content TEXT DEFAULT '',           -- 计划内容
            done INTEGER DEFAULT 0,            -- 0 未完成 / 1 已完成
            minutes INTEGER DEFAULT 0,         -- 这条计划累计专注分钟数（番茄钟按任务记账）
            sort_order INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_daily_task_user ON daily_task(user_id, task_date)")
    # 学科计划（plan-designer skill 落库）：每科教材/学法/每天多少分钟/总量/进度
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS plan_subject (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            plan_id INTEGER DEFAULT 0,          -- 关联的 study_plan.id
            subject TEXT DEFAULT '',            -- 科目名，如 数学二 / 408 / 英语二
            materials TEXT DEFAULT '',          -- 教材/资料
            approach TEXT DEFAULT '',           -- 怎么学（过几遍/刷题/背）
            daily_minutes INTEGER DEFAULT 0,    -- 每天在这科上投入的分钟（0=今天不学）
            total_minutes INTEGER DEFAULT 0,    -- 这一轮规划的总量（分钟，参考值）
            total_days INTEGER DEFAULT 0,       -- 总任务拆分的天数（分母：完成一天=1/total_days）
            done_days INTEGER DEFAULT 0,        -- 已完成天数（按天计，不看当天学了多久）
            cycle_minutes INTEGER DEFAULT 0,    -- 备用：一轮分钟基准
            done_minutes INTEGER DEFAULT 0,     -- 已完成分钟（参考值/番茄钟时长）
            progress INTEGER DEFAULT 0,         -- 0-100，done_days/total_days 推算，两位小数
            sort_order INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            updated_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_plan_subject_user ON plan_subject(user_id, subject)")
    _ensure_columns(_conn, "plan_subject", {"cycle_minutes": "INTEGER DEFAULT 0",
                                            "total_days": "INTEGER DEFAULT 0",
                                            "done_days": "INTEGER DEFAULT 0"})
    # 启动归一：没设天数的按「总量 ÷ 每天分钟」折算；再按完成天数重算进度
    _conn.execute(
        "UPDATE plan_subject SET total_days = MAX(1, CAST(ROUND(total_minutes * 1.0 / daily_minutes) AS INTEGER))"
        " WHERE total_days <= 0 AND daily_minutes > 0"
    )
    for _row in _conn.execute("SELECT user_id, subject FROM plan_subject").fetchall():
        _recalc_subject_progress(_conn, _row[0], _row[1])
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_study_plan_user ON study_plan(user_id, active, id)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_checkin (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            plan_id INTEGER DEFAULT 0,      -- 关联 study_plan.id（可无计划打卡）
            checkin_date TEXT DEFAULT '',   -- 打卡日期 YYYY-MM-DD
            minutes INTEGER DEFAULT 0,      -- 今天学习总分钟数
            learned TEXT DEFAULT '',        -- 学了什么
            mastered TEXT DEFAULT '',       -- 掌握程度/卡在哪
            mood TEXT DEFAULT '',           -- 今天的状态
            created_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_study_checkin_user ON study_checkin(user_id, checkin_date)")
    # 考研目标画像（首次信息采集 skill）：最少采集 届次/院校/专业，考试时间由届次推导，科目联网搜。
    # 每个核心字段带状态（confirmed/pending/unset）；拒绝推荐标记置位后不再主动追问。
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kaoyan_profile (
            user_id TEXT PRIMARY KEY,
            cohort TEXT DEFAULT '',          -- 届次，如 "2027考研"
            exam_date TEXT DEFAULT '',        -- 初试日期 YYYY-MM-DD（由届次推导）
            school TEXT DEFAULT '',           -- 目标院校
            major TEXT DEFAULT '',            -- 目标专业
            degree_type TEXT DEFAULT '',      -- 学硕/专硕（可空）
            subjects TEXT DEFAULT '',         -- 考试科目（联网搜，可空）
            school_status TEXT DEFAULT 'unset',  -- confirmed / pending / unset
            major_status TEXT DEFAULT 'unset',
            reject_school_rec INTEGER DEFAULT 0, -- 用户拒绝帮选院校 → 1，不再主动追问
            reject_major_rec INTEGER DEFAULT 0,  -- 用户拒绝帮选专业 → 1
            source_note TEXT DEFAULT '',      -- 科目等信息来源备注（可溯源）
            created_at TEXT DEFAULT (datetime('now','localtime')),
            updated_at TEXT DEFAULT (datetime('now','localtime'))
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_session (
            id TEXT PRIMARY KEY,            -- chain uuid
            uid TEXT NOT NULL,
            character_id TEXT DEFAULT '',
            question_id TEXT DEFAULT '',
            layers INTEGER DEFAULT 0,       -- 总层数
            good_layers INTEGER DEFAULT 0,  -- 讲通层数
            wrong_layers TEXT DEFAULT '[]', -- JSON: [层下标]
            scores TEXT DEFAULT '[]',       -- JSON: [{layer, concept, logic, expression, total}]
            avg TEXT DEFAULT '{}',          -- JSON: {concept, logic, expression, total}
            steps TEXT DEFAULT '[]',        -- JSON: 回放用层快照
            passed INTEGER DEFAULT 0,
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_study_session_uid ON study_session(uid, created_at)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quiz_chains (
            id TEXT PRIMARY KEY,           -- chain uuid
            user_id TEXT NOT NULL,
            question_id TEXT NOT NULL,     -- 锚定的错题本题目 id
            steps TEXT DEFAULT '[]',       -- JSON: [{ask, expected, hint}]
            progress INTEGER DEFAULT 0,    -- 已通过的层数（=当前层 idx）
            streak INTEGER DEFAULT 0,      -- 当前层连续讲错次数
            layer_tries INTEGER DEFAULT 0, -- 当前层累计未过次数（wrong+partial 都计，2026-10-08 同层2次跳层用）
            wrong_steps TEXT DEFAULT '[]', -- 讲崩的层 idx JSON 数组
            status TEXT DEFAULT 'active',  -- active | done
            created_at INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_quiz_chains_user ON quiz_chains(user_id, status)")
    # ---------------- AI 教学老师（2026-10-09）：大纲 + 教学线 ----------------
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS teaching_syllabus (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            subject TEXT DEFAULT '',        -- 学科名（可来自「我的课程」或手输）
            course_id TEXT DEFAULT '',      -- 关联 user_courses 里的课程 id（可空）
            teacher_id TEXT DEFAULT '',     -- 'chenli' | 'shentong'
            title TEXT DEFAULT '',
            items TEXT DEFAULT '[]',        -- JSON: [{name, brief}]
            cursor INTEGER DEFAULT 0,       -- 讲到第几个知识点
            kp_done TEXT DEFAULT '[]',      -- JSON: [int] 已确认掌握（点过"会了"）的知识点索引
            level TEXT DEFAULT 'auto',      -- auto | basic | final | kaoyan
            status TEXT DEFAULT 'active',   -- active | done
            created_at INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_teach_syl_user ON teaching_syllabus(user_id, status)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS teaching_session (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            syllabus_id TEXT NOT NULL,
            teacher_id TEXT DEFAULT '',
            kp_index INTEGER DEFAULT 0,
            state TEXT DEFAULT 'lecture',   -- lecture | exam | graded | done
            kp_payload TEXT DEFAULT '{}',   -- JSON: {kp, example, exam} 三段（含参考答案）
            answer TEXT DEFAULT '',         -- 学生最后一次作答原文
            grade TEXT DEFAULT '{}',        -- JSON: 批改结果
            ask_log TEXT DEFAULT '[]',      -- JSON: 疑问插队记录
            turns INTEGER DEFAULT 0,
            minutes INTEGER DEFAULT 0,      -- 本讲耗时（进学习记录）
            created_at INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_teach_sess_user ON teaching_session(user_id, syllabus_id, updated_at)")
    # ---------------- 考研题库（2026-11-14）：科目目录 + 题目 + 练习记录 ----------------
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kaoyan_subject (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL UNIQUE,      -- 科目代码：101/201/408/199/396...
            name TEXT NOT NULL,             -- 科目名
            kind TEXT DEFAULT 'special',    -- public=公共课 | special=专业课统考
            direction TEXT DEFAULT '',      -- 报考方向分组：公共课/计算机类/经济类/...
            sort INTEGER DEFAULT 0,         -- 同组内展示排序
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kaoyan_question (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,          -- 科目代码（kaoyan_subject.code）
            chapter TEXT DEFAULT '',        -- 章节：数据结构/高等数学/马原...
            kp TEXT DEFAULT '',             -- 知识点标签
            qtype TEXT DEFAULT 'single',    -- single=单选 | multi=多选 | judge=判断 | short=简答
            difficulty INTEGER DEFAULT 3,   -- 1~5
            year TEXT DEFAULT '',           -- 真题年份（空 = 非真题）
            source TEXT DEFAULT '',         -- 来源标注：自编示例 / (2023·408真题) 等
            stem TEXT NOT NULL,             -- 题干
            options TEXT DEFAULT '[]',      -- JSON: [{key:'A', text:'...'}, ...]
            answer TEXT DEFAULT '',         -- 正确答案（single:'A'；multi:'ABD'；judge:'对'/'错'）
            explain TEXT DEFAULT '',        -- 解析
            created_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_kaoyan_q_subject ON kaoyan_question(subject, chapter)")
    _conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kaoyan_practice_record (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            question_id INTEGER NOT NULL,
            subject TEXT DEFAULT '',
            chosen TEXT DEFAULT '',
            correct INTEGER DEFAULT 0,
            answered_at INTEGER DEFAULT 0
        )
        """
    )
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_kaoyan_rec ON kaoyan_practice_record(user_id, subject, question_id)")
    # 产品 V2：考研题库种子已下线，不再灌入
    # 轻量列迁移：SQLite 的 ALTER TABLE ADD COLUMN 无 IF NOT EXISTS，先查 PRAGMA 再补
    _ensure_columns(_conn, "profiles", {
        "is_teacher": "INTEGER DEFAULT 0",
        "teacher_meta": "TEXT DEFAULT ''",
    })
    _ensure_columns(_conn, "groups", {
        "type": "TEXT DEFAULT 'study'",
        "meta": "TEXT DEFAULT ''",
    })
    _ensure_columns(_conn, "homework_submissions", {
        "images": "TEXT DEFAULT ''",   # 学生提交的多张答卷图（JSON 数组，<=9 张）
    })
    # p20 多会话：存量表补 session_id 列（幂等）——必须先补列再建 session 索引
    _ensure_columns(_conn, "companion_msgs", {"session_id": "TEXT DEFAULT ''"})
    # 今日计划：每条任务的累计专注分钟（2026-11-15 番茄钟按任务记账）
    _ensure_columns(_conn, "daily_task", {"minutes": "INTEGER DEFAULT 0"})
    # 今日计划：任务归属科目 + 预计分钟（2026-11-16 计划按学科落）
    _ensure_columns(_conn, "daily_task", {"subject": "TEXT DEFAULT ''",
                                          "est_minutes": "INTEGER DEFAULT 0"})
    _ensure_columns(_conn, "quiz_chains", {"session_id": "TEXT DEFAULT ''", "layer_tries": "INTEGER DEFAULT 0"})
    # 教学大纲：每章"已确认掌握"标记（2026-10-09 章节目录）
    _ensure_columns(_conn, "teaching_syllabus", {"kp_done": "TEXT DEFAULT '[]'"})
    # 章节两级化（2026-10-10）：chapters 章分组、version、archived（旧课作废重开）、unit_tests 章末试卷
    _ensure_columns(_conn, "teaching_syllabus", {
        "chapters": "TEXT DEFAULT '[]'",
        "version": "INTEGER DEFAULT 1",
        "archived": "INTEGER DEFAULT 0",
        "unit_tests": "TEXT DEFAULT '{}'",
    })
    # 观潮 P1（2026-11-15）故事真实性：结局锁/事实清单/原文摘录/平台标注 四列
    _ensure_columns(_conn, "story_memory", {
        "outcome": "TEXT DEFAULT ''",    # 结局（原文真实结局，讲述时不得改写）
        "facts": "TEXT DEFAULT ''",      # 事实清单（原文可验证的客观事实，| 分隔）
        "evidence": "TEXT DEFAULT ''",   # 原文摘录（逐字摘抄，供对照/校验）
        "platform": "TEXT DEFAULT ''",   # 来源平台（知乎/贴吧/微博…，由 URL 推导，不写死）
    })
    _ensure_columns(_conn, "kaoyan_profile", {
        "city": "TEXT DEFAULT ''",       # 目标院校所在城市（保存院校时联网搜）
        "province": "TEXT DEFAULT ''",   # 目标院校所在省份
    })
    # v1 旧课归档（用户拍板：作废重开；不物理删，反悔可手工翻回 archived=0）
    try:
        _conn.execute("UPDATE teaching_syllabus SET archived = 1 WHERE version < 2 AND archived = 0")
    except Exception:
        pass
    _merge_dup_syllabi(_conn)
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_comp_msgs_sess ON companion_msgs(session_id)")
    _migrate_companion_sessions(_conn)
    _backfill_story_post_meta(_conn)
    _conn.commit()
    return _conn


def norm_subject_key(s: str) -> str:
    """课程名归一化键：去空白与常见标点、转小写（同名课判重用）。"""
    import re as _re
    t = _re.sub(r"[\s，,。．\.、；;：:！!？?~～（）()\[\]【】]+", "", str(s or ""))
    return t.lower()


def _merge_dup_syllabi(conn) -> None:
    """存量同名课合并（2026-10-10 用户拍板）：同一用户内 version>=2 且未归档的课，
    按归一化课程名分组，保留「已确认节数最多」（平手取最近更新）的一门，其余连教学线一起删除。
    幂等——合并后无重复；启动时执行一次。"""
    try:
        rows = conn.execute(
            "SELECT id, user_id, subject, status, kp_done, updated_at FROM teaching_syllabus"
            " WHERE version >= 2 AND archived = 0").fetchall()
        groups = {}
        for r in rows:
            key = (r["user_id"], norm_subject_key(r["subject"] or r["title"]))
            if not key[1]:
                continue                       # 无名的课不参与合并
            groups.setdefault(key, []).append(r)
        for (uid, _k), lst in groups.items():
            if len(lst) <= 1:
                continue
            def _rank(r):
                try:
                    done = len(json.loads(r["kp_done"] or "[]"))
                except Exception:
                    done = 0
                return (done, int(r["updated_at"] or 0), 0 if r["status"] == "active" else 1)
            keep = max(lst, key=_rank)
            for r in lst:
                if r["id"] == keep["id"]:
                    continue
                conn.execute("DELETE FROM teaching_session WHERE user_id = ? AND syllabus_id = ?",
                             (uid, r["id"]))
                conn.execute("DELETE FROM teaching_syllabus WHERE id = ? AND user_id = ?",
                             (r["id"], uid))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass


def _migrate_companion_sessions(conn) -> None:
    """p20 存量迁移：把每个 (user, character) 的无会话消息归成一条「以前的聊天」记录。
    幂等——只处理 session_id='' 的孤儿消息；旧 active 链无归属（quiz_chains 原本不分角色），
    保持 session_id=''，对按会话过滤的续教查找不可见，即视为自动作废。"""
    try:
        rows = conn.execute(
            "SELECT user_id, character_id, MIN(created_at) AS t0, COUNT(*) AS n"
            " FROM companion_msgs WHERE session_id = '' GROUP BY user_id, character_id"
        ).fetchall()
        for r in rows:
            sid = uuid.uuid4().hex[:16]
            conn.execute(
                "INSERT INTO companion_sessions (id, user_id, character_id, title, msg_count, created_at, updated_at)"
                " VALUES (?, ?, ?, '以前的聊天', ?, ?, ?)",
                (sid, r["user_id"], r["character_id"], int(r["n"] or 0), int(r["t0"] or 0), int(time.time() * 1000)),
            )
            conn.execute(
                "UPDATE companion_msgs SET session_id = ?"
                " WHERE user_id = ? AND character_id = ? AND session_id = ''",
                (sid, r["user_id"], r["character_id"]),
            )
    except Exception:
        # 迁移失败不阻塞启动（表结构已就绪，最多老消息暂不可见）
        pass


def _ensure_columns(conn, table: str, columns: dict) -> None:
    """给已有表补缺失列（新版本字段）；table 名来自代码内常量，无注入面。"""
    existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for col, decl in columns.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def _backfill_story_post_meta(conn) -> None:
    """旧帖补齐来源/正文类型/字数；只填空值，不覆盖已有判断。"""
    try:
        rows = conn.execute(
            "SELECT id, source_url, content, source_kind, content_kind, word_count"
            " FROM story_posts"
        ).fetchall()
    except Exception:
        return
    for r in rows:
        url = str(r["source_url"] or "").strip()
        body = str(r["content"] or "").strip()
        if "zhuanlan.zhihu.com/p/" in url:
            kind = "zhuanlan"
        elif "/answer/" in url:
            kind = "answer"
        elif "zhihu.com/question/" in url:
            kind = "question"
        else:
            kind = ""
        n = len(body)
        ckind = "full" if n >= 800 else ("summary" if n else "")
        new_kind = str(r["source_kind"] or "") or kind
        new_ckind = str(r["content_kind"] or "") or ckind
        if new_ckind == "summary" and n >= 800:
            new_ckind = "full"
        new_n = int(r["word_count"] or 0) or n
        if new_kind == (r["source_kind"] or "") and new_ckind == (r["content_kind"] or "") \
                and new_n == int(r["word_count"] or 0):
            continue
        conn.execute(
            "UPDATE story_posts SET source_kind=?, content_kind=?, word_count=?"
            " WHERE id=?",
            (new_kind, new_ckind, new_n, int(r["id"])))
def _conn_checked():
    if _conn is None:
        init_db()
    return _conn


# ---------------------------------------------------------------- profiles

def find_profile_by_nickname(nickname: str) -> dict | None:
    with _lock:
        row = _conn_checked().execute(
            "SELECT * FROM profiles WHERE nickname = ?", (nickname,)
        ).fetchone()
    return dict(row) if row else None


def find_profile_by_client(client_id: str) -> dict | None:
    if not client_id:
        return None
    with _lock:
        row = _conn_checked().execute(
            "SELECT * FROM profiles WHERE client_id = ?", (client_id,)
        ).fetchone()
    return dict(row) if row else None


def create_profile(nickname: str, password_hash: str, salt: str, auth_nonce: str,
                   recovery_hash: str | None, client_id: str) -> dict:
    now = int(__import__("time").time() * 1000)
    with _lock:
        cur = _conn_checked().execute(
            """
            INSERT INTO profiles
                (nickname, password_hash, salt, auth_nonce, recovery_hash, client_id, registered_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (nickname, password_hash, salt, auth_nonce, recovery_hash, client_id, now, now),
        )
        _conn_checked().commit()
        return find_profile_by_nickname(nickname)


def update_profile_password(nickname: str, password_hash: str, salt: str, auth_nonce: str) -> dict:
    with _lock:
        _conn_checked().execute(
            "UPDATE profiles SET password_hash = ?, salt = ?, auth_nonce = ? WHERE nickname = ?",
            (password_hash, salt, auth_nonce, nickname),
        )
        _conn_checked().commit()
        return find_profile_by_nickname(nickname)


def find_profile_by_zhihu(hash_id: str) -> dict | None:
    """按知乎 hash_id（存于 client_id='zhihu:<hash_id>'）定位已绑定的本地账号。"""
    if not hash_id:
        return None
    return find_profile_by_client("zhihu:" + str(hash_id))


def upsert_zhihu_profile(hash_id: str, fullname: str) -> dict:
    """知乎 OAuth 登录：按 hash_id 绑定/复用一个本地 profile，供所有现有接口零改动复用。

    - 已绑定：直接返回（昵称保持首次创建值，避免用户改名导致数据迁移）。
    - 未绑定：以知乎昵称建号；昵称冲突时追加 hash_id 短后缀保证唯一。
    - password_hash 置为 OAuth 专用标记（非 pbkdf2 哈希），使其无法用密码登录通道登入。
    """
    import auth as _auth
    existing = find_profile_by_zhihu(hash_id)
    if existing:
        return existing
    base = (fullname or "知乎用户").strip()[:18] or "知乎用户"
    nickname = base
    if find_profile_by_nickname(nickname):
        nickname = (base[:12] + "_" + str(hash_id)[-6:])[:20]
        while find_profile_by_nickname(nickname):
            nickname = (base[:8] + "_" + __import__("secrets").token_hex(3))[:20]
    salt = _auth.gen_salt()
    auth_nonce = __import__("secrets").token_hex(16)
    # OAuth 账户专用密码哈希标记：不可用于密码登录（verify_password 永不匹配）
    oauth_marker = "oauth-zhihu:" + __import__("secrets").token_hex(16)
    return create_profile(nickname, oauth_marker, salt, auth_nonce, None, "zhihu:" + str(hash_id))


# ---------------------------------------------------------------- errorbook

# ---------------------------------------------------------------- user_stats（打卡/成就）

# ---------------------------------------------------------------- user_profile（个人资料）与账号级操作

def save_profile_data(user_id: str, data: dict) -> None:
    """覆盖式保存个人资料（头像/签名/学校/年级/偏好等，整体一个 JSON）。"""
    now = int(__import__("time").time() * 1000)
    with _lock:
        _conn_checked().execute(
            "INSERT OR REPLACE INTO user_profile (user_id, data, updated_at) VALUES (?, ?, ?)",
            (user_id, json.dumps(data or {}, ensure_ascii=False), now),
        )
        _conn_checked().commit()


def load_profile_data(user_id: str) -> dict:
    with _lock:
        row = _conn_checked().execute(
            "SELECT data FROM user_profile WHERE user_id = ?", (user_id,)
        ).fetchone()
    if not row:
        return {}
    try:
        data = json.loads(row["data"])
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# 所有以「昵称」作为 user_id 的表。
# 改昵称迁移与注销清理都必须覆盖这里的每一张 —— 曾经因为硬编码三张表，
# 导致批次1 新增的 user_courses / user_sessions 改昵称后变成孤儿数据（线上实测抓到）。
USER_SCOPED_TABLES = (
    "errorbook",
    "errorbook_deleted",
    "user_stats",
    "user_profile",
    "user_courses",
    "user_sessions",
    "user_exams",
    "user_kp_state",
    "companion_msgs",
    "companion_pref",
    "companion_sessions",
    "companion_intimacy",
    "companion_profile",
    "cocoon_profile",
    "cocoon_explore_runs",
    "cocoon_explore_feedback",
    "onboarding_profile",
    "quiz_chains",
    "teaching_syllabus",
    "teaching_session",
    "class_test_attempts",
)

# 社区中「以昵称作为 user_id 列、改名要迁移、注销要删除」的表（关系与私密消息）。
# 论坛帖子/评论是公开内容，注销时「匿名化保留」而非删除，故不在此列。
COMMUNITY_USER_TABLES = (
    "group_members",
    "group_messages",
    "forum_likes",
    "homework_submissions",
)


def rename_user(old: str, new: str) -> None:
    """改昵称 = 改登录名：把 USER_SCOPED_TABLES 里所有表的 user_id 一起迁移。"""
    with _lock:
        conn = _conn_checked()
        conn.execute("UPDATE profiles SET nickname = ? WHERE nickname = ?", (new, old))
        for table in USER_SCOPED_TABLES + COMMUNITY_USER_TABLES + ("forum_posts", "forum_comments"):
            conn.execute(f"UPDATE {table} SET user_id = ? WHERE user_id = ?", (new, old))
        # 小组 owner 单独一列；班级作业的 created_by 同理
        conn.execute("UPDATE groups SET owner_id = ? WHERE owner_id = ?", (new, old))
        conn.execute("UPDATE homework SET created_by = ? WHERE created_by = ?", (new, old))
        conn.execute("UPDATE class_notes SET created_by = ? WHERE created_by = ?", (new, old))
        conn.execute("UPDATE class_tests SET created_by = ? WHERE created_by = ?", (new, old))
        conn.execute("UPDATE study_session SET uid = ? WHERE uid = ?", (new, old))
        conn.execute("UPDATE feedback SET user_id = ? WHERE user_id = ?", (new, old))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='custom_companion'").fetchone():
            conn.execute('UPDATE custom_companion SET user_id=? WHERE user_id=?', (new, old))
        conn.commit()


def delete_user(user_id: str) -> None:
    """注销账号：清空该账号在云端的一切数据（同样必须覆盖 USER_SCOPED_TABLES）。"""
    with _lock:
        conn = _conn_checked()
        conn.execute("DELETE FROM profiles WHERE nickname = ?", (user_id,))
        for table in USER_SCOPED_TABLES + COMMUNITY_USER_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        # 论坛帖子/评论是公开内容：匿名化保留（作者显示「已注销」），不删别人的评论线程
        conn.execute("UPDATE forum_posts SET user_id = '' WHERE user_id = ?", (user_id,))
        conn.execute("UPDATE forum_comments SET user_id = '' WHERE user_id = ?", (user_id,))
        conn.execute("UPDATE feedback SET user_id = '' WHERE user_id = ?", (user_id,))
        conn.execute('DELETE FROM study_session WHERE uid=?', (user_id,))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='custom_companion'").fetchone():
            conn.execute('DELETE FROM custom_companion WHERE user_id=?', (user_id,))
        # 解散自己拥有的小组/班级（连带组消息、成员、作业、提交、报告）
        owned = conn.execute("SELECT id FROM groups WHERE owner_id = ?", (user_id,)).fetchall()
        for g in owned:
            gid = g["id"]
            conn.execute("DELETE FROM group_messages WHERE group_id = ?", (gid,))
            conn.execute("DELETE FROM group_members WHERE group_id = ?", (gid,))
            conn.execute(
                "DELETE FROM homework_submissions WHERE class_id = ?", (gid,)
            )
            hw = conn.execute("SELECT id FROM homework WHERE class_id = ?", (gid,)).fetchall()
            for h in hw:
                conn.execute("DELETE FROM homework_report WHERE homework_id = ?", (h["id"],))
                conn.execute("DELETE FROM homework_images WHERE homework_id = ?", (h["id"],))
            conn.execute("DELETE FROM homework WHERE class_id = ?", (gid,))
            conn.execute("DELETE FROM note_images WHERE note_id IN (SELECT id FROM class_notes WHERE class_id = ?)", (gid,))
            conn.execute("DELETE FROM class_notes WHERE class_id = ?", (gid,))
            conn.execute("DELETE FROM class_test_attempts WHERE class_id = ?", (gid,))
            conn.execute("DELETE FROM class_tests WHERE class_id = ?", (gid,))
            conn.execute("DELETE FROM groups WHERE id = ?", (gid,))
        conn.commit()


def save_feedback(user_id: str, content: str, contact: str = "", version: str = "") -> None:
    now = int(__import__("time").time() * 1000)
    with _lock:
        _conn_checked().execute(
            "INSERT INTO feedback (user_id, content, contact, version, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id or "", content[:4000], (contact or "")[:200], (version or "")[:40], now),
        )
        _conn_checked().commit()


def update_recovery_hash(user_id: str, recovery_hash: str) -> None:
    with _lock:
        _conn_checked().execute(
            "UPDATE profiles SET recovery_hash = ? WHERE nickname = ?", (recovery_hash, user_id)
        )
        _conn_checked().commit()


# ---------------------------------------------------------------- question_bank（题库）

_LEADING_NO_RE = re.compile(r"^\s*(?:[（(]\s*[0-9]{1,2}\s*[)）]|[0-9]{1,2}\s*[.．][ \t]+|[0-9]{1,2}\s*、)\s*")


# ---------------------------------------------------------------- user_kp_state（精准出题画像状态）

# ---------------------------------------------------------------- 课程 / 学习记录（批次1）

MAX_SESSIONS = 300          # 与前端上限一致
MAX_COURSES = 60            # 防止异常大 payload
MAX_PAPERS = 60             # 模拟试卷保留上限（含作答与成绩）
MAX_BLOB_CHARS = 400_000    # 单个 blob 字符上限（约 400KB），超出视为异常直接拒绝


# ---------------------------------------------------------------- 变式题缓存（批次2）

# ---------------------------------------------------------------- 学情分析缓存（批次4）

ANALYSIS_TTL_MS = 24 * 3600 * 1000     # 24 小时内直接复用，避免重复计费


# ---------------------------------------------------------------- 社区：学习小组

def _now() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------- 班级模块

MAX_HOMEWORK_CONTENT = 8000
MAX_SUBMISSION_IMAGE = 700_000  # base64 字符上限（压缩后 jpeg 约 500KB 实际字节）


MAX_HOMEWORK_IMAGES = 9
MAX_HOMEWORK_IMAGE_CHARS = 450_000    # 单张压缩后 base64 上限（约 450KB）


# ---------------- 班级笔记 / 知识点（老师发布，学生可保存到错题学习） ----------------

# ---------------- 班级测试（选择 + 填空，限时，排名） ----------------

# ---------------------------------------------------------------- 社区：论坛

MAX_POST_CHARS = 20000


# ---------------------------------------------------------------- 伴学角色（聊天历史 + 偏好）

MAX_SESSION_MSGS = 300        # 每条会话的消息保留上限（p20：从每角色 500 改为每会话 300）
MAX_COMPANION_MSGS = 1500     # 每用户单角色全部会话合计保留上限，防无限膨胀
MAX_COMPANION_SESSIONS = 30   # 每用户单角色的会话条数上限，超出自动清最旧
MEMORY_MAX_CHARS = 400        # 长期印象滚动上限（追加新印象后裁剪）


def _touch_session(conn, session_id: str) -> None:
    """消息增删后同步会话冗余字段（msg_count + updated_at）。session_id 为空/不存在时静默。"""
    if not session_id:
        return
    try:
        cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM companion_msgs WHERE session_id = ?", (session_id,)
        ).fetchone()["c"]
        conn.execute(
            "UPDATE companion_sessions SET msg_count = ?, updated_at = ? WHERE id = ?",
            (int(cnt), int(time.time() * 1000), session_id),
        )
    except Exception:
        pass


def add_companion_msg(user_id: str, character_id: str, role: str,
                      kind: str, content: str, meta: dict | None = None,
                      session_id: str = "") -> int:
    now = _now()
    with _lock:
        conn = _conn_checked()
        cur = conn.execute(
            "INSERT INTO companion_msgs (user_id, character_id, role, kind, content, meta, session_id, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, character_id, role, kind, content[:4000],
             json.dumps(meta or {}, ensure_ascii=False), str(session_id or ""), now),
        )
        # 只留最近 MAX_SESSION_MSGS 条（按会话）+ 全角色合计 MAX_COMPANION_MSGS 条（防膨胀）
        conn.execute(
            """
            DELETE FROM companion_msgs WHERE user_id = ? AND character_id = ? AND session_id = ? AND id NOT IN (
                SELECT id FROM companion_msgs WHERE user_id = ? AND character_id = ? AND session_id = ?
                ORDER BY created_at DESC, id DESC LIMIT ?
            )
            """,
            (user_id, character_id, session_id, user_id, character_id, session_id, MAX_SESSION_MSGS),
        )
        conn.execute(
            """
            DELETE FROM companion_msgs WHERE user_id = ? AND character_id = ? AND id NOT IN (
                SELECT id FROM companion_msgs WHERE user_id = ? AND character_id = ?
                ORDER BY created_at DESC, id DESC LIMIT ?
            )
            """,
            (user_id, character_id, user_id, character_id, MAX_COMPANION_MSGS),
        )
        _touch_session(conn, session_id)
        conn.commit()
        return cur.lastrowid


def list_companion_msgs(user_id: str, character_id: str, limit: int = 200,
                        session_id: str = "", newest_first: bool = False) -> list:
    """某用户某角色的聊天历史（默认时间正序）；session_id 非空则只取该条会话。"""
    sql = ("SELECT id, role, kind, content, meta, created_at FROM companion_msgs"
           " WHERE user_id = ? AND character_id = ?")
    args: list = [user_id, character_id]
    if session_id:
        sql += " AND session_id = ?"
        args.append(session_id)
    if newest_first:
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
    else:
        sql += " ORDER BY created_at ASC, id ASC LIMIT ?"
    args.append(max(1, min(limit, 500)))
    with _lock:
        rows = _conn_checked().execute(sql, args).fetchall()
    out = []
    for r in rows:
        try:
            meta = json.loads(r["meta"] or "{}")
        except Exception:
            meta = {}
        out.append({
            "id": r["id"], "role": r["role"], "kind": r["kind"],
            "content": r["content"], "meta": meta, "created_at": r["created_at"],
        })
    return out


def _search_snippet(text: str, query: str, radius: int = 46) -> str:
    """截取关键词附近的一段，前端只负责高亮，不再二次拼内容。"""
    text = str(text or "")
    q = str(query or "")
    if not q:
        return text[:radius * 2]
    pos = text.lower().find(q.lower())
    if pos < 0:
        return text[:radius * 2]
    start = max(0, pos - radius)
    end = min(len(text), pos + len(q) + radius)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def search_companion_msgs(user_id: str, character_id: str, query: str,
                          session_id: str = "", limit: int = 30, offset: int = 0) -> dict:
    """按关键词搜当前用户、当前角色的文本聊天记录（跨会话可选）。

    SQLite LIKE 对中文是子串匹配；这里把 %/_ 转义为字面量，避免用户输入
    被当成通配符。消息量有硬上限（单会话 300 / 单角色 1500），先用 LIKE，
    等规模真正变大再换 FTS5。
    """
    q = str(query or "").strip()[:64]
    if not q:
        return {"total": 0, "items": []}
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = "%" + escaped + "%"
    base = (" FROM companion_msgs m LEFT JOIN companion_sessions s ON s.id = m.session_id"
            " WHERE m.user_id = ? AND m.character_id = ? AND m.kind = 'chat'"
            " AND (lower(m.content) LIKE lower(?) ESCAPE '\\'"
            " OR lower(m.meta) LIKE lower(?) ESCAPE '\\')")
    args: list = [user_id, character_id, pattern, pattern]
    if session_id:
        base += " AND m.session_id = ?"
        args.append(session_id)
    with _lock:
        conn = _conn_checked()
        total = conn.execute("SELECT COUNT(*) AS c" + base, args).fetchone()["c"]
        rows = conn.execute(
            "SELECT m.id, m.session_id, m.role, m.content, m.meta, m.created_at,"
            " s.title AS session_title" + base +
            " ORDER BY m.created_at DESC, m.id DESC LIMIT ? OFFSET ?",
            args + [max(1, min(limit, 50)), max(0, int(offset))],
        ).fetchall()
    items = []
    for r in rows:
        text = str(r["content"] or "")
        if q.lower() not in text.lower():
            try:
                meta = json.loads(r["meta"] or "{}")
            except Exception:
                meta = {}
            cards = meta.get("cards") if isinstance(meta, dict) else None
            if isinstance(cards, list):
                for c in cards:
                    if isinstance(c, dict) and c.get("type") == "question" and c.get("question"):
                        text = str(c.get("question"))
                        break
        items.append({
            "message_id": r["id"],
            "session_id": r["session_id"] or "",
            "session_title": r["session_title"] or "",
            "role": r["role"],
            "snippet": _search_snippet(text, q),
            "created_at": r["created_at"] or 0,
        })
    return {"total": int(total or 0), "items": items}


def delete_companion_msgs(user_id: str, character_id: str, session_id: str,
                          ids: list[int]) -> int:
    """删除某会话内指定的文本消息，返回实际删除条数。"""
    if not session_id:
        return 0
    clean = []
    for x in ids or []:
        try:
            n = int(x)
        except Exception:
            continue
        if n > 0:
            clean.append(n)
    clean = clean[:50]
    if not clean:
        return 0
    with _lock:
        conn = _conn_checked()
        placeholders = ",".join("?" for _ in clean)
        rows = conn.execute(
            "SELECT id FROM companion_msgs WHERE user_id = ? AND character_id = ?"
            " AND session_id = ? AND kind = 'chat' AND id IN (" + placeholders + ")",
            [user_id, character_id, session_id] + clean,
        ).fetchall()
        found = [int(r["id"]) for r in rows]
        if not found:
            return 0
        conn.execute(
            "DELETE FROM companion_msgs WHERE user_id = ? AND character_id = ?"
            " AND session_id = ? AND kind = 'chat' AND id IN (" + ",".join("?" for _ in found) + ")",
            [user_id, character_id, session_id] + found,
        )
        _touch_session(conn, session_id)
        conn.commit()
    return len(found)


def companion_context(user_id: str, character_id: str, limit: int = 12,
                      session_id: str = "") -> list:
    """给模型当上下文的最近若干条（时间正序），只取 chat/quiz 文本。
    p20：session_id 非空 = 记忆隔离（只带本会话），为空则兼容旧调用（全角色流水）。"""
    sql = "SELECT role, content, meta FROM companion_msgs WHERE user_id = ? AND character_id = ?"
    args: list = [user_id, character_id]
    if session_id:
        sql += " AND session_id = ?"
        args.append(session_id)
    sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
    args.append(max(1, min(limit, 24)))
    with _lock:
        rows = _conn_checked().execute(sql, args).fetchall()
    out = []
    for r in reversed(rows):
        content = str(r["content"] or "")
        try:
            meta = json.loads(r["meta"] or "{}")
        except Exception:
            meta = {}
        cards = meta.get("cards") if isinstance(meta, dict) else None
        if isinstance(cards, list):
            qs = [str(c.get("question") or "").strip() for c in cards
                  if isinstance(c, dict) and c.get("type") == "question" and c.get("question")]
            if qs:
                content += ("\n（上下文备注：本消息附有题目卡，题干：" + "；".join(q[:300] for q in qs[:3])
                            + "。仅用于理解，不要在回复里复述题干或伪造题目卡。）")
        qc = meta.get("quote_card") if isinstance(meta, dict) else None
        if isinstance(qc, dict) and qc.get("question"):
            content += ("\n（上下文备注：本消息引用了题目卡，题干："
                        + str(qc.get("question"))[:300] + "。仅用于理解，不要复述。）")
        out.append({"role": r["role"], "content": content})
    return out


# ---------------- p20 多会话聊天记录 CRUD ----------------

def create_companion_session(user_id: str, character_id: str, title: str = "") -> dict:
    """开一条新会话；每角色超过 MAX_COMPANION_SESSIONS 条时自动清最旧
    （连同其消息一并删除、进行中的链作废为 done）。返回新会话快照。"""
    now = int(time.time() * 1000)
    sid = uuid.uuid4().hex[:16]
    with _lock:
        conn = _conn_checked()
        rows = conn.execute(
            "SELECT id FROM companion_sessions WHERE user_id = ? AND character_id = ?"
            " ORDER BY updated_at ASC, created_at ASC",
            (user_id, character_id),
        ).fetchall()
        overflow = len(rows) - (MAX_COMPANION_SESSIONS - 1)
        for r in rows[:max(0, overflow)]:
            old = r["id"]
            conn.execute("DELETE FROM companion_msgs WHERE session_id = ? AND user_id = ?", (old, user_id))
            conn.execute(
                "UPDATE quiz_chains SET status = 'done' WHERE user_id = ? AND session_id = ? AND status = 'active'",
                (user_id, old),
            )
            conn.execute("DELETE FROM companion_sessions WHERE id = ?", (old,))
        conn.execute(
            "INSERT INTO companion_sessions (id, user_id, character_id, title, msg_count, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 0, ?, ?)",
            (sid, user_id, character_id, (title or "").strip()[:18], now, now),
        )
        conn.commit()
    return {"id": sid, "title": (title or "").strip()[:18], "msg_count": 0,
            "created_at": now, "updated_at": now, "last": "", "has_chain": False}


def list_companion_sessions(user_id: str, character_id: str, limit: int = 30) -> list:
    """会话列表（按最近活跃倒序）：标题 / 计数 / 最后一句预览 / 是否有进行中的链。"""
    with _lock:
        rows = _conn_checked().execute(
            "SELECT id, title, msg_count, created_at, updated_at FROM companion_sessions"
            " WHERE user_id = ? AND character_id = ?"
            " ORDER BY updated_at DESC, created_at DESC LIMIT ?",
            (user_id, character_id, max(1, min(limit, MAX_COMPANION_SESSIONS))),
        ).fetchall()
        chain_sids = {r["session_id"] for r in _conn_checked().execute(
            "SELECT session_id FROM quiz_chains WHERE user_id = ? AND status = 'active' AND session_id != ''",
            (user_id,),
        ).fetchall()}
        out = []
        for r in rows:
            last_row = _conn_checked().execute(
                "SELECT content FROM companion_msgs WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                (r["id"],),
            ).fetchone()
            out.append({
                "id": r["id"], "title": r["title"] or "", "msg_count": int(r["msg_count"] or 0),
                "created_at": int(r["created_at"] or 0), "updated_at": int(r["updated_at"] or 0),
                "last": (last_row["content"] if last_row else "") or "",
                "has_chain": r["id"] in chain_sids,
            })
    return out


def list_thought_records(user_id: str, character_id: str, limit: int = 60) -> list:
    """思考档案缓存：按最近更新倒序。只读，不在这里跑模型。"""
    with _lock:
        rows = _conn_checked().execute(
            "SELECT * FROM thought_records WHERE user_id = ? AND character_id = ?"
            " ORDER BY updated_at DESC LIMIT ?",
            (user_id, character_id, max(1, min(limit, 100))),
        ).fetchall()
    return [{
        "session_id": r["session_id"], "topic_key": r["topic_key"] or "",
        "title": r["title"] or "", "question": r["question"] or "",
        "source_title": r["source_title"] or "", "source_label": r["source_label"] or "",
        "turn_count": int(r["turn_count"] or 0), "material_count": int(r["material_count"] or 0),
        "msg_count": int(r["msg_count"] or 0), "confidence": float(r["confidence"] or 0),
        "created_at": int(r["created_at"] or 0), "updated_at": int(r["updated_at"] or 0),
    } for r in rows]


def get_thought_record(user_id: str, character_id: str, session_id: str) -> dict | None:
    with _lock:
        r = _conn_checked().execute(
            "SELECT * FROM thought_records WHERE user_id = ? AND character_id = ? AND session_id = ?",
            (user_id, character_id, session_id),
        ).fetchone()
    if not r:
        return None
    return {
        "session_id": r["session_id"], "topic_key": r["topic_key"] or "",
        "title": r["title"] or "", "question": r["question"] or "",
        "source_title": r["source_title"] or "", "source_label": r["source_label"] or "",
        "turn_count": int(r["turn_count"] or 0), "material_count": int(r["material_count"] or 0),
        "msg_count": int(r["msg_count"] or 0), "confidence": float(r["confidence"] or 0),
        "created_at": int(r["created_at"] or 0), "updated_at": int(r["updated_at"] or 0),
    }


def save_thought_record(user_id: str, character_id: str, session_id: str, *,
                        topic_key: str, title: str, question: str,
                        source_title: str = "", source_label: str = "",
                        turn_count: int = 0, material_count: int = 0,
                        msg_count: int = 0, confidence: float = 0.0) -> None:
    """写入/更新一场会话的议题条目；同会话只保留一条。"""
    now = _now()
    with _lock:
        conn = _conn_checked()
        old = conn.execute(
            "SELECT created_at FROM thought_records WHERE user_id = ? AND character_id = ? AND session_id = ?",
            (user_id, character_id, session_id),
        ).fetchone()
        created = int(old["created_at"] or 0) if old else now
        conn.execute(
            "INSERT INTO thought_records (user_id, character_id, session_id, topic_key, title, question,"
            " source_title, source_label, turn_count, material_count, msg_count, confidence, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(user_id, character_id, session_id) DO UPDATE SET"
            " topic_key = excluded.topic_key, title = excluded.title, question = excluded.question,"
            " source_title = excluded.source_title, source_label = excluded.source_label,"
            " turn_count = excluded.turn_count, material_count = excluded.material_count,"
            " msg_count = excluded.msg_count, confidence = excluded.confidence, updated_at = excluded.updated_at",
            (user_id, character_id, session_id, (topic_key or "")[:12], (title or "")[:12],
             (question or "")[:60], (source_title or "")[:40], (source_label or "")[:8],
             max(0, int(turn_count)), max(0, int(material_count)), max(0, int(msg_count)),
             float(confidence or 0), created, now),
        )
        conn.commit()


def delete_thought_record(user_id: str, session_id: str) -> None:
    with _lock:
        conn = _conn_checked()
        conn.execute("DELETE FROM thought_records WHERE user_id = ? AND session_id = ?", (user_id, session_id))
        conn.commit()


def companion_stats(user_id: str, character_id: str) -> dict:
    """与某位伙伴的累计数据（2026-10-11，供伴学成就使用）：只读统计，不写库。
    返回：msgs 累计对话句数 / sessions 会话数 / first_at 第一次聊 / last_at 最近一次 /
          deeds 一起过过的题（讲题链）/ deeds_done 其中讲完的 / partners 聊过的伙伴数。
    """
    with _lock:
        conn = _conn_checked()
        row = conn.execute(
            "SELECT COUNT(*) AS sessions, COALESCE(SUM(msg_count), 0) AS msgs,"
            " COALESCE(MIN(created_at), 0) AS first_at, COALESCE(MAX(updated_at), 0) AS last_at"
            " FROM companion_sessions WHERE user_id = ? AND character_id = ?",
            (user_id, character_id),
        ).fetchone()
        deeds = 0
        deeds_done = 0
        try:
            d1 = conn.execute(
                "SELECT COUNT(*) AS n FROM quiz_chains c JOIN companion_sessions s ON s.id = c.session_id"
                " WHERE c.user_id = ? AND s.character_id = ?", (user_id, character_id)).fetchone()
            deeds = int(d1["n"] or 0) if d1 else 0
            d2 = conn.execute(
                "SELECT COUNT(*) AS n FROM quiz_chains c JOIN companion_sessions s ON s.id = c.session_id"
                " WHERE c.user_id = ? AND s.character_id = ? AND c.status = 'done'",
                (user_id, character_id)).fetchone()
            deeds_done = int(d2["n"] or 0) if d2 else 0
        except Exception:
            deeds = 0
            deeds_done = 0
        p = conn.execute(
            "SELECT COUNT(*) AS n FROM (SELECT character_id FROM companion_sessions"
            " WHERE user_id = ? GROUP BY character_id HAVING COALESCE(SUM(msg_count), 0) > 0)",
            (user_id,),
        ).fetchone()
    intim = get_intimacy(user_id, character_id)
    return {
        "msgs": int(row["msgs"] or 0) if row else 0,
        "sessions": int(row["sessions"] or 0) if row else 0,
        "first_at": int(row["first_at"] or 0) if row else 0,
        "last_at": int(row["last_at"] or 0) if row else 0,
        "deeds": deeds,
        "deeds_done": deeds_done,
        "partners": int(p["n"] or 0) if p else 0,
        "level": int(intim.get("level") or 1),
        "exp": int(intim.get("exp") or 0),
    }


def get_companion_session(user_id: str, session_id: str) -> dict | None:
    with _lock:
        row = _conn_checked().execute(
            "SELECT id, title, msg_count, created_at, updated_at FROM companion_sessions"
            " WHERE id = ? AND user_id = ?",
            (session_id, user_id),
        ).fetchone()
    if not row:
        return None
    return {"id": row["id"], "title": row["title"] or "", "msg_count": int(row["msg_count"] or 0),
            "created_at": int(row["created_at"] or 0), "updated_at": int(row["updated_at"] or 0)}


def rename_companion_session(user_id: str, session_id: str, title: str) -> bool:
    with _lock:
        conn = _conn_checked()
        cur = conn.execute(
            "UPDATE companion_sessions SET title = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            ((title or "").strip()[:18], _now(), session_id, user_id),
        )
        conn.commit()
    return cur.rowcount > 0


def delete_companion_session(user_id: str, session_id: str) -> int:
    """删除会话：消息一并删除、该会话进行中的链作废（done，不沉淀——调用方可先自行结算）。
    返回删除前该会话是否有进行中的链（供前端提示）。"""
    with _lock:
        conn = _conn_checked()
        chain = conn.execute(
            "SELECT id FROM quiz_chains WHERE user_id = ? AND session_id = ? AND status = 'active'",
            (user_id, session_id),
        ).fetchone()
        had_chain = 1 if chain else 0
        conn.execute("DELETE FROM companion_msgs WHERE session_id = ? AND user_id = ?", (session_id, user_id))
        conn.execute(
            "UPDATE quiz_chains SET status = 'done' WHERE user_id = ? AND session_id = ? AND status = 'active'",
            (user_id, session_id),
        )
        conn.execute("DELETE FROM companion_sessions WHERE id = ? AND user_id = ?", (session_id, user_id))
        conn.execute("DELETE FROM thought_records WHERE user_id = ? AND session_id = ?", (user_id, session_id))
        conn.commit()
    return had_chain


def auto_title_session(user_id: str, session_id: str, text: str) -> None:
    """会话还没有标题时，用第一条用户消息的前 18 字自动命名（已命名则不动）。"""
    t = (text or "").strip()[:18]
    if not t or not session_id:
        return
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE companion_sessions SET title = ? WHERE id = ? AND user_id = ? AND title = ''",
            (t, session_id, user_id),
        )
        conn.commit()


# ---------------- p20 长期印象（跨会话共享的轻量记忆，存 companion_pref.memory） ----------------

def get_companion_memory(user_id: str, character_id: str) -> str:
    with _lock:
        row = _conn_checked().execute(
            "SELECT memory FROM companion_pref WHERE user_id = ? AND character_id = ?",
            (user_id, character_id),
        ).fetchone()
    return (row["memory"] if row and row["memory"] else "") or ""


# ---------------- 观潮 P7 结构化用户画像（两层记忆的「层1 档案 + 层2 近况与疑虑」） ----------------

def get_companion_profile(user_id: str, character_id: str = "default") -> dict:
    """读结构化画像；没有就返回空骨架。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT profile_json, version FROM companion_profile WHERE user_id = ? AND character_id = ?",
            (user_id, character_id),
        ).fetchone()
    if row:
        try:
            p = json.loads(row["profile_json"] or "{}")
            if isinstance(p, dict):
                p.setdefault("version", int(row["version"] or 0))
                return p
        except Exception:
            pass
    return {"profile": {}, "recent": "", "concerns": [], "last_distill_at": 0, "version": 0}


def save_companion_profile(user_id: str, character_id: str, p: dict) -> int:
    """保存画像（version 自增）。返回新版本号。"""
    p = dict(p or {})
    with _lock:
        conn = _conn_checked()
        row = conn.execute(
            "SELECT version FROM companion_profile WHERE user_id = ? AND character_id = ?",
            (user_id, character_id),
        ).fetchone()
        ver = int(row["version"] or 0) + 1 if row else 1
        p["version"] = ver
        conn.execute(
            "INSERT OR REPLACE INTO companion_profile (user_id, character_id, profile_json, version, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, character_id,
             json.dumps(p, ensure_ascii=False), ver, _now()),
        )
        conn.commit()
    return ver


def get_cocoon_profile(user_id: str) -> dict:
    """读取信息茧房画像（派生数据，不含收藏原文）。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT data, updated_at FROM cocoon_profile WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if row:
        try:
            p = json.loads(row["data"] or "{}")
            if isinstance(p, dict):
                p.setdefault("updated_at", int(row["updated_at"] or 0))
                return p
        except Exception:
            pass
    return {}


def save_cocoon_profile(user_id: str, data: dict) -> None:
    """保存信息茧房画像；只保存派生结论，便于删除和重建。"""
    payload = dict(data or {})
    payload["updated_at"] = int(payload.get("updated_at") or _now())
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "INSERT OR REPLACE INTO cocoon_profile (user_id, data, updated_at) VALUES (?, ?, ?)",
            (user_id, json.dumps(payload, ensure_ascii=False), int(payload["updated_at"])),
        )
        conn.commit()


def delete_cocoon_profile(user_id: str) -> None:
    """清除信息茧房画像。"""
    with _lock:
        conn = _conn_checked()
        conn.execute("DELETE FROM cocoon_profile WHERE user_id = ?", (user_id,))
        conn.commit()


def cocoon_activity_fingerprint(user_id: str, character_id: str = "default") -> dict:
    """轻量实时活动指纹：判断用户是否有新对话、新辩论、新食谱或新视角探索。"""
    with _lock:
        conn = _conn_checked()
        msg_row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS max_id"
            " FROM companion_msgs WHERE user_id = ? AND character_id = ?",
            (user_id, character_id),
        ).fetchone()
        th_row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(MAX(updated_at), 0) AS max_ts"
            " FROM thought_records WHERE user_id = ? AND character_id = ?",
            (user_id, character_id),
        ).fetchone()
        ob_row = conn.execute(
            "SELECT COALESCE(updated_at, 0) AS ts FROM onboarding_profile WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        exp_row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(MAX(created_at), 0) AS max_ts"
            " FROM cocoon_explore_runs WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return {
        "msg_count": int((msg_row["n"] if msg_row else 0) or 0),
        "last_msg_id": int((msg_row["max_id"] if msg_row else 0) or 0),
        "thought_count": int((th_row["n"] if th_row else 0) or 0),
        "last_thought_ts": int((th_row["max_ts"] if th_row else 0) or 0),
        "onboarding_ts": int((ob_row["ts"] if ob_row else 0) or 0),
        "explore_runs": int((exp_row["n"] if exp_row else 0) or 0),
        "last_explore_ts": int((exp_row["max_ts"] if exp_row else 0) or 0),
    }


def cocoon_recent_messages(user_id: str, character_id: str = "default", limit: int = 60) -> list:
    """供五维画像实时计算使用的最近对话（保留 meta.cards 供来源多样性统计）。"""
    with _lock:
        rows = _conn_checked().execute(
            "SELECT role, content, meta, created_at FROM companion_msgs"
            " WHERE user_id = ? AND character_id = ?"
            " ORDER BY created_at DESC, id DESC LIMIT ?",
            (user_id, character_id, max(1, min(int(limit or 60), 80))),
        ).fetchall()
    out = []
    for r in reversed(rows):
        try:
            meta = json.loads(r["meta"] or "{}")
            if not isinstance(meta, dict):
                meta = {}
        except Exception:
            meta = {}
        out.append({
            "role": str(r["role"] or ""),
            "content": str(r["content"] or ""),
            "meta": meta,
            "created_at": int(r["created_at"] or 0),
        })
    return out


def get_onboarding_profile(user_id: str) -> dict:
    """读取首次进入时用户自述的信息食谱；没有就返回空。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT data, skipped, created_at, updated_at FROM onboarding_profile WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        return {}
    try:
        data = json.loads(row["data"] or "{}")
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data["skipped"] = bool(row["skipped"])
    data["created_at"] = int(row["created_at"] or 0)
    data["updated_at"] = int(row["updated_at"] or 0)
    return data


def save_onboarding_profile(user_id: str, data: dict, skipped: bool = False) -> dict:
    """保存 onboarding；skip 也落一条记录，避免每次进入都弹。"""
    now = int(__import__("time").time())
    payload = dict(data or {})
    payload["updated_at"] = now
    with _lock:
        conn = _conn_checked()
        row = conn.execute(
            "SELECT created_at FROM onboarding_profile WHERE user_id = ?", (user_id,)
        ).fetchone()
        created = int(row["created_at"] or now) if row else now
        conn.execute(
            "INSERT OR REPLACE INTO onboarding_profile (user_id, data, skipped, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, json.dumps(payload, ensure_ascii=False),
             1 if skipped else 0, created, now),
        )
        conn.commit()
    payload["skipped"] = bool(skipped)
    payload["created_at"] = created
    return payload


def save_cocoon_explore(user_id: str, run_id: str, gap: str, query_plan: dict,
                        cards: list, status: str, profile_updated_at: int) -> None:
    """保存一次“换一个视角”检索；只存计划、卡片和状态，不存帖子全文。"""
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "INSERT OR REPLACE INTO cocoon_explore_runs"
            " (run_id, user_id, gap, query_plan, cards, status, profile_updated_at, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id, user_id, gap or "",
                json.dumps(query_plan or {}, ensure_ascii=False),
                json.dumps(cards or [], ensure_ascii=False),
                status or "", int(profile_updated_at or 0), int(time.time()),
            ),
        )
        conn.commit()


def get_recent_cocoon_explore(user_id: str, gap: str, profile_updated_at: int,
                              since: int) -> dict:
    """取同一画像版本、同一缺口、时间窗口内的最近一次检索。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT run_id, user_id, gap, query_plan, cards, status,"
            " profile_updated_at, created_at FROM cocoon_explore_runs"
            " WHERE user_id = ? AND gap = ? AND profile_updated_at = ? AND created_at >= ?"
            " ORDER BY created_at DESC LIMIT 1",
            (user_id, gap or "", int(profile_updated_at or 0), int(since or 0)),
        ).fetchone()
    return _cocoon_explore_row(row)


def get_latest_cocoon_explore(user_id: str, gap: str, since: int) -> dict:
    """取同一缺口最近一次成功结果；不校验画像版本，搜索失败时做兜底。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT run_id, user_id, gap, query_plan, cards, status,"
            " profile_updated_at, created_at FROM cocoon_explore_runs"
            " WHERE user_id = ? AND gap = ? AND created_at >= ?"
            " ORDER BY created_at DESC LIMIT 1",
            (user_id, gap or "", int(since or 0)),
        ).fetchone()
    return _cocoon_explore_row(row)


def _cocoon_explore_row(row) -> dict:
    if not row:
        return {}
    try:
        cards = json.loads(row["cards"] or "[]")
        plan = json.loads(row["query_plan"] or "{}")
    except Exception:
        cards, plan = [], {}
    return {
        "run_id": row["run_id"], "gap": row["gap"],
        "query_plan": plan, "cards": cards if isinstance(cards, list) else [],
        "status": row["status"], "profile_updated_at": int(row["profile_updated_at"] or 0),
        "created_at": int(row["created_at"] or 0),
    }


def get_latest_cocoon_explore_at(user_id: str) -> int:
    """最近一次“换一个视角”的时间，用于最小触发间隔。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT MAX(created_at) AS t FROM cocoon_explore_runs WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    t = int((row["t"] if row else 0) or 0)
    # 兼容早期测试写入的毫秒时间戳；新数据统一用秒。
    return t // 1000 if t > 100000000000 else t


def count_cocoon_explore_since(user_id: str, since: int) -> int:
    """统计时间窗口内的检索次数，用于每日额度。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT COUNT(*) AS n FROM cocoon_explore_runs"
            " WHERE user_id = ? AND created_at >= ?",
            (user_id, int(since or 0)),
        ).fetchone()
    return int((row["n"] if row else 0) or 0)


def save_cocoon_explore_feedback(user_id: str, run_id: str, url: str, feedback: str) -> None:
    """记录“有启发 / 不同意 / 太远了”，用于下一轮调整视角距离。"""
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "INSERT INTO cocoon_explore_feedback"
            " (user_id, run_id, url, feedback, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, run_id or "", url or "", feedback or "", int(time.time())),
        )
        conn.commit()



def companion_msg_count_since(user_id: str, since_ms: int) -> int:
    """统计某时间点之后的聊天消息条数（画像自动提炼的触发计数用）。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT COUNT(*) AS c FROM companion_msgs WHERE user_id = ? AND created_at > ?",
            (user_id, int(since_ms or 0)),
        ).fetchone()
    return int(row["c"] if row else 0)


# ---------------------------------------------------------------- 观潮 P7：AI 模拟面试

def append_companion_memory(user_id: str, character_id: str, text: str) -> str:
    """追加一段印象并滚动裁剪到 MEMORY_MAX_CHARS（优先裁掉最旧的整行）。"""
    old = get_companion_memory(user_id, character_id)
    new = (old + "\n" + (text or "").strip()).strip()
    while len(new) > MEMORY_MAX_CHARS and "\n" in new:
        new = new[new.index("\n") + 1:]
    if len(new) > MEMORY_MAX_CHARS:
        new = new[-MEMORY_MAX_CHARS:]
    with _lock:
        conn = _conn_checked()
        row = conn.execute(
            "SELECT name, size_scale FROM companion_pref WHERE user_id = ? AND character_id = ?",
            (user_id, character_id),
        ).fetchone()
        conn.execute(
            "INSERT OR REPLACE INTO companion_pref (user_id, character_id, name, size_scale, memory, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, character_id,
             (row["name"] if row else "") or "", float(row["size_scale"]) if row and row["size_scale"] else 1.0,
             new, _now()),
        )
        conn.commit()
    return new


# ---------------- 观潮 P2 故事记忆库：检索 / 条目 / 原帖 ----------------

def story_post_by_url(url: str) -> dict | None:
    """观潮 P6：按 URL 查缓存的故事帖（联网搜到的故事去重缓存用）。"""
    u = (url or "").strip()
    if not u:
        return None
    with _lock:
        row = _conn_checked().execute(
            "SELECT * FROM story_posts WHERE source_url = ? LIMIT 1", (u,)
        ).fetchone()
    return dict(row) if row else None


def add_story_post(title: str, source_url: str, source_author: str, summary: str, content: str,
                   extra: "dict | None" = None) -> int:
    extra = extra or {}
    with _lock:
        conn = _conn_checked()
        cur = conn.execute(
            "INSERT INTO story_posts (title, source_url, source_author, summary, content,"
            " author_avatar, vote_count, comment_count, comments, tags,"
            " source_kind, content_kind, word_count, quality_score,"
            " domain, subdomain, published_at, batch, analysis)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (title, source_url, source_author, summary, content,
             str(extra.get("author_avatar") or "")[:300],
             int(extra.get("vote_count") or 0),
             int(extra.get("comment_count") or 0),
             json.dumps(extra.get("comments") or [], ensure_ascii=False)[:6000],
             str(extra.get("tags") or "")[:120],
             str(extra.get("source_kind") or "")[:20],
             str(extra.get("content_kind") or "")[:20],
             int(extra.get("word_count") or len(str(content or ""))),
             float(extra.get("quality_score") or 0),
             str(extra.get("domain") or "")[:40],
             str(extra.get("subdomain") or "")[:60],
             str(extra.get("published_at") or "")[:40],
             str(extra.get("batch") or "")[:40],
             str(extra.get("analysis") or "")[:1200]),
        )
        conn.commit()
    return int(cur.lastrowid or 0)


def update_story_post_text(post_id: int, summary: str, content: str) -> None:
    """补齐已缓存帖子的正文：同一 URL 再次拿到更长正文时更新，避免阅读器永远只有摘要。"""
    if not post_id:
        return
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE story_posts SET summary = ?, content = ? WHERE id = ?",
            (str(summary or "")[:600], str(content or ""), int(post_id)),
        )
        conn.commit()


def update_story_post_meta(post_id: int, source_kind: str = "", content_kind: str = "",
                           word_count: int = 0, quality_score: float = 0.0) -> None:
    """记录这篇的来源类型、正文类型和质量分；不改正文本身。"""
    if not post_id:
        return
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE story_posts SET source_kind = ?, content_kind = ?, word_count = ?,"
            " quality_score = ? WHERE id = ?",
            (str(source_kind or "")[:20], str(content_kind or "")[:20],
             int(word_count or 0), float(quality_score or 0), int(post_id)),
        )
        conn.commit()


def update_story_post_comments(post_id: int, comments: list, comment_count: int = 0,
                               vote_count: int = 0) -> None:
    """补齐热评和互动数；已有评论不被空结果覆盖。"""
    if not post_id or not comments:
        return
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE story_posts SET comments = ?, comment_count = ?, vote_count = ? WHERE id = ?",
            (json.dumps(comments, ensure_ascii=False)[:6000], int(comment_count or 0),
             int(vote_count or 0), int(post_id)),
        )
        conn.commit()


def find_story_post_by_url(url: str) -> dict | None:
    """按原帖链接查已缓存的帖子（去重用）。"""
    u = str(url or "").strip()[:500]
    if not u:
        return None
    with _lock:
        row = _conn_checked().execute(
            "SELECT id, title, source_url, source_author FROM story_posts WHERE source_url = ? LIMIT 1",
            (u,)).fetchone()
    return dict(row) if row else None


def recent_story_posts(limit: int = 100) -> list[dict]:
    """最近缓存的帖子，供推送链路优先复用已抓到的专栏全文。"""
    n = max(1, min(int(limit or 100), 300))
    with _lock:
        rows = _conn_checked().execute(
            "SELECT id, title, source_url, source_author, summary, content,"
            " source_kind, content_kind, word_count, quality_score, created_at,"
            " domain, subdomain, published_at, batch, analysis"
            " FROM story_posts ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    return [dict(r) for r in rows]


def add_story_memory(entry: dict) -> int:
    with _lock:
        conn = _conn_checked()
        cur = conn.execute(
            "INSERT INTO story_memory (character_id, post_id, source_title, source_url, source_author,"
            " event, emotion, lesson, quote, tags, outcome, facts, evidence, platform)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (entry.get("character_id") or "default")[:40],
                int(entry.get("post_id") or 0),
                (entry.get("source_title") or "")[:200],
                (entry.get("source_url") or "")[:500],
                # P1.5：来源作者不再写死「知乎用户」，用「平台+用户」由上层按 URL 推导
                (entry.get("source_author") or (entry.get("platform") or "原作者") + "用户")[:80],
                (entry.get("event") or "")[:600],
                (entry.get("emotion") or "")[:120],
                (entry.get("lesson") or "")[:400],
                (entry.get("quote") or "")[:200],
                (entry.get("tags") or "")[:200],
                (entry.get("outcome") or "")[:200],     # P1.2 结局锁
                (entry.get("facts") or "")[:600],       # P1.2 事实清单
                (entry.get("evidence") or "")[:400],    # P1.2 原文摘录
                (entry.get("platform") or "")[:40],     # P1.5 平台标注
            ),
        )
        conn.commit()
    return int(cur.lastrowid or 0)


def mark_story_push_read(uid: str, post_id: int) -> None:
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE story_push SET unread = 0, read_at = datetime('now','localtime')"
            " WHERE uid = ? AND post_id = ? AND unread = 1",
            (str(uid or "")[:80], int(post_id or 0)))
        conn.commit()


def create_thinking_session(uid: str, post_id: int, state: dict) -> int:
    """创建一次共思会话；state 里带 analysis/turns/card，整段 JSON 落库。"""
    raw = json.dumps(state or {}, ensure_ascii=False)
    with _lock:
        conn = _conn_checked()
        cur = conn.execute(
            "INSERT INTO thinking_session (uid, post_id, stage, round, state, status)"
            " VALUES (?, ?, ?, ?, ?, 'active')",
            (str(uid or "")[:80], int(post_id or 0),
             str((state or {}).get("stage") or "open")[:20],
             int((state or {}).get("round") or 0), raw))
        conn.commit()
    return int(cur.lastrowid or 0)


def get_thinking_session(session_id: int) -> dict | None:
    with _lock:
        row = _conn_checked().execute(
            "SELECT id, uid, post_id, stage, round, state, status, created_at, updated_at"
            " FROM thinking_session WHERE id = ?", (int(session_id or 0),)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["state"] = json.loads(d.get("state") or "{}")
    except Exception:
        d["state"] = {}
    return d


def update_thinking_session(session_id: int, state: dict, status: str = "active") -> None:
    raw = json.dumps(state or {}, ensure_ascii=False)
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE thinking_session SET stage = ?, round = ?, state = ?, status = ?,"
            " updated_at = datetime('now','localtime') WHERE id = ?",
            (str((state or {}).get("stage") or "open")[:20],
             int((state or {}).get("round") or 0), raw,
             str(status or "active")[:20], int(session_id or 0)))
        conn.commit()


def create_post_talk_session(uid: str, post_id: int, chat_session_id: str, state: dict) -> int:
    """创建一次单帖读帖深聊会话。"""
    raw = json.dumps(state or {}, ensure_ascii=False)
    with _lock:
        conn = _conn_checked()
        cur = conn.execute(
            "INSERT INTO post_talk_session"
            " (uid, post_id, chat_session_id, stage, user_turns, state, status)"
            " VALUES (?, ?, ?, ?, ?, ?, 'active')",
            (str(uid or "")[:80], int(post_id or 0), str(chat_session_id or "")[:60],
             str((state or {}).get("stage") or "open")[:20],
             int((state or {}).get("user_turns") or 0), raw))
        conn.commit()
    return int(cur.lastrowid or 0)


def get_post_talk_session(session_id: int) -> dict | None:
    with _lock:
        row = _conn_checked().execute(
            "SELECT id, uid, post_id, chat_session_id, stage, user_turns, state, status,"
            " created_at, updated_at FROM post_talk_session WHERE id = ?",
            (int(session_id or 0),)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["state"] = json.loads(d.get("state") or "{}")
    except Exception:
        d["state"] = {}
    return d


def update_post_talk_session(session_id: int, state: dict, status: str = "active") -> None:
    raw = json.dumps(state or {}, ensure_ascii=False)
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE post_talk_session SET stage = ?, user_turns = ?, state = ?, status = ?,"
            " updated_at = datetime('now','localtime') WHERE id = ?",
            (str((state or {}).get("stage") or "open")[:20],
             int((state or {}).get("user_turns") or 0), raw,
             str(status or "active")[:20], int(session_id or 0)))
        conn.commit()


def get_active_post_talk(uid: str, chat_session_id: str) -> dict | None:
    with _lock:
        row = _conn_checked().execute(
            "SELECT id, uid, post_id, chat_session_id, stage, user_turns, state, status,"
            " created_at, updated_at FROM post_talk_session"
            " WHERE uid = ? AND chat_session_id = ? AND status = 'active'"
            " ORDER BY id DESC LIMIT 1",
            (str(uid or "")[:80], str(chat_session_id or "")[:60])).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["state"] = json.loads(d.get("state") or "{}")
    except Exception:
        d["state"] = {}
    return d


def get_recent_post_talk(uid: str, chat_session_id: str = "", hours: int = 24) -> dict | None:
    """右栏「观点」用：优先同一个聊天会话里未收束的单帖深聊；
    没有就退到最近一天内聊够轮数的任意一条，刷新或换了会话也接得上。"""
    sql = ("SELECT id, uid, post_id, chat_session_id, stage, user_turns, state, status,"
           " created_at, updated_at FROM post_talk_session")
    with _lock:
        row = None
        if chat_session_id:
            row = _conn_checked().execute(
                sql + " WHERE uid = ? AND chat_session_id = ? AND status = 'active'"
                      " ORDER BY id DESC LIMIT 1",
                (str(uid or "")[:80], str(chat_session_id or "")[:60])).fetchone()
        if not row:
            row = _conn_checked().execute(
                sql + " WHERE uid = ? AND user_turns >= 2 AND status IN ('active','done')"
                      " AND datetime(updated_at) >= datetime('now','localtime','-%d hours')"
                      " ORDER BY id DESC LIMIT 1" % max(1, int(hours or 24)),
                (str(uid or "")[:80],)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["state"] = json.loads(d.get("state") or "{}")
    except Exception:
        d["state"] = {}
    return d


def close_active_post_talk(uid: str, chat_session_id: str, status: str = "abandoned") -> None:
    """同一聊天会话只保留一个活跃单帖会话；开新帖时把旧的标成 abandoned。"""
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE post_talk_session SET status = ?, updated_at = datetime('now','localtime')"
            " WHERE uid = ? AND chat_session_id = ? AND status = 'active'",
            (str(status or "abandoned")[:20], str(uid or "")[:80],
             str(chat_session_id or "")[:60]))
        conn.commit()


def get_comment_view(post_id: int, content_hash: str) -> dict | None:
    with _lock:
        row = _conn_checked().execute(
            "SELECT data FROM comment_view WHERE post_id = ? AND content_hash = ?",
            (int(post_id or 0), str(content_hash or "")[:80])).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["data"] or "{}")
    except Exception:
        return None


def save_comment_view(post_id: int, content_hash: str, data: dict,
                      sample_n: int = 0, comment_total: int = 0) -> None:
    raw = json.dumps(data or {}, ensure_ascii=False)
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "INSERT INTO comment_view"
            " (post_id, content_hash, sample_n, comment_total, data)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(post_id, content_hash) DO UPDATE SET"
            " sample_n = excluded.sample_n, comment_total = excluded.comment_total,"
            " data = excluded.data, updated_at = datetime('now','localtime')",
            (int(post_id or 0), str(content_hash or "")[:80], int(sample_n or 0),
             int(comment_total or 0), raw))
        conn.commit()


def add_comment_reflection(uid: str, session_id: str, post_id: int,
                           user_text: str, side: str, reply: str) -> int:
    with _lock:
        conn = _conn_checked()
        cur = conn.execute(
            "INSERT INTO comment_reflection (uid, session_id, post_id, user_text, side, reply)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (str(uid or "")[:80], str(session_id or "")[:80], int(post_id or 0),
             str(user_text or "")[:1200], str(side or "")[:20], str(reply or "")[:4000]),
        )
        conn.commit()
    return int(cur.lastrowid or 0)


def latest_comment_reflection(uid: str) -> dict | None:
    with _lock:
        row = _conn_checked().execute(
            "SELECT id, post_id, user_text, side, reply, created_at"
            " FROM comment_reflection WHERE uid = ? ORDER BY id DESC LIMIT 1",
            (str(uid or "")[:80],)).fetchone()
    return dict(row) if row else None


def list_comment_posts(limit: int = 30) -> list:
    """有真实评论样本的帖子，供评论卡主动推送挑库存。"""
    with _lock:
        rows = _conn_checked().execute(
            "SELECT id, title, source_url, summary, comment_count, comments"
            " FROM story_posts WHERE comments IS NOT NULL AND comments != '' AND comments != '[]'"
            " ORDER BY id DESC LIMIT ?", (int(limit or 30),)).fetchall()
    out = []
    for row in rows:
        try:
            comments = json.loads(row["comments"] or "[]")
        except Exception:
            comments = []
        if comments:
            d = dict(row)
            d["comments"] = comments
            out.append(d)
    return out


def story_pushed_before(uid: str, post_id: int) -> bool:
    """该用户是否已经推过这篇（跨天去重）。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT 1 FROM story_push WHERE uid = ? AND post_id = ? LIMIT 1",
            (str(uid or "")[:80], int(post_id or 0))).fetchone()
    return bool(row)


def get_hot_snapshot() -> tuple[int, list]:
    """全局热榜快照，返回 (fetched_at, items)。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT fetched_at, items FROM hot_snapshot WHERE id = 1").fetchone()
    if not row:
        return 0, []
    try:
        items = json.loads(row["items"] or "[]")
    except Exception:
        items = []
    return int(row["fetched_at"] or 0), items if isinstance(items, list) else []


def save_hot_snapshot(items: list) -> None:
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "INSERT INTO hot_snapshot (id, fetched_at, items) VALUES (1, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET fetched_at=excluded.fetched_at, items=excluded.items",
            (int(time.time()), json.dumps(items or [], ensure_ascii=False)[:12000]))
        conn.commit()


def hot_push_today(uid: str, date: str) -> dict | None:
    """当天是否已经给这个用户推过热点。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT id, uid, push_date, topic_key, topic_title, score, post_ids, message,"
            " source_kind, content_kind, word_count, quality_score, created_at"
            " FROM hot_push WHERE uid = ? AND push_date = ? LIMIT 1",
            (str(uid or "")[:80], str(date or "")[:10])).fetchone()
    return dict(row) if row else None


def add_hot_push(uid: str, date: str, topic_key: str, topic_title: str,
                 score: float, post_ids: list, message: str,
                 source_kind: str = "", content_kind: str = "",
                 word_count: int = 0, quality_score: float = 0.0) -> dict | None:
    """落一条当日热点推送；当天已有则返回已有那条。"""
    u = str(uid or "")[:80]
    d = str(date or "")[:10]
    with _lock:
        conn = _conn_checked()
        try:
            conn.execute(
                "INSERT INTO hot_push (uid, push_date, topic_key, topic_title, score, post_ids,"
                " message, source_kind, content_kind, word_count, quality_score)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (u, d, str(topic_key or "")[:120], str(topic_title or "")[:200],
                 float(score or 0), json.dumps(post_ids or [], ensure_ascii=False),
                 str(message or "")[:1200], str(source_kind or "")[:20],
                 str(content_kind or "")[:20], int(word_count or 0),
                 float(quality_score or 0)))
            conn.commit()
        except sqlite3.IntegrityError:
            pass
        row = conn.execute(
            "SELECT id, uid, push_date, topic_key, topic_title, score, post_ids, message,"
            " source_kind, content_kind, word_count, quality_score, created_at"
            " FROM hot_push WHERE uid = ? AND push_date = ? LIMIT 1",
            (u, d)).fetchone()
    return dict(row) if row else None


def update_hot_push(uid: str, date: str, topic_key: str, topic_title: str,
                    score: float, post_ids: list, message: str,
                    source_kind: str = "", content_kind: str = "",
                    word_count: int = 0, quality_score: float = 0.0) -> dict | None:
    """覆盖当日热点推送（用于把旧的双帖记录迁移成单帖，或补全消息）。"""
    u = str(uid or "")[:80]
    d = str(date or "")[:10]
    with _lock:
        conn = _conn_checked()
        conn.execute(
            "UPDATE hot_push SET topic_key=?, topic_title=?, score=?, post_ids=?, message=?,"
            " source_kind=?, content_kind=?, word_count=?, quality_score=?"
            " WHERE uid=? AND push_date=?",
            (str(topic_key or "")[:120], str(topic_title or "")[:200],
             float(score or 0), json.dumps(post_ids or [], ensure_ascii=False),
             str(message or "")[:1200], str(source_kind or "")[:20],
             str(content_kind or "")[:20], int(word_count or 0),
             float(quality_score or 0), u, d))
        conn.commit()
        row = conn.execute(
            "SELECT id, uid, push_date, topic_key, topic_title, score, post_ids, message,"
            " source_kind, content_kind, word_count, quality_score, created_at"
            " FROM hot_push WHERE uid = ? AND push_date = ? LIMIT 1",
            (u, d)).fetchone()
    return dict(row) if row else None


def hot_push_source_counts(uid: str, days: int = 7) -> dict:
    """最近 N 天推送的来源分布，用于控制专栏/回答的软比例。"""
    import datetime as _dt
    since = (_dt.date.today() - _dt.timedelta(days=max(1, int(days or 7)))).strftime("%Y-%m-%d")
    with _lock:
        rows = _conn_checked().execute(
            "SELECT source_kind, COUNT(*) AS n FROM hot_push"
            " WHERE uid = ? AND push_date >= ? GROUP BY source_kind",
            (str(uid or "")[:80], since)).fetchall()
    out = {}
    for r in rows:
        key = str(r["source_kind"] or "unknown")
        out[key] = int(r["n"] or 0)
    return out


def hot_topics_since(uid: str, days: int = 7) -> list[str]:
    """最近 N 天推过的话题 key，用于热点去重。"""
    import datetime as _dt
    since = (_dt.date.today() - _dt.timedelta(days=max(1, int(days or 7)))).strftime("%Y-%m-%d")
    with _lock:
        rows = _conn_checked().execute(
            "SELECT topic_key, topic_title FROM hot_push WHERE uid = ? AND push_date >= ?",
            (str(uid or "")[:80], since)).fetchall()
    return [str(r["topic_key"] or r["topic_title"] or "") for r in rows]


def add_push_feedback(uid: str, post_id: int, domain: str = "",
                      feedback: str = "not_interested") -> int:
    """记录推送负反馈；只落反馈，不改画像原文。"""
    with _lock:
        conn = _conn_checked()
        cur = conn.execute(
            "INSERT INTO push_feedback (uid, post_id, domain, feedback, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (str(uid or "")[:80], int(post_id or 0), str(domain or "")[:40],
             str(feedback or "not_interested")[:20], int(time.time())))
        conn.commit()
    return int(cur.lastrowid or 0)


# ---------------- 热榜历史：实时榜按日累积，周/月/年由本地聚合 ----------------

def save_hot_snapshot(items: list, snapshot_date: str = "", snapshot_at: int = 0) -> int:
    """把一次实时榜快照写入 hot_history；同一天同一 topic 只保留最新排名。"""
    import datetime as _dt
    date = (snapshot_date or _dt.date.today().isoformat())[:10]
    ts = int(snapshot_at or time.time())
    n = 0
    with _lock:
        conn = _conn_checked()
        for it in items or []:
            title = str(it.get("title") or "").strip()[:300]
            url = str(it.get("url") or "").strip()[:500]
            key = str(it.get("topic_key") or url or title).strip()[:300]
            if not (title and key):
                continue
            conn.execute(
                "INSERT INTO hot_history (snapshot_date, snapshot_at, topic_key, rank, title, url,"
                " summary, heat_text, heat_value, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(snapshot_date, topic_key) DO UPDATE SET"
                " snapshot_at = excluded.snapshot_at, rank = excluded.rank,"
                " title = excluded.title, url = excluded.url, summary = excluded.summary,"
                " heat_text = excluded.heat_text, heat_value = excluded.heat_value,"
                " updated_at = excluded.updated_at",
                (date, ts, key, int(it.get("rank") or 0), title, url,
                 str(it.get("summary") or "")[:500], str(it.get("heat_text") or "")[:60],
                 float(it.get("heat_value") or 0), ts, ts),
            )
            n += 1
        conn.commit()
    return n


_SEARCH_STOP_GRAMS = {
    "为什", "什么", "么会", "么样", "怎么", "怎样", "如何", "为何",
    "哪些", "哪个", "哪里", "可以", "能不", "不能", "这个", "那个",
    "一个", "我们", "你们", "他们", "真的", "到底", "意味", "最后",
    "之后", "之前", "现在", "这里", "那里", "是不", "不是", "有什",
    "没什", "就是", "还是", "或者", "以及", "关于", "对于", "这种",
    "那种", "一件", "事情", "问题", "为什么", "是什么", "有什么",
}


def _search_grams(query: str) -> list:
    """只保留有区分度的 2/3/4 字片段；「为什么」这类高频词不参与打分。"""
    q = re.sub(r"[\s？?!！。，,、；;：:\"'“”‘’（）()\[\]【】]+", "", query or "")
    if not q:
        return []
    out = []
    for n in (2, 3, 4):
        for i in range(max(0, len(q) - n + 1)):
            g = q[i:i + n]
            if not g or g in _SEARCH_STOP_GRAMS:
                continue
            if all(c in "的了呢吗吧啊呀么什为如怎哪" for c in g):
                continue
            out.append((g, n))
    return out


def search_story_posts(query: str, limit: int = 5) -> list[dict]:
    """在站内知乎库存里按关键词找帖子；不做向量，中文 2/3/4 字滑窗打分。

    搜索前先剔除「为什么 / 如何 / 可以」这类高频虚词，避免一条只含「为什么」
    的无关帖子靠常用词挤进结果。
    """
    q = (query or "").strip()
    if not q:
        return []
    grams = _search_grams(q)
    if not grams:
        return []
    with _lock:
        rows = _conn_checked().execute(
            "SELECT id, title, source_url, source_author, summary, content, domain, batch"
            " FROM story_posts WHERE (batch LIKE 'zhihu_stock%' OR source_kind = 'zhihu')"
            " ORDER BY id DESC"
        ).fetchall()
    scored = []
    min_score = 4 if len(q) > 8 else 2
    for r in rows:
        title = str(r["title"] or "")
        summary = str(r["summary"] or "")[:500]
        matched = set()
        score = 0
        for g, n in grams:
            if g in title:
                matched.add(g)
                score += n * 2
            elif g in summary:
                matched.add(g)
                score += n
        if score < min_score:
            continue
        has_long = any(len(g) >= 3 for g in matched)
        if not has_long and len(matched) < 2:
            continue
        d = dict(r)
        d["score"] = score
        scored.append(d)
    scored.sort(key=lambda x: (-x["score"], -int(x["id"] or 0)))
    return scored[:max(1, min(int(limit or 5), 10))]


def story_posts_for_match(limit: int = 420, kind: str = "all") -> list[dict]:
    """给「模型判同一件事」用的候选池：不做任何关键词过滤。

    关键词只该用来捞，不该用来判。kind 可只取站外评论（comment）或知乎库存，
    评论是真人评论、带明确立场，优先用它们；知乎库存质量参差，放在后面补。
    """
    total = max(40, min(int(limit or 420), 600))
    if kind == "comment":
        parts = [("source_kind = 'comment'", total)]
    elif kind == "zhihu":
        parts = [("(batch LIKE 'zhihu_stock%' OR source_kind = 'zhihu')", total)]
    else:
        parts = [("source_kind = 'comment'", int(total * 0.6)),
                 ("(batch LIKE 'zhihu_stock%' OR source_kind = 'zhihu')", int(total * 0.4))]
    out = []
    with _lock:
        conn = _conn_checked()
        for cond, n in parts:
            rows = conn.execute(
                "SELECT id, title, source_url, source_author, summary, domain"
                " FROM story_posts WHERE " + cond + " AND LENGTH(title) >= 8" +
                " ORDER BY id DESC LIMIT ?", (max(20, n),),
            ).fetchall()
            out.extend(dict(r) for r in rows)
    return out


def get_story_post(post_id: int) -> dict | None:
    with _lock:
        row = _conn_checked().execute(
            "SELECT id, title, source_url, source_author, summary, content,"
            " author_avatar, vote_count, comment_count, comments, tags,"
            " source_kind, content_kind, word_count, quality_score, created_at,"
            " domain, subdomain, published_at, batch, analysis"
            " FROM story_posts WHERE id = ?",
            (post_id,),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["comments"] = json.loads(d.get("comments") or "[]")
    except Exception:
        d["comments"] = []
    return d


def story_card(memory_id: int) -> dict | None:
    """卡片数据：故事条目 + 关联原帖标题/摘要（前端渲染「来源贴」卡片用）。
    P1.6：带 outcome/facts/evidence/platform，前端渲染原文对照区。"""
    with _lock:
        row = _conn_checked().execute(
            "SELECT m.id, m.post_id, m.source_title, m.source_url, m.event, m.emotion, m.quote,"
            " m.outcome, m.facts, m.evidence, m.platform, m.source_author,"
            " p.title AS post_title, p.summary AS post_summary"
            " FROM story_memory m LEFT JOIN story_posts p ON p.id = m.post_id"
            " WHERE m.id = ?",
            (memory_id,),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["title"] = d.get("post_title") or d.get("source_title") or "一篇真实上岸经验"
    return d


def story_search(query: str, character_id: str = "default", top: int = 3) -> list[dict]:
    """MVP 检索：用户消息与 tags/event/emotion/lesson 的关键词重合评分，取 top-N。

    不引入向量库（任务书 4.4 铁律）。中文按 2 字滑窗切词，命中计数。
    """
    q = (query or "").strip()
    if not q:
        return []
    # 停用词：太短/太泛的滑窗无区分度
    stop = {"的", "了", "是", "我", "你", "他", "她", "在", "有", "个", "吗", "呢", "啊", "吧", "不", "很", "也", "都", "就", "还", "被", "让", "和", "跟", "对", "能", "会", "要", "想", "说", "去", "来", "做", "好", "怎", "什么", "怎么", "自己", "感觉", "觉得", "今天", "现在"}
    grams = set()
    for n in (2, 3):
        for i in range(max(0, len(q) - n + 1)):
            g = q[i:i + n]
            if g and g not in stop and not all(c in "？?!！。，,. " for c in g):
                grams.add(g)
    if not grams:
        return []
    with _lock:
        rows = _conn_checked().execute(
            "SELECT id, post_id, source_title, source_url, source_author, event, emotion, lesson, quote, tags, outcome, facts"
            " FROM story_memory WHERE character_id = ? ORDER BY id",
            (character_id,),
        ).fetchall()
    scored = []
    for r in rows:
        hay = " ".join([r["tags"], r["event"], r["emotion"], r["lesson"], r["quote"], r["source_title"],
                        r["outcome"] or "", r["facts"] or ""])
        score = sum(1 for g in grams if g in hay)
        if score > 0:
            d = dict(r)
            d["score"] = score
            scored.append(d)
    scored.sort(key=lambda x: (-x["score"], -x["id"]))
    return scored[:top]


def story_recent(character_id: str = "default", top: int = 2) -> list[dict]:
    """兜底：没有命中时给最近入库的条目，保证研友始终有真实素材可用。"""
    with _lock:
        rows = _conn_checked().execute(
            "SELECT id, post_id, source_title, source_url, source_author, event, emotion, lesson, quote, tags"
            " FROM story_memory WHERE character_id = ? ORDER BY id DESC LIMIT ?",
            (character_id, top),
        ).fetchall()
    return [dict(r) for r in rows]


def story_cache_recent(topic: str, days: int = 7) -> dict | None:
    """P4.3 同话题 7 天缓存：tags 里存的是抓取时的完整话题串，
    7 天内抓过同一话题就直接复用（检索重合评分走 story_search 的老路，不在这里做）。"""
    t = (topic or "").strip()
    if not t:
        return None
    with _lock:
        rows = _conn_checked().execute(
            "SELECT id, post_id, source_title, source_url, source_author, event, emotion, lesson, quote,"
            " tags, outcome, facts, evidence, platform"
            " FROM story_memory WHERE tags LIKE ? AND created_at >= datetime('now','localtime', ?)"
            " ORDER BY id DESC LIMIT 1",
            ("%" + t[:60] + "%", f"-{int(days)} days"),
        ).fetchall()
    return dict(rows[0]) if rows else None


# ---------------- 观潮 P5 学习计划（对话式生成 + 每日打卡 + 研友进门提醒） ----------------

# ---------------------------------------------------------- 考研目标画像（采集 skill）
# ---------------------------------------------------------- 计划表 + 番茄钟（学习页）
def _recalc_subject_progress(conn, user_id: str, subject: str) -> None:
    """进度按天计：完成天数 / 总任务拆分天数（total_days），完成一天涨 1/total_days。
    完成天数 = 该科有任意一条任务被勾完成的去重日期数，跟当天学了多久无关。"""
    row = conn.execute("SELECT total_days, daily_minutes, total_minutes FROM plan_subject"
                       " WHERE user_id = ? AND subject = ?", (user_id, subject)).fetchone()
    if not row:
        return
    total_days = int(row["total_days"] or 0)
    if total_days <= 0:
        daily = int(row["daily_minutes"] or 0)
        total_days = max(1, int(round(int(row["total_minutes"] or 0) / daily))) if daily > 0 else 0
    done_days = conn.execute(
        "SELECT COUNT(DISTINCT task_date) FROM daily_task"
        " WHERE user_id = ? AND subject = ? AND done = 1", (user_id, subject)
    ).fetchone()[0]
    done_days = int(done_days or 0)
    pct = 0 if total_days <= 0 else min(100, round(done_days * 100.0 / total_days, 2))
    conn.execute("UPDATE plan_subject SET total_days = ?, done_days = ?, progress = ?,"
                 " updated_at = datetime('now','localtime')"
                 " WHERE user_id = ? AND subject = ?",
                 (total_days, done_days, pct, user_id, subject))


def list_companion_prefs(user_id: str) -> list:
    with _lock:
        rows = _conn_checked().execute(
            "SELECT character_id, name, size_scale FROM companion_pref WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    return [{"character_id": r["character_id"], "name": r["name"] or "",
             "size_scale": float(r["size_scale"] or 1.0)} for r in rows]


def set_companion_pref(user_id: str, character_id: str,
                       name: str | None = None, size_scale: float | None = None) -> dict:
    """部分更新：name/size_scale 传 None 表示不改。返回更新后的完整偏好。"""
    with _lock:
        conn = _conn_checked()
        row = conn.execute(
            "SELECT name, size_scale FROM companion_pref WHERE user_id = ? AND character_id = ?",
            (user_id, character_id),
        ).fetchone()
        cur_name = row["name"] if row else ""
        cur_size = float(row["size_scale"]) if row and row["size_scale"] else 1.0
        if name is not None:
            cur_name = name.strip()[:12]
        if size_scale is not None:
            cur_size = max(0.6, min(2.0, float(size_scale)))
        conn.execute(
            "INSERT OR REPLACE INTO companion_pref (user_id, character_id, name, size_scale, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, character_id, cur_name, cur_size, _now()),
        )
        conn.commit()
    return {"character_id": character_id, "name": cur_name, "size_scale": cur_size}


# ---------------------------------------------------------------- quiz_chains（小老师模式问题链）

# ---------- AI 教学老师：大纲 + 教学线（2026-10-09） ----------

# ---------- M4: 亲密度 + 讲题战报存档 ----------

INTIMACY_PER_LEVEL = 50
INTIMACY_MAX_LEVEL = 7


def get_intimacy(user_id: str, character_id: str) -> dict:
    with _lock:
        row = _conn_checked().execute(
            'SELECT exp FROM companion_intimacy WHERE user_id = ? AND character_id = ?',
            (user_id, character_id),
        ).fetchone()
    exp = int(row['exp'] or 0) if row else 0
    level = min(INTIMACY_MAX_LEVEL, 1 + exp // INTIMACY_PER_LEVEL)
    in_level = 0 if level >= INTIMACY_MAX_LEVEL else exp % INTIMACY_PER_LEVEL
    return {'exp': exp, 'level': level, 'exp_in_level': in_level,
            'per_level': INTIMACY_PER_LEVEL, 'max_level': INTIMACY_MAX_LEVEL}


def add_intimacy(user_id: str, character_id: str, delta: int) -> dict:
    # 加经验（只增不减）；返回最新亲密度快照
    if delta <= 0:
        return get_intimacy(user_id, character_id)
    now = int(time.time() * 1000)
    with _lock:
        _conn_checked().execute(
            'INSERT INTO companion_intimacy (user_id, character_id, exp, updated_at) VALUES (?, ?, ?, ?) '
            'ON CONFLICT (user_id, character_id) DO UPDATE SET exp = exp + excluded.exp, updated_at = excluded.updated_at',
            (user_id, character_id, int(delta), now))
        _conn_checked().commit()
    return get_intimacy(user_id, character_id)


# ---------- 造角色二期: 用户自定义伴学角色 ----------

_custom_ensured = False


# ============================================================ 考研题库（2026-11-14）
# 科目目录：按「公共课 / 专业课统考」两层组织，direction 用于前端方向分组。
# 立项依据（2026-11-14 联网核实）：2027 考研统考科目已扩至 25 门，408 为改考最猛方向
#（深大人工智能/软件学院亦改 408），自命题正在变成少数派。

_KAOYAN_SUBJECTS = [
    # (code, name, kind, direction, sort)
    ("101", "思想政治理论", "public", "公共课", 10),
    ("201", "英语一", "public", "公共课", 20),
    ("204", "英语二", "public", "公共课", 30),
    ("301", "数学一", "public", "公共课", 40),
    ("302", "数学二", "public", "公共课", 50),
    ("303", "数学三", "public", "公共课", 60),
    ("408", "计算机学科专业基础", "special", "计算机类", 100),
    ("396", "经济类综合能力", "special", "经济类", 200),
    ("199", "管理类综合能力", "special", "管理类", 210),
    ("397", "法硕专业基础（法学）", "special", "法律硕士", 300),
    ("398", "法硕专业基础（非法学）", "special", "法律硕士", 310),
    ("497", "法硕综合（法学）", "special", "法律硕士", 320),
    ("498", "法硕综合（非法学）", "special", "法律硕士", 330),
    ("311", "教育学专业基础", "special", "教育类", 400),
    ("333", "教育综合（专硕）", "special", "教育类", 410),
    ("312", "心理学专业基础", "special", "心理学", 500),
    ("313", "历史学基础", "special", "历史学", 600),
    ("306", "临床医学综合能力（西医）", "special", "医学", 700),
    ("307", "临床医学综合能力（中医）", "special", "医学", 710),
    ("314", "数学（农）", "special", "农学", 800),
    ("315", "化学（农）", "special", "农学", 810),
    ("414", "植物生理学与生物化学", "special", "农学", 820),
    ("415", "动物生理学与生物化学", "special", "农学", 830),
]

def _o(*pairs):
    """快速构造选项列表。"""
    return [{"key": k, "text": t} for k, t in pairs]


_KAOYAN_DEMO_QUESTIONS = [
    # ---- 408 · 数据结构（示例题，覆盖经典考点；真题数据后续分批导入） ----
    {"subject": "408", "chapter": "数据结构", "kp": "栈与队列", "difficulty": 2,
     "stem": "设入栈序列为 1、2、3、4，则下列哪个出栈序列是不可能的？",
     "options": _o(("A", "1 2 3 4"), ("B", "4 3 2 1"), ("C", "3 1 2 4"), ("D", "2 1 4 3")),
     "answer": "C",
     "explain": "依次入栈可模拟各序列：C 选项先弹出 3 后，栈顶是 2，下一个出栈的只能是 2，不可能先出 1，故 C 不可能。"},
    {"subject": "408", "chapter": "数据结构", "kp": "栈与队列", "difficulty": 2,
     "stem": "循环队列用数组 Q[0..99] 存储，当前 rear=30、front=10，则队列中的元素个数为？",
     "options": _o(("A", "20"), ("B", "21"), ("C", "80"), ("D", "90")),
     "answer": "A",
     "explain": "循环队列元素个数 = (rear - front + M) % M = (30 - 10 + 100) % 100 = 20。"},
    {"subject": "408", "chapter": "数据结构", "kp": "二叉树", "difficulty": 2,
     "stem": "一棵二叉树中有 10 个度为 2 的结点，则叶子结点的个数为？",
     "options": _o(("A", "9"), ("B", "10"), ("C", "11"), ("D", "12")),
     "answer": "C",
     "explain": "二叉树满足 n0 = n2 + 1（叶子数 = 度为 2 的结点数 + 1），故叶子数 = 10 + 1 = 11。"},
    {"subject": "408", "chapter": "数据结构", "kp": "二叉树", "difficulty": 3,
     "stem": "一棵完全二叉树共有 100 个结点，则叶子结点的个数为？",
     "options": _o(("A", "49"), ("B", "50"), ("C", "51"), ("D", "52")),
     "answer": "B",
     "explain": "n=100 时 n1 只能为 1（n0+n2=99 为奇数，需 n1 补成偶数）。由 n0=n2+1 得 2n2+1=99，n2=49，n0=50。"},
    {"subject": "408", "chapter": "数据结构", "kp": "排序", "difficulty": 2,
     "stem": "下列排序算法中，最坏情况下时间复杂度为 O(n^2) 的是？",
     "options": _o(("A", "归并排序"), ("B", "堆排序"), ("C", "快速排序"), ("D", "希尔排序")),
     "answer": "C",
     "explain": "快速排序在序列已基本有序（划分极不平衡）时退化为 O(n^2)；归并/堆排序最坏仍为 O(n log n)。"},
    {"subject": "408", "chapter": "数据结构", "kp": "哈夫曼树", "difficulty": 2,
     "stem": "具有 9 个叶子结点的哈夫曼树，其总结点数为？",
     "options": _o(("A", "17"), ("B", "18"), ("C", "19"), ("D", "20")),
     "answer": "A",
     "explain": "哈夫曼树没有度为 1 的结点，总结点数 = 2n0 - 1 = 2*9 - 1 = 17。"},
    {"subject": "408", "chapter": "数据结构", "kp": "图的遍历", "difficulty": 2,
     "stem": "对图进行广度优先搜索（BFS）时，需要借助的辅助数据结构是？",
     "options": _o(("A", "栈"), ("B", "队列"), ("C", "堆"), ("D", "散列表")),
     "answer": "B",
     "explain": "BFS 按「先访问的顶点先扩展」的顺序分层遍历，天然对应队列的先进先出；DFS 才用栈。"},
    {"subject": "408", "chapter": "数据结构", "kp": "图的存储", "difficulty": 3,
     "stem": "一个具有 6 个顶点、5 条边的无向图，采用邻接表存储，则边表结点总数为？",
     "options": _o(("A", "5"), ("B", "10"), ("C", "11"), ("D", "12")),
     "answer": "B",
     "explain": "无向图的每条边在邻接表中出现两次（两个端点各存一次），边表结点数 = 2e = 10。"},
    {"subject": "408", "chapter": "数据结构", "kp": "线性表", "difficulty": 2,
     "stem": "在单链表中，已知 p 指向某结点，要在 p 之后插入新结点 s，正确的操作顺序是？",
     "options": _o(("A", "p->next=s; s->next=p->next;"), ("B", "s->next=p->next; p->next=s;"),
                   ("C", "s->next=p; p->next=s->next;"), ("D", "p->next=s->next; s->next=p;")),
     "answer": "B",
     "explain": "必须先让 s 接上 p 的原后继（s->next=p->next），再修改 p->next；若先改 p->next，原后继就丢了。"},
    {"subject": "408", "chapter": "数据结构", "kp": "线性表", "difficulty": 2,
     "stem": "与顺序表相比，链表的显著优点是？",
     "options": _o(("A", "可随机存取任一元素"), ("B", "存储密度更高"),
                   ("C", "插入删除无需移动元素"), ("D", "占用空间一定更少")),
     "answer": "C",
     "explain": "链表通过修改指针即可完成插删（定位后 O(1)）；顺序表插删平均要移动一半元素。代价是链表失去随机存取、存储密度更低。"},
    # ---- 301 数学一 · 高等数学（示例） ----
    {"subject": "301", "chapter": "高等数学", "kp": "极限", "difficulty": 1,
     "stem": "lim(x→0) sin(3x) / x 的值为？",
     "options": _o(("A", "1"), ("B", "1/3"), ("C", "3"), ("D", "不存在")),
     "answer": "C",
     "explain": "sin(3x)/x = 3 · sin(3x)/(3x)，由重要极限 lim(t→0) sin t / t = 1，得极限为 3。"},
    {"subject": "301", "chapter": "高等数学", "kp": "导数与切线", "difficulty": 1,
     "stem": "曲线 y = x^2 在点 (1, 1) 处的切线斜率为？",
     "options": _o(("A", "1"), ("B", "2"), ("C", "1/2"), ("D", "3")),
     "answer": "B",
     "explain": "y' = 2x，代入 x=1 得切线斜率 2。"},
    # ---- 101 政治 · 马原（示例） ----
    {"subject": "101", "chapter": "马克思主义基本原理", "kp": "哲学基本问题", "difficulty": 2,
     "stem": "哲学的基本问题是？",
     "options": _o(("A", "思维与存在的关系问题"), ("B", "人与自然的关系问题"),
                   ("C", "理论与实践的关系问题"), ("D", "个人与社会的关系问题")),
     "answer": "A",
     "explain": "恩格斯指出：全部哲学，特别是近代哲学的重大的基本问题，是思维和存在的关系问题。"},
    {"subject": "101", "chapter": "马克思主义基本原理", "kp": "认识论", "difficulty": 2,
     "stem": "实践之所以是检验真理的唯一标准，是因为实践具有？",
     "options": _o(("A", "直接现实性"), ("B", "客观实在性"), ("C", "社会历史性"), ("D", "能动性")),
     "answer": "A",
     "explain": "实践能把主观认识同客观实际联系起来加以对照，其直接现实性是检验真理的标准所在。"},
    # ---- 201 英语一 · 词汇（示例） ----
    {"subject": "201", "chapter": "词汇语法", "kp": "词义辨析", "difficulty": 2,
     "stem": "Choose the word closest in meaning to \"essential\":",
     "options": _o(("A", "crucial"), ("B", "casual"), ("C", "optional"), ("D", "suspicious")),
     "answer": "A",
     "explain": "essential（必不可少的）≈ crucial（关键的）；casual 随意的、optional 可选的、suspicious 可疑的。"},
    {"subject": "201", "chapter": "词汇语法", "kp": "词义辨析", "difficulty": 2,
     "stem": "The committee decided to _____ the plan due to insufficient funding.",
     "options": _o(("A", "abandon"), ("B", "accomplish"), ("C", "accelerate"), ("D", "advocate")),
     "answer": "A",
     "explain": "资金不足，所以「放弃(abandon)」计划才通顺；accomplish 完成、accelerate 加速、advocate 提倡均与语境矛盾。"},
]


