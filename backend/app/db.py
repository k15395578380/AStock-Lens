"""业务数据库（SQLite，可切换 PostgreSQL）。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import (JSON, Column, DateTime, Float, Integer, String, Text,
                        UniqueConstraint, create_engine, event, select)
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import DATABASE_URL

connect_args = {"check_same_thread": False, "timeout": 30} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
Base = declarative_base()


class Setting(Base):
    __tablename__ = "settings"
    key = Column(String(100), primary_key=True)
    value = Column(Text)  # JSON 字符串
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class WatchGroup(Base):
    __tablename__ = "watch_groups"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, default=1, index=True)  # 预留多用户
    name = Column(String(50))
    sort = Column(Integer, default=0)


class WatchItem(Base):
    __tablename__ = "watch_items"
    __table_args__ = (UniqueConstraint("group_id", "code"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, default=1, index=True)
    group_id = Column(Integer, index=True)
    code = Column(String(10))
    name = Column(String(50))
    note = Column(Text, default="")
    added_at = Column(DateTime, default=datetime.now)


class Report(Base):
    """复盘报告、个股分析等 AI/数据产出。"""
    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("kind", "ref", "date"),)
    id = Column(Integer, primary_key=True)
    kind = Column(String(30), index=True)  # market_review / stock_analysis
    ref = Column(String(30), default="")   # 股票代码等
    date = Column(String(10), index=True)
    data = Column(JSON)
    ai_text = Column(Text, default="")
    ai_model = Column(String(80), default="")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class AIUsage(Base):
    __tablename__ = "ai_usage"
    id = Column(Integer, primary_key=True)
    ts = Column(DateTime, default=datetime.now, index=True)
    scene = Column(String(40))
    provider = Column(String(40))
    model = Column(String(80))
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    cost_cny = Column(Float, default=0)
    ok = Column(Integer, default=1)
    error = Column(Text, default="")


class TaskLog(Base):
    __tablename__ = "task_logs"
    id = Column(Integer, primary_key=True)
    task = Column(String(60), index=True)
    started_at = Column(DateTime, default=datetime.now, index=True)
    finished_at = Column(DateTime)
    status = Column(String(20))  # running / success / failed / skipped
    message = Column(Text, default="")


class KVCache(Base):
    __tablename__ = "kv_cache"
    key = Column(String(200), primary_key=True)
    value = Column(Text)
    expires_at = Column(DateTime, index=True)


# ==================== 第二期新增模型 ====================
class NewsItem(Base):
    """准实时 7x24 电报、自选股巨潮公告与重点资讯。"""
    __tablename__ = "news_items"
    id = Column(Integer, primary_key=True)
    uid = Column(String(64), unique=True, index=True)
    kind = Column(String(30), index=True)  # telegraph / announcement / stock_news
    code = Column(String(12), default="", index=True)
    stock_name = Column(String(50), default="")
    title = Column(String(300))
    content = Column(Text, default="")
    source = Column(String(50), default="")
    url = Column(String(500), default="")
    pub_time = Column(String(30), index=True)
    level = Column(String(10), default="P3", index=True)  # P1 / P2 / P3
    sentiment = Column(String(20), default="中性")  # 利好 / 利空 / 中性
    tags = Column(JSON, default=list)
    ai_summary = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.now, index=True)


class AnomalyEvent(Base):
    """盘中/收盘异动捕获与多维归因记录。"""
    __tablename__ = "anomaly_events"
    id = Column(Integer, primary_key=True)
    event_key = Column(String(120), unique=True, index=True)
    trade_date = Column(String(12), index=True)
    triggered_at = Column(DateTime, default=datetime.now, index=True)
    code = Column(String(12), index=True)
    name = Column(String(50))
    group_name = Column(String(50), default="")
    is_watch = Column(Integer, default=1, index=True)
    anomaly_type = Column(String(40), index=True)  # 大幅拉升 / 急跌预警 / 涨停封板 / 放量异动 / 火箭发射 / 高台跳水 等
    level = Column(String(10), default="P2", index=True)  # P1 / P2 / P3
    price = Column(Float)
    pct = Column(Float)
    turnover = Column(Float)
    vol_ratio = Column(Float)
    detail = Column(Text, default="")
    rule_attribution = Column(Text, default="")  # 毫秒级客观关联归因（板块共振+同日公告/电报）
    related_items = Column(JSON, default=list)
    ai_attribution = Column(Text, default="")    # AI 深度异动归因（带缓存）
    ai_model = Column(String(80), default="")
    notified = Column(Integer, default=0)        # 0未推送 1已推送 2免打扰静默


class AlertRule(Base):
    """可配置分级提醒规则。"""
    __tablename__ = "alert_rules"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, default=1, index=True)
    name = Column(String(80))
    scope = Column(String(30), default="all_watch")  # all_watch / group / stock / market
    target = Column(String(60), default="")          # 分组名或股票代码
    rule_type = Column(String(40))                   # pct_up / pct_down / price_above / price_below / vol_ratio / announcement / keyword_news
    threshold = Column(Float, default=0.0)
    keywords = Column(String(300), default="")
    level = Column(String(10), default="P2")         # P1 / P2 / P3
    channels = Column(String(60), default="feishu")  # feishu,email / feishu / email / web_only
    cooldown_min = Column(Integer, default=60)
    enabled = Column(Integer, default=1)
    last_triggered_at = Column(DateTime)


class NotificationLog(Base):
    """飞书机器人与邮件推送审计日志。"""
    __tablename__ = "notification_logs"
    id = Column(Integer, primary_key=True)
    ts = Column(DateTime, default=datetime.now, index=True)
    level = Column(String(10), default="P2")
    channel = Column(String(30))  # feishu / email / dnd_muted
    title = Column(String(200))
    content = Column(Text, default="")
    status = Column(String(20))   # sent / failed / muted
    error = Column(Text, default="")


# ==================== 第三期新增模型 ====================
class CalendarNote(Base):
    """个人自定义投研事件日历（产业大会、财报窗口、解禁/观察日备忘）。"""
    __tablename__ = "calendar_notes"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, default=1, index=True)
    event_date = Column(String(12), index=True)  # YYYY-MM-DD
    title = Column(String(200))
    category = Column(String(40), default="投研备忘")  # 宏观窗口 / 行业催化 / 个股跟踪 / 投研备忘
    code = Column(String(12), default="")
    level = Column(String(10), default="P2")
    note = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.now)


class ChatSession(Base):
    """投研 AI 自由问答会话。"""
    __tablename__ = "chat_sessions"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, default=1, index=True)
    title = Column(String(150), default="新投研对话")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, index=True)


class ChatMessage(Base):
    """投研 AI 自由问答消息记录。"""
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, index=True)
    role = Column(String(20))  # user / assistant
    content = Column(Text)
    model = Column(String(80), default="")
    context_refs = Column(JSON, default=list)  # 本轮自动挂载的数据源标签列表
    created_at = Column(DateTime, default=datetime.now, index=True)


class InvestmentThesis(Base):
    """个人投研逻辑假设与硬性证伪追踪账本（形成买方投研闭环记忆）。"""
    __tablename__ = "investment_theses"
    __table_args__ = (UniqueConstraint("user_id", "code"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, default=1, index=True)
    code = Column(String(12), index=True)
    name = Column(String(60), default="")
    stance = Column(String(20), default="看多跟踪")  # 底仓长持 / 波段看多 / 中性观察 / 谨慎回避
    core_thesis = Column(Text, default="")           # 核心看多/配置逻辑假设
    verify_signposts = Column(Text, default="")      # 待验证时间窗与先行指标（如：年报合同负债环比>10%）
    falsify_triggers = Column(Text, default="")      # 硬性基本面证伪条件（一旦触发承认看错）
    falsify_price = Column(Float, nullable=True)     # 定量风控/证伪观察价位（可选）
    target_price = Column(Float, nullable=True)      # 乐观目标兑现价位（可选）
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, index=True)


def init_db() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        if not s.execute(select(WatchGroup)).first():
            defaults = {
                "银行": [("601398", "工商银行"), ("600036", "招商银行"), ("601166", "兴业银行")],
                "长江电力/公用事业": [("600900", "长江电力")],
                "半导体链": [("002371", "北方华创"), ("688012", "中微公司"), ("688981", "中芯国际")],
                "短线题材": [],
            }
            for i, (g, items) in enumerate(defaults.items()):
                grp = WatchGroup(name=g, sort=i)
                s.add(grp)
                s.flush()
                for code, name in items:
                    s.add(WatchItem(group_id=grp.id, code=code, name=name))
            s.commit()

        if not s.execute(select(AlertRule)).first():
            preset_rules = [
                AlertRule(
                    name="自选股冲击涨停/大涨异动",
                    scope="all_watch",
                    rule_type="pct_up",
                    threshold=5.0,
                    level="P1",
                    channels="feishu,email",
                    cooldown_min=120,
                    enabled=1,
                ),
                AlertRule(
                    name="自选股急跌风控预警",
                    scope="all_watch",
                    rule_type="pct_down",
                    threshold=-4.0,
                    level="P1",
                    channels="feishu,email",
                    cooldown_min=120,
                    enabled=1,
                ),
                AlertRule(
                    name="自选股温和拉升关注",
                    scope="all_watch",
                    rule_type="pct_up",
                    threshold=3.0,
                    level="P2",
                    channels="feishu",
                    cooldown_min=120,
                    enabled=1,
                ),
                AlertRule(
                    name="自选股明显放量异动（量比≥2.5）",
                    scope="all_watch",
                    rule_type="vol_ratio",
                    threshold=2.5,
                    level="P3",
                    channels="feishu",
                    cooldown_min=180,
                    enabled=1,
                ),
                AlertRule(
                    name="自选股重大公告发布（业绩/分红/增减持/重组）",
                    scope="all_watch",
                    rule_type="announcement",
                    keywords="业绩,预增,分红,派息,回购,增持,减持,中标,重组,立案,问询",
                    level="P1",
                    channels="feishu,email",
                    cooldown_min=30,
                    enabled=1,
                ),
                AlertRule(
                    name="重点关注方向政策电报（银行/水电/半导体）",
                    scope="market",
                    rule_type="keyword_news",
                    keywords="央行,降准,降息,LPR,长江电力,水电,半导体,光刻,芯片,大基金,算力",
                    level="P2",
                    channels="feishu",
                    cooldown_min=30,
                    enabled=1,
                ),
            ]
            s.add_all(preset_rules)
            s.commit()


# ---------- settings helpers ----------
def get_setting(key: str, default: Any = None) -> Any:
    with SessionLocal() as s:
        row = s.get(Setting, key)
        if row is None or row.value is None:
            return default
        try:
            return json.loads(row.value)
        except Exception:
            return default


def set_setting(key: str, value: Any) -> None:
    with SessionLocal() as s:
        row = s.get(Setting, key)
        data = json.dumps(value, ensure_ascii=False)
        if row is None:
            s.add(Setting(key=key, value=data))
        else:
            row.value = data
        s.commit()
