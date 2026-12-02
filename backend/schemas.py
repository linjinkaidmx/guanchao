from pydantic import BaseModel, Field






# ---------------- 账号体系 ----------------

class RegisterRequest(BaseModel):
    nickname: str
    password: str
    password_confirm: str = ""
    client_id: str = ""


class LoginRequest(BaseModel):
    nickname: str
    password: str


class VerifyRequest(BaseModel):
    token: str = ""


class ChangePasswordRequest(BaseModel):
    token: str = ""
    old_password: str = ""
    new_password: str = ""
    password_confirm: str = ""


class RecoverRequest(BaseModel):
    nickname: str
    backup_code: str = ""
    new_password: str = ""
    password_confirm: str = ""


class AdminResetRequest(BaseModel):
    nickname: str
    new_password: str = ""


# ---------------- 个人主页 ----------------

class ProfileSaveRequest(BaseModel):
    token: str = ""
    profile: dict = {}        # 头像/签名/学校/专业/年级/偏好等（整体覆盖）


class RenameRequest(BaseModel):
    token: str = ""
    password: str = ""        # 安全校验：改名必须验密码
    new_nickname: str = ""


class DeleteAccountRequest(BaseModel):
    token: str = ""
    password: str = ""


class ResetBackupRequest(BaseModel):
    token: str = ""
    password: str = ""


class FeedbackRequest(BaseModel):
    token: str = ""
    content: str = ""
    contact: str = ""
    version: str = ""


class QuoteRef(BaseModel):
    """一条被引用的历史消息（只作为本轮上下文，不改变系统规则）。"""
    message_id: int = 0
    session_id: str = ""
    role: str = ""         # user | assistant
    content: str = ""


class HotRef(BaseModel):
    """用户从站内热榜点进来时带上的上下文；url 只读展示，不用于抓正文。"""
    title: str = ""
    url: str = ""
    period: str = "today"   # today | week | month | year
    rank: int = 0















class CompanionChatRequest(BaseModel):
    """刘看山闲聊：默认固定人设，按会话隔离聊天记录。"""
    token: str = ""
    character: str = ""    # 角色 id
    name: str = ""         # 当前显示名
    persona: str = ""      # 人设描述
    message: str = ""
    history: list = []     # 已登录时以云端历史为准，该字段仅作旧客户端兼容
    session_id: str = ""   # 聊天记录会话 id（记忆按会话隔离）
    story_id: int = 0      # 共读模式——用户点开故事卡片后带着原帖聊，注入原帖内容
    quote: QuoteRef | None = None  # 引用历史消息（可选）
    hot: HotRef | None = None   # 热榜点击上下文
    hot_intent: str = ""    # 用户选完动机卡后的稳定值：understand/compare/opine/personal/browse/other




class CompanionMessageSearchRequest(BaseModel):
    token: str = ""
    character: str = ""
    query: str = ""
    scope: str = "all"      # all | current
    session_id: str = ""
    limit: int = 30
    offset: int = 0


class CompanionMessageDeleteRequest(BaseModel):
    token: str = ""
    character: str = ""
    session_id: str = ""
    ids: list[int] = []


class CompanionProactiveRequest(BaseModel):
    """观潮 P3：研友主动分享——前端当天首次进伙伴页后调用，服务端权威频控 + 生成一条像朋友发微信的日常分享。"""
    token: str = ""
    character: str = ""
    session_id: str = ""


class CompanionPushFeedbackRequest(BaseModel):
    """每日推送负反馈：用户点“不感兴趣”，按领域降权/停推。"""
    token: str = ""
    post_id: int = 0
    domain: str = ""


class ZhihuContentsRequest(BaseModel):
    """我的页：获取当前登录用户自己的知乎公开创作（需知乎 OAuth 授权）。"""
    token: str = ""
    content_type: str = "all"
    limit: int = 20
    offset: int = 0


class ZhihuFolloweesRequest(BaseModel):
    """我的页：当前知乎授权用户的公开关注列表。"""
    token: str = ""
    limit: int = 20
    offset: int = 0


class ZhihuFavlistsRequest(BaseModel):
    """我的页：当前知乎授权用户的公开收藏夹列表。"""
    token: str = ""
    limit: int = 20


class ZhihuFavlistContentsRequest(BaseModel):
    """我的页：指定公开收藏夹中的内容。"""
    token: str = ""
    favlist_url_token: int = 0
    limit: int = 20
    offset: int = 0


class ZhihuCollectionsRequest(BaseModel):
    """我的页：当前知乎授权用户的近期收藏。"""
    token: str = ""
    limit: int = 20


