"""业务数据库（SQLite，可切换 PostgreSQL）。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import (JSON, Column, DateTime, Float, Integer, String, Text,
                        UniqueConstraint, create_engine, event, inspect, select)
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import DATABASE_URL

connect_args = {"check_same_thread": False, "timeout": 30} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
        except Exception:
            try:
                cursor.execute("PRAGMA journal_mode=DELETE;")
            except Exception:
                pass
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        # Phase 1 读速与 WAL 调优：64MB 页缓存 + 内存临时表 + 512MB mmap + 64MB WAL 封顶
        cursor.execute("PRAGMA cache_size=-64000;")
        cursor.execute("PRAGMA temp_store=MEMORY;")
        cursor.execute("PRAGMA journal_size_limit=67108864;")
        try:
            cursor.execute("PRAGMA mmap_size=536870912;")
        except Exception:
            pass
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
    input_digest = Column(String(32))
    elapsed_ms = Column(Integer)
    first_delta_ms = Column(Integer)
    attempts = Column(Integer)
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


# ==================== 第四期新增：知行合一模拟盘 ====================
class SimAccount(Base):
    """公开模拟盘账户（知行合一实盘验证）。"""
    __tablename__ = "sim_accounts"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, default=1, index=True)
    name = Column(String(80), default="知行合一 · 公开模拟盘")
    philosophy = Column(Text, default="高股息红利打底 + 景气成长波段轮动，严格执行看错修正线")
    initial_cash = Column(Float, default=1000000.0)
    cash = Column(Float, default=1000000.0)
    benchmark_code = Column(String(12), default="000300")
    benchmark_start_nav = Column(Float, nullable=True)
    last_t1_refresh_date = Column(String(12), default="")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class SimPosition(Base):
    """模拟盘当前持仓（含 A 股 T+1 可用股数约束与逻辑备注）。"""
    __tablename__ = "sim_positions"
    __table_args__ = (UniqueConstraint("account_id", "code"),)
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, index=True)
    code = Column(String(12), index=True)
    name = Column(String(60), default="")
    shares = Column(Integer, default=0)
    available_shares = Column(Integer, default=0)
    avg_cost = Column(Float, default=0.0)
    thesis = Column(Text, default="")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class SimTrade(Base):
    """模拟盘交割单/调仓流水（每笔记录操作理由，形成闭环）。"""
    __tablename__ = "sim_trades"
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, index=True)
    trade_date = Column(String(12), index=True)
    executed_at = Column(DateTime, default=datetime.now, index=True)
    code = Column(String(12), index=True)
    name = Column(String(60), default="")
    side = Column(String(10))  # BUY / SELL
    price = Column(Float)
    shares = Column(Integer)
    amount = Column(Float)
    fee = Column(Float, default=0.0)
    realized_pnl = Column(Float, nullable=True)
    reason = Column(Text, default="")
    review_ref = Column(String(40), default="")


class SimNavHistory(Base):
    """模拟盘每日净值与沪深300基准对照曲线。"""
    __tablename__ = "sim_nav_history"
    __table_args__ = (UniqueConstraint("account_id", "nav_date"),)
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, index=True)
    nav_date = Column(String(12), index=True)
    total_assets = Column(Float)
    cash = Column(Float)
    market_value = Column(Float)
    nav = Column(Float)
    daily_pct = Column(Float, default=0.0)
    cum_pct = Column(Float, default=0.0)
    benchmark_pct = Column(Float, default=0.0)
    alpha_pct = Column(Float, default=0.0)
    position_pct = Column(Float, default=0.0)


class PeriodicFactSnapshot(Base):
    """周期战略研报版本化事实快照（app.db 独立存储，与手工/AI 研报正文解耦）。"""
    __tablename__ = "periodic_fact_snapshots"
    __table_args__ = (UniqueConstraint("granularity", "period_key", "fact_version"),)
    id = Column(Integer, primary_key=True)
    granularity = Column(String(20), index=True)     # weekly / monthly / annual
    period_key = Column(String(20), index=True)      # review_key_date e.g. 2026-12-11
    as_of_date = Column(String(20), index=True)      # review_end 实际截止日
    fact_version = Column(Integer, default=1)
    fact_hash = Column(String(64), index=True)
    schema_version = Column(String(16), default="v2")
    is_complete = Column(Integer, default=0)         # 1=已收盘且核心数据完整
    is_latest = Column(Integer, default=1, index=True)
    payload_json = Column(Text)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class IntradayTimeseries(Base):
    """盘中高频时序大块数据（行业分时快照序列、分时量能占比曲线等），与 settings 轻量配置表隔离。"""
    __tablename__ = "intraday_timeseries"
    __table_args__ = (UniqueConstraint("kind", "series_date"),)
    id = Column(Integer, primary_key=True)
    kind = Column(String(40), index=True)         # ths_ind_series / vol_curve
    series_date = Column(String(12), index=True)  # YYYY-MM-DD
    payload_json = Column(Text)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


# ==================== 主权暗房 2.0：市场光学实验室三核心表 ====================
class TimelineSlotFrame(Base):
    """每日四幕结构化特征向量表（支撑「冷血历史法官」相似日检索与四维撕裂指数追溯）。"""
    __tablename__ = "timeline_slot_frames"
    __table_args__ = (UniqueConstraint("trade_date", "slot"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(12), nullable=False, index=True)
    slot = Column(String(20), nullable=False, index=True)  # morning | midday | preclose | review
    sh_pct = Column(Float, nullable=True)
    sz_pct = Column(Float, nullable=True)
    cyb_pct = Column(Float, nullable=True)
    kc50_pct = Column(Float, nullable=True)
    bj_pct = Column(Float, nullable=True)                  # 北证50（沪深京全市场覆盖）
    median_pct = Column(Float, nullable=True)              # 沪深京全市场个股涨跌幅中位数
    up_count = Column(Integer, nullable=True)
    down_count = Column(Integer, nullable=True)
    est_turnover_yi = Column(Float, nullable=True)         # 预估/实际全天全市场成交额（亿元）
    turnover_delta_pct = Column(Float, nullable=True)      # 较昨日同期量能变化率%
    limit_up_count = Column(Integer, nullable=True)
    limit_down_count = Column(Integer, nullable=True)
    blast_rate = Column(Float, nullable=True)              # 炸板率（0~1）
    max_board_height = Column(Integer, nullable=True)      # 最高连板高度
    divergence_score = Column(Float, nullable=True)        # 四维撕裂指数（0~100）
    next_day_median_pct = Column(Float, nullable=True)     # 次日收盘后自动回填
    snapshot_hash = Column(String(80), default="")
    created_at = Column(String(32), default=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


class TimelineBetVerdict(Base):
    """盘前赌注与跨幕自动验真表（支撑「盘中因果胶片」自动盖章与罪魁锚定）。"""
    __tablename__ = "timeline_bets_and_verdicts"
    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(12), nullable=False, index=True)
    branch_code = Column(String(16), nullable=False)       # A | B | WATCH
    hypothesis_text = Column(Text, nullable=False)
    rule_expr = Column(String(240), default="")            # 可机审表达式
    verdict_slot = Column(String(20), nullable=True)
    verdict_status = Column(String(20), default="PENDING") # PENDING | HIT | FALSIFIED
    culprit_minute = Column(String(16), nullable=True)     # 证伪/杀跌同步分钟，如 "10:17"
    culprit_industries = Column(Text, nullable=True)       # JSON：同花顺一级行业 Δpct 前三
    created_at = Column(String(32), default=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


class HumanDeltaLedger(Base):
    """人类修正增量账本（支撑「穿越时间的自己」，绝不记录未修改的 AI 流水账）。"""
    __tablename__ = "human_delta_ledger"
    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(12), nullable=False, index=True)
    slot = Column(String(20), nullable=False, index=True)
    market_regime = Column(String(40), default="")         # 缩量阴跌 | 权重掩护 | 放量普涨 | 冰点博弈
    ai_stance = Column(String(24), default="neutral")      # optimistic | neutral | cautious
    human_stance = Column(String(24), default="neutral")
    stance_shifted = Column(Integer, default=0)
    redpen_note = Column(Text, default="")
    headline_diff_summary = Column(Text, default="")
    mood_capsule = Column(String(24), default="")          # calm | fomo | itchy | panic
    next_3d_return_pct = Column(Float, nullable=True)
    created_at = Column(String(32), default=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


# ==================== 统一研究底座 Phase 1 ====================
class ResearchSource(Base):
    """研究数据源登记表。数据源故障时保留状态，不允许静默换源。"""
    __tablename__ = "research_sources"
    __table_args__ = (UniqueConstraint("tenant_id", "source_key"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    source_key = Column(String(80), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    domain = Column(String(40), nullable=False, index=True)  # a_share / china_macro / us_macro / cross_asset / event
    source_kind = Column(String(30), default="official")  # official / database / media / social / internal
    priority = Column(Integer, default=1)
    base_url = Column(String(500), default="")
    credential_type = Column(String(40), default="none")  # none / api_key / cookie / login / local_file
    terms_status = Column(String(30), default="unknown")  # unknown / checked / restricted
    status = Column(String(20), default="active", index=True)  # active / paused / failed / retired
    config_json = Column(JSON, default=dict)
    last_success_at = Column(DateTime, nullable=True)
    last_error = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchDocument(Base):
    """原始资料登记。原始内容和文件哈希保留，后续事实只能引用这里的资料。"""
    __tablename__ = "research_documents"
    __table_args__ = (UniqueConstraint("tenant_id", "document_key"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    document_key = Column(String(160), nullable=False, index=True)
    source_id = Column(Integer, nullable=True, index=True)
    source_name = Column(String(160), default="")
    title = Column(String(500), default="")
    source_url = Column(String(1000), default="")
    request_params = Column(JSON, default=dict)
    published_at = Column(String(40), default="", index=True)
    effective_at = Column(String(40), default="", index=True)
    collected_at = Column(DateTime, default=datetime.now, index=True)
    raw_file_path = Column(String(1000), default="")
    raw_content = Column(Text, default="")
    file_hash = Column(String(128), default="", index=True)
    source_version = Column(String(80), default="")
    meta_json = Column(JSON, default=dict)
    status = Column(String(20), default="raw", index=True)  # raw / parsed / archived / invalid
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchFact(Base):
    """统一事实表。修订数据产生新 revision，旧事实保留。"""
    __tablename__ = "research_facts"
    __table_args__ = (UniqueConstraint("tenant_id", "fact_key", "revision"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    fact_key = Column(String(180), nullable=False, index=True)
    domain = Column(String(40), nullable=False, index=True)
    indicator = Column(String(160), nullable=False, index=True)
    entity = Column(String(160), default="", index=True)
    value_float = Column(Float, nullable=True)
    value_text = Column(Text, default="")
    unit = Column(String(60), default="")
    period = Column(String(40), default="", index=True)
    published_at = Column(String(40), default="", index=True)
    effective_at = Column(String(40), default="", index=True)
    collected_at = Column(DateTime, default=datetime.now, index=True)
    source_document_id = Column(Integer, nullable=True, index=True)
    revision = Column(Integer, default=1, index=True)
    status = Column(String(20), default="verified", index=True)  # raw / verified / derived / revised / invalid
    confidence = Column(Float, nullable=True)
    provenance_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchMetric(Base):
    """确定性计算结果。保存公式和输入事实，便于报告内解释数字来源。"""
    __tablename__ = "research_metrics"
    __table_args__ = (UniqueConstraint("tenant_id", "metric_key", "calculation_version"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    metric_key = Column(String(180), nullable=False, index=True)
    domain = Column(String(40), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    value_float = Column(Float, nullable=True)
    value_text = Column(Text, default="")
    unit = Column(String(60), default="")
    period = Column(String(40), default="", index=True)
    formula = Column(Text, default="")
    input_fact_ids = Column(JSON, default=list)
    calculation_version = Column(String(40), default="v1")
    status = Column(String(20), default="derived", index=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchEvent(Base):
    """政策、宏观数据发布、公告和风险事件。"""
    __tablename__ = "research_events"
    __table_args__ = (UniqueConstraint("tenant_id", "event_key"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    event_key = Column(String(180), nullable=False, index=True)
    event_type = Column(String(50), default="other", index=True)
    name = Column(String(300), nullable=False)
    published_at = Column(String(40), default="", index=True)
    effective_at = Column(String(40), default="", index=True)
    affected_assets = Column(JSON, default=list)
    source_document_ids = Column(JSON, default=list)
    raw_content = Column(Text, default="")
    market_reaction = Column(JSON, default=dict)
    follow_up_status = Column(String(30), default="pending", index=True)
    status = Column(String(20), default="verified", index=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchSnapshot(Base):
    """报告使用的事实快照。封账后禁止修改事实集合。"""
    __tablename__ = "research_snapshots"
    __table_args__ = (UniqueConstraint("tenant_id", "snapshot_key"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    snapshot_key = Column(String(180), nullable=False, index=True)
    name = Column(String(200), default="")
    domain = Column(String(40), default="all", index=True)
    as_of_time = Column(String(40), nullable=False, index=True)
    fact_ids = Column(JSON, default=list)
    metric_ids = Column(JSON, default=list)
    event_ids = Column(JSON, default=list)
    source_hash = Column(String(128), default="", index=True)
    schema_version = Column(String(40), default="v1")
    is_sealed = Column(Integer, default=0, index=True)
    status = Column(String(20), default="draft", index=True)  # draft / sealed / superseded / invalid
    supersedes_id = Column(Integer, nullable=True, index=True)
    sealed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchTask(Base):
    """研究任务单。报告生成必须先有任务单和截止时间。"""
    __tablename__ = "research_tasks"
    __table_args__ = (UniqueConstraint("tenant_id", "task_key"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    task_key = Column(String(180), nullable=False, index=True)
    report_type = Column(String(40), nullable=False, index=True)
    period_start = Column(String(40), default="", index=True)
    period_end = Column(String(40), default="", index=True)
    as_of_time = Column(String(40), nullable=False, index=True)
    scope = Column(JSON, default=list)
    core_question = Column(Text, default="")
    allowed_source_keys = Column(JSON, default=list)
    snapshot_id = Column(Integer, nullable=True, index=True)
    status = Column(String(20), default="draft", index=True)  # draft / collecting / analyzing / reviewing / approved / published / blocked
    review_status = Column(String(20), default="pending", index=True)  # pending / passed / rejected
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchClaim(Base):
    """研究判断和假设。事实、解释和可证伪条件分开保存。"""
    __tablename__ = "research_claims"
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(Integer, nullable=False, index=True)
    claim_text = Column(Text, nullable=False)
    claim_type = Column(String(30), default="hypothesis", index=True)
    support_conditions = Column(JSON, default=list)
    falsification_conditions = Column(JSON, default=list)
    fact_ids = Column(JSON, default=list)
    event_ids = Column(JSON, default=list)
    status = Column(String(20), default="draft", index=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchReportVersion(Base):
    """新研究底座的报告版本。旧 reports 表继续兼容现有页面。"""
    __tablename__ = "research_report_versions"
    __table_args__ = (UniqueConstraint("tenant_id", "task_id", "version"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    task_id = Column(Integer, nullable=False, index=True)
    version = Column(Integer, default=1)
    snapshot_id = Column(Integer, nullable=True, index=True)
    output_format = Column(String(30), default="internal", index=True)  # internal / client / wechat / markdown / word / pdf
    content_json = Column(JSON, default=dict)
    content_text = Column(Text, default="")
    ai_model = Column(String(120), default="")
    reviewer = Column(String(120), default="")
    review_notes = Column(Text, default="")
    status = Column(String(20), default="draft", index=True)  # draft / reviewing / approved / published / archived
    approved_at = Column(DateTime, nullable=True)
    published_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ResearchEvidenceLink(Base):
    """报告、观点和事实之间的证据关系。"""
    __tablename__ = "research_evidence_links"
    __table_args__ = (UniqueConstraint("tenant_id", "report_version_id", "claim_id", "evidence_type", "evidence_id"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    task_id = Column(Integer, nullable=True, index=True)
    report_version_id = Column(Integer, nullable=True, index=True)
    claim_id = Column(Integer, nullable=True, index=True)
    evidence_type = Column(String(30), nullable=False, index=True)  # fact / metric / event / document
    evidence_id = Column(Integer, nullable=False, index=True)
    locator = Column(JSON, default=dict)
    note = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.now)


class ResearchAIRun(Base):
    """AI 运行审计。保留任务、快照和路由信息，不保存密钥。"""
    __tablename__ = "research_ai_runs"
    tenant_id = Column(String(64), default="default", index=True)
    user_id = Column(Integer, default=1, index=True)
    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(Integer, nullable=True, index=True)
    snapshot_id = Column(Integer, nullable=True, index=True)
    scene = Column(String(80), default="", index=True)
    provider = Column(String(80), default="")
    model = Column(String(120), default="")
    prompt_version = Column(String(60), default="")
    input_digest = Column(String(128), default="", index=True)
    output_digest = Column(String(128), default="")
    route_policy = Column(String(120), default="")
    fallback_status = Column(String(40), default="none")
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    cost_cny = Column(Float, default=0.0)
    status = Column(String(20), default="running", index=True)  # running / success / failed / blocked
    error = Column(Text, default="")
    started_at = Column(DateTime, default=datetime.now, index=True)
    finished_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


def init_db() -> None:
    Base.metadata.create_all(engine)
    # 旧审计记录保留 NULL，避免把未测量的延迟计为零。
    with engine.begin() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        existing = {col["name"] for col in inspect(conn).get_columns("ai_usage")}
        for name in ("input_digest", "elapsed_ms", "first_delta_ms", "attempts"):
            if name not in existing:
                sql_type = AIUsage.__table__.c[name].type.compile(dialect=conn.dialect)
                conn.exec_driver_sql(f"ALTER TABLE ai_usage ADD COLUMN {name} {sql_type}")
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
    try:
        # Phase 1 研究底座只登记官方来源计划，不启用任何新外网适配器。
        from .services.research_base_service import seed_default_source_registry

        seed_default_source_registry()
    except Exception:
        # 旧版本数据库或独立离线脚本不应因来源目录登记失败而阻塞原有启动流程。
        pass
    migrate_settings_timeseries_blobs()


# ---------- settings helpers (thread-safe hot memory cache + write-through) ----------
_SETTINGS_MISSING = object()
_SETTINGS_CACHE_TTL_SEC = 60.0
_settings_cache_lock = __import__("threading").RLock()
_settings_cache: dict[str, tuple[float, Any]] = {}


def invalidate_settings_cache(key: str | None = None) -> None:
    """清除 settings 进程内热缓存（单键或全量）。"""
    with _settings_cache_lock:
        if key is None:
            _settings_cache.clear()
        else:
            from .tenant import scoped_setting_key
            _settings_cache.pop(scoped_setting_key(key), None)
            _settings_cache.pop(key, None)


def _clone_setting_value(val: Any) -> Any:
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    return __import__("copy").deepcopy(val)


def get_setting(key: str, default: Any = None) -> Any:
    from .tenant import scoped_setting_key

    eff_key = scoped_setting_key(key)
    now = __import__("time").monotonic()
    with _settings_cache_lock:
        hit = _settings_cache.get(eff_key)
        if hit is not None and hit[0] > now:
            cached_val = hit[1]
            return default if cached_val is _SETTINGS_MISSING else _clone_setting_value(cached_val)

    with SessionLocal() as s:
        row = s.get(Setting, eff_key)
        if row is None or row.value is None:
            with _settings_cache_lock:
                _settings_cache[eff_key] = (now + _SETTINGS_CACHE_TTL_SEC, _SETTINGS_MISSING)
            return default
        try:
            parsed = json.loads(row.value)
        except Exception:
            return default
        with _settings_cache_lock:
            _settings_cache[eff_key] = (now + _SETTINGS_CACHE_TTL_SEC, _clone_setting_value(parsed))
        return parsed


def set_setting(key: str, value: Any) -> None:
    from .tenant import scoped_setting_key

    eff_key = scoped_setting_key(key)
    with SessionLocal() as s:
        row = s.get(Setting, eff_key)
        data = json.dumps(value, ensure_ascii=False)
        if row is None:
            s.add(Setting(key=eff_key, value=data))
        else:
            row.value = data
        s.commit()
    with _settings_cache_lock:
        _settings_cache[eff_key] = (__import__("time").monotonic() + _SETTINGS_CACHE_TTL_SEC, _clone_setting_value(value))


def delete_setting(key: str) -> bool:
    from .tenant import scoped_setting_key

    eff_key = scoped_setting_key(key)
    with SessionLocal() as s:
        row = s.get(Setting, eff_key)
        if row is None:
            with _settings_cache_lock:
                _settings_cache.pop(eff_key, None)
            return False
        s.delete(row)
        s.commit()
    with _settings_cache_lock:
        _settings_cache.pop(eff_key, None)
    return True


# ---------- intraday_timeseries helpers (isolate large blobs from settings) ----------
def get_intraday_timeseries(kind: str, series_date: str, default: Any = None) -> Any:
    with SessionLocal() as s:
        row = s.execute(
            select(IntradayTimeseries).where(
                IntradayTimeseries.kind == kind,
                IntradayTimeseries.series_date == series_date,
            )
        ).scalar_one_or_none()
        if row is None or not row.payload_json:
            return default
        try:
            return json.loads(row.payload_json)
        except Exception:
            return default


def list_intraday_timeseries(kind: str, limit_days: int = 6) -> dict[str, Any]:
    with SessionLocal() as s:
        rows = s.execute(
            select(IntradayTimeseries)
            .where(IntradayTimeseries.kind == kind)
            .order_by(IntradayTimeseries.series_date.desc())
            .limit(max(1, int(limit_days)))
        ).scalars().all()
    out: dict[str, Any] = {}
    for r in reversed(rows):
        if not r.payload_json:
            continue
        try:
            out[str(r.series_date)] = json.loads(r.payload_json)
        except Exception:
            continue
    return out


def set_intraday_timeseries(kind: str, series_date: str, value: Any) -> None:
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    now = datetime.now()
    with SessionLocal() as s:
        row = s.execute(
            select(IntradayTimeseries).where(
                IntradayTimeseries.kind == kind,
                IntradayTimeseries.series_date == series_date,
            )
        ).scalar_one_or_none()
        if row is None:
            s.add(IntradayTimeseries(kind=kind, series_date=series_date, payload_json=data, updated_at=now))
        else:
            row.payload_json = data
            row.updated_at = now
        s.commit()


def prune_intraday_timeseries(kind: str, keep_days: int = 5) -> int:
    keep = max(1, int(keep_days))
    with SessionLocal() as s:
        rows = s.execute(
            select(IntradayTimeseries)
            .where(IntradayTimeseries.kind == kind)
            .order_by(IntradayTimeseries.series_date.asc())
        ).scalars().all()
        if len(rows) <= keep:
            return 0
        removed = 0
        for old_row in rows[:-keep]:
            s.delete(old_row)
            removed += 1
        s.commit()
        return removed


def migrate_settings_timeseries_blobs() -> dict[str, int]:
    """一次性将 settings 表中的大块盘中时序 JSON 迁移至 intraday_timeseries 表并清理原键。"""
    migrated = {"ths_ind_series": 0, "vol_curve": 0, "deleted_settings": 0}
    try:
        with SessionLocal() as s:
            ths_rows = s.execute(
                select(Setting).where(Setting.key.like("intraday_ths_ind_series_v1:%"))
            ).scalars().all()
            deleted_keys: list[str] = []
            for r in ths_rows:
                date_part = str(r.key).split(":", 1)[1][:10]
                if date_part and r.value:
                    exists = s.execute(
                        select(IntradayTimeseries.id).where(
                            IntradayTimeseries.kind == "ths_ind_series",
                            IntradayTimeseries.series_date == date_part,
                        )
                    ).scalar_one_or_none()
                    if exists is None:
                        s.add(IntradayTimeseries(
                            kind="ths_ind_series",
                            series_date=date_part,
                            payload_json=r.value,
                            updated_at=r.updated_at or datetime.now(),
                        ))
                        migrated["ths_ind_series"] += 1
                deleted_keys.append(str(r.key))
                s.delete(r)

            vol_row = s.get(Setting, "intraday_vol_curves")
            if vol_row is not None:
                if vol_row.value:
                    try:
                        vol_map = json.loads(vol_row.value)
                    except Exception:
                        vol_map = {}
                    if isinstance(vol_map, dict):
                        for d_key, cmap in vol_map.items():
                            d_str = str(d_key)[:10]
                            if not d_str or not isinstance(cmap, dict):
                                continue
                            exists = s.execute(
                                select(IntradayTimeseries.id).where(
                                    IntradayTimeseries.kind == "vol_curve",
                                    IntradayTimeseries.series_date == d_str,
                                )
                            ).scalar_one_or_none()
                            if exists is None:
                                s.add(IntradayTimeseries(
                                    kind="vol_curve",
                                    series_date=d_str,
                                    payload_json=json.dumps(cmap, ensure_ascii=False, separators=(",", ":")),
                                    updated_at=vol_row.updated_at or datetime.now(),
                                ))
                                migrated["vol_curve"] += 1
                deleted_keys.append("intraday_vol_curves")
                s.delete(vol_row)

            if deleted_keys:
                s.commit()
                migrated["deleted_settings"] = len(deleted_keys)
                for k in deleted_keys:
                    invalidate_settings_cache(k)
    except Exception:
        pass
    return migrated