class ZhihuProfileRequest(BaseModel):
    """用户画像：一次拉齐创作、关注、收藏夹、近期收藏。"""
    token: str = ""
    contents_limit: int = 20
    followees_limit: int = 20
    favlists_limit: int = 20
    collections_limit: int = 20


class CocoonProfileRequest(BaseModel):
    """信息茧房画像：从公开样本 + 最近对话 + 思考档案实时生成八维画像。"""
    token: str = ""
    refresh: bool = False
    opinion_count: int = 0


class OnboardingGetRequest(BaseModel):
    """首次进入：读取用户自述的信息食谱。"""
    token: str = ""


class OnboardingSaveRequest(BaseModel):
    """首次进入：保存兴趣、话题关系、异见反应与帮助意图。"""
    token: str = ""
    interests: list = []
    stretch: list = []
    primary_topic: str = ""
    relation: str = ""
    counter_style: str = ""
    emotion: str = ""
    help_intent: str = ""
    skipped: bool = False


class CocoonExploreRequest(BaseModel):
    """换一个视角：按画像缺口生成检索计划，返回 2 张视角卡。"""
    token: str = ""
    gap: str = ""
    refresh: bool = False


class CocoonExploreFeedbackRequest(BaseModel):
    """换一个视角的反馈：helpful / disagree / too_far。"""
    token: str = ""
    run_id: str = ""
    url: str = ""
    feedback: str = ""










































class CompanionHistoryRequest(BaseModel):
    """拉取伙伴页云端聊天历史 + 全部角色偏好（名字/大小）。"""
    token: str = ""
    character: str = ""
    session_id: str = ""   # p20：只取该会话的消息；为空兼容旧客户端（全量流水）


class CompanionSessionListRequest(BaseModel):
    """p20：历史对话列表（标题/计数/最后一句/是否含进行中的链）。"""
    token: str = ""
    character: str = ""


class CompanionSessionCreateRequest(BaseModel):
    """p20：新开一条聊天记录（每角色 30 条上限，超出自动清最旧）。"""
    token: str = ""
    character: str = ""


class ThoughtArchiveRequest(BaseModel):
    """电脑端思考档案：拉取历史思辨目录；pending 时后台提炼主题。"""
    token: str = ""
    character: str = "default"
    limit: int = 8


class ThoughtTrajectoryRequest(BaseModel):
    """个人书房「最近思辨脉络」：聚合思考档案、辩论收束与已成稿观点，提炼近期思考脉络。"""
    token: str = ""
    character: str = "default"
    opinions: list = []
    refresh: bool = False


class SandboxSetupRequest(BaseModel):
    """入局沙盘：根据热榜或议题生成围观立场 + 2 个对立当事人身份 + 首回合情景。"""
    token: str = ""
    title: str = ""
    summary: str = ""
    url: str = ""
    force: bool = False


class SandboxStepRequest(BaseModel):
    """入局沙盘：提交本回合选择或自由输入，推进下一回合或终局入局签。"""
    token: str = ""
    state: dict = {}
    choice_text: str = ""
    is_custom: bool = False


class SandboxSaveRequest(BaseModel):
    """入局沙盘：将终局入局签收进思考档案，联动五维画像与思辨脉络。"""
    token: str = ""
    title: str = ""
    role_name: str = ""
    seal: str = ""
    question: str = ""
    summary: str = ""


class CompanionSessionRenameRequest(BaseModel):
    """p20：重命名聊天记录（≤18 字）。"""
    token: str = ""
    session_id: str = ""
    title: str = ""


class CompanionSessionDeleteRequest(BaseModel):
    """p20：删除聊天记录（消息级联删除、进行中的链作废）。"""
    token: str = ""
    session_id: str = ""


class CompanionPrefRequest(BaseModel):
    """角色偏好：改名 + 页面立绘大小（0.6~2.0，None 表示不修改）。"""
    token: str = ""
    character: str = ""
    name: str | None = None
    size_scale: float | None = None




class CompanionAsrRequest(BaseModel):
    """语音转文字：浏览器录好 WAV 转 base64 上传。"""
    token: str = ""
    audio_base64: str = ""
    mime: str = "wav"




# ---------------- 讲解追问 / 换个讲法 ----------------





# ---------------- 批次2：变式题 / AI 对话 ----------------





# ---------------- 批次4：学情分析 ----------------





# ---------------- 社区：论坛 ----------------















# ---------------- 社区：学习小组 ----------------















# ---------------- 班级模块 ----------------

















































# ---------------- AI 教学老师（2026-10-09） ----------------

from pydantic import model_validator























# ---------------- 考研题库（2026-11-14） ----------------







