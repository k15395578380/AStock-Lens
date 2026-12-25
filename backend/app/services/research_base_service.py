"""统一研究底座 Phase 1。

这个服务只负责研究数据层的登记、版本和状态管理，不调用外部数据源，也不调用模型。
现有早报、盘中、盘后和周期研报继续使用旧服务。新表通过本服务逐步接入，避免一次性迁移破坏旧功能。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import func, select

from ..db import (
    ResearchAIRun,
    ResearchClaim,
    ResearchDocument,
    ResearchEvidenceLink,
    ResearchEvent,
    ResearchFact,
    ResearchMetric,
    ResearchReportVersion,
    ResearchSnapshot,
    ResearchSource,
    ResearchTask,
    SessionLocal,
)
from ..tenant import get_tenant_id, get_user_id


DOMAINS = {"a_share", "china_macro", "us_macro", "cross_asset", "event", "company", "industry", "other"}
SOURCE_KINDS = {"official", "database", "media", "social", "internal"}
FACT_STATUSES = {"raw", "verified", "derived", "revised", "invalid"}
TASK_STATUSES = {"draft", "collecting", "analyzing", "reviewing", "approved", "published", "blocked"}
REPORT_STATUSES = {"draft", "reviewing", "approved", "published", "archived"}

DEFAULT_SOURCE_REGISTRY = (
    ("cn_nbs", "国家统计局", "china_macro"),
    ("cn_pbc", "中国人民银行", "china_macro"),
    ("cn_safe", "国家外汇管理局", "china_macro"),
    ("cn_customs", "海关总署", "china_macro"),
    ("cn_sse", "上海证券交易所", "a_share"),
    ("cn_szse", "深圳证券交易所", "a_share"),
    ("cn_bse", "北京证券交易所", "a_share"),
    ("cn_cninfo", "巨潮资讯", "a_share"),
    ("us_fed", "美联储", "us_macro"),
    ("us_bls", "美国劳工统计局 BLS", "us_macro"),
    ("us_bea", "美国经济分析局 BEA", "us_macro"),
    ("us_treasury", "美国财政部", "us_macro"),
    ("us_fred", "FRED", "us_macro"),
    ("us_alfred", "ALFRED", "us_macro"),
    ("futures_cffex", "中国金融期货交易所", "cross_asset"),
    ("futures_shfe", "上海期货交易所", "cross_asset"),
    ("futures_dce", "大连商品交易所", "cross_asset"),
    ("futures_czce", "郑州商品交易所", "cross_asset"),
)
REPORT_TYPES = {"morning", "midday", "evening", "weekly", "monthly", "annual", "policy", "industry", "stock", "event", "custom"}


class ResearchValidationError(ValueError):
    """研究底座输入或状态不满足约束。"""


def _scope() -> tuple[str, int]:
    return get_tenant_id(), get_user_id()


def _now() -> datetime:
    return datetime.now()


def _clean_text(value: Any, field: str, *, required: bool = False, max_len: int = 10000) -> str:
    result = str(value or "").strip()
    if required and not result:
        raise ResearchValidationError(f"缺少{field}")
    if len(result) > max_len:
        raise ResearchValidationError(f"{field}超过长度限制")
    return result


def _list_value(value: Any, field: str, *, max_items: int = 500) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception as exc:
            raise ResearchValidationError(f"{field}必须是数组") from exc
    if not isinstance(value, list):
        raise ResearchValidationError(f"{field}必须是数组")
    if len(value) > max_items:
        raise ResearchValidationError(f"{field}数量超过限制")
    return value


def _json_value(value: Any, field: str, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception as exc:
            raise ResearchValidationError(f"{field}必须是合法 JSON") from exc
    return value


def _iso(value: Any, field: str, *, required: bool = False) -> str:
    text = _clean_text(value, field, required=required, max_len=40)
    return text


def _parse_time(value: str) -> datetime | None:
    text = str(value or "").strip().replace("Z", "+00:00")
    if not text:
        return None
    try:
        if len(text) == 10:
            return datetime.fromisoformat(text)
        return datetime.fromisoformat(text).replace(tzinfo=None)
    except ValueError:
        return None


def _is_after(left: str, right: str) -> bool:
    a, b = _parse_time(left), _parse_time(right)
    return bool(a and b and a > b)


def _row_dict(row: Any, *, exclude: Iterable[str] = ()) -> dict[str, Any]:
    excluded = set(exclude)
    result: dict[str, Any] = {}
    for column in row.__table__.columns:
        if column.name in excluded:
            continue
        value = getattr(row, column.name)
        if isinstance(value, datetime):
            value = value.isoformat(sep=" ", timespec="seconds")
        result[column.name] = value
    return result


def _scoped_select(model: Any):
    tenant_id, _ = _scope()
    return select(model).where(model.tenant_id == tenant_id)


def _get_scoped(session: Any, model: Any, row_id: int) -> Any:
    tenant_id, _ = _scope()
    row = session.execute(select(model).where(model.id == int(row_id), model.tenant_id == tenant_id)).scalar_one_or_none()
    if row is None:
        raise ResearchValidationError(f"找不到 {model.__tablename__} id={row_id}")
    return row


def _validate_domain(value: Any) -> str:
    domain = _clean_text(value, "domain", required=True, max_len=40)
    if domain not in DOMAINS:
        raise ResearchValidationError(f"不支持的研究领域：{domain}")
    return domain


def _validate_ids(session: Any, model: Any, ids: list[Any], field: str) -> list[int]:
    result: list[int] = []
    for raw in ids:
        try:
            row_id = int(raw)
        except Exception as exc:
            raise ResearchValidationError(f"{field}包含无效 id") from exc
        _get_scoped(session, model, row_id)
        if row_id not in result:
            result.append(row_id)
    return result


def _int_list(value: Any, field: str, *, max_items: int = 500) -> list[int]:
    raw = _list_value(value, field, max_items=max_items)
    result: list[int] = []
    for item in raw:
        try:
            result.append(int(item))
        except Exception as exc:
            raise ResearchValidationError(f"{field}包含无效 id") from exc
    return result


def _float_value(value: Any, field: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except Exception as exc:
        raise ResearchValidationError(f"{field}必须是数字") from exc


def _canonical_hash(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


# ---------- 数据源 ----------
def seed_default_source_registry() -> int:
    """登记计划中的官方来源，保持 planned 状态，不代表已接通或已核对授权。"""
    tenant_id, user_id = _scope()
    inserted = 0
    with SessionLocal() as session:
        for source_key, name, domain in DEFAULT_SOURCE_REGISTRY:
            existing = session.execute(
                select(ResearchSource).where(
                    ResearchSource.tenant_id == tenant_id,
                    ResearchSource.source_key == source_key,
                )
            ).scalar_one_or_none()
            if existing:
                continue
            session.add(
                ResearchSource(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    source_key=source_key,
                    name=name,
                    domain=domain,
                    source_kind="official",
                    priority=1,
                    credential_type="unknown",
                    terms_status="unknown",
                    status="planned",
                    config_json={"adapter": "not_connected", "network": False},
                )
            )
            inserted += 1
        session.commit()
    return inserted


def register_source(payload: dict[str, Any]) -> dict[str, Any]:
    source_key = _clean_text(payload.get("source_key"), "source_key", required=True, max_len=80)
    name = _clean_text(payload.get("name"), "数据源名称", required=True, max_len=160)
    domain = _validate_domain(payload.get("domain"))
    source_kind = _clean_text(payload.get("source_kind") or "official", "source_kind", max_len=30)
    if source_kind not in SOURCE_KINDS:
        raise ResearchValidationError(f"不支持的数据源类型：{source_kind}")
    source_status = _clean_text(payload.get("status") or "active", "status", max_len=20)
    if source_status not in {"planned", "active", "paused", "failed", "retired"}:
        raise ResearchValidationError(f"无效的数据源状态：{source_status}")
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        existing = session.execute(
            select(ResearchSource).where(ResearchSource.tenant_id == tenant_id, ResearchSource.source_key == source_key)
        ).scalar_one_or_none()
        if existing:
            for key in ("name", "domain", "source_kind", "priority", "base_url", "credential_type", "terms_status", "config_json", "status"):
                if key in payload:
                    setattr(existing, key, payload[key])
            existing.updated_at = _now()
            session.commit()
            session.refresh(existing)
            return _row_dict(existing)
        row = ResearchSource(
            tenant_id=tenant_id,
            user_id=user_id,
            source_key=source_key,
            name=name,
            domain=domain,
            source_kind=source_kind,
            priority=int(payload.get("priority", 1) or 1),
            base_url=_clean_text(payload.get("base_url"), "base_url", max_len=500),
            credential_type=_clean_text(payload.get("credential_type") or "none", "credential_type", max_len=40),
            terms_status=_clean_text(payload.get("terms_status") or "unknown", "terms_status", max_len=30),
            status=source_status,
            config_json=_json_value(payload.get("config_json"), "config_json", {}),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def list_sources(*, domain: str | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        stmt = _scoped_select(ResearchSource).order_by(ResearchSource.priority.asc(), ResearchSource.name.asc()).limit(max(1, min(int(limit), 500)))
        if domain:
            stmt = stmt.where(ResearchSource.domain == domain)
        if status:
            stmt = stmt.where(ResearchSource.status == status)
        return [_row_dict(row) for row in session.execute(stmt).scalars().all()]


def get_source(source_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        return _row_dict(_get_scoped(session, ResearchSource, source_id))


def update_source_status(source_id: int, *, status: str, error: str = "", success_at: datetime | None = None) -> dict[str, Any]:
    if status not in {"planned", "active", "paused", "failed", "retired"}:
        raise ResearchValidationError("无效的数据源状态")
    with SessionLocal() as session:
        row = _get_scoped(session, ResearchSource, source_id)
        row.status = status
        row.last_error = _clean_text(error, "错误信息", max_len=2000)
        if success_at:
            row.last_success_at = success_at
        row.updated_at = _now()
        session.commit()
        session.refresh(row)
        return _row_dict(row)


# ---------- 原始资料 ----------
def save_document(payload: dict[str, Any]) -> dict[str, Any]:
    document_key = _clean_text(payload.get("document_key"), "document_key", required=True, max_len=160)
    source_name = _clean_text(payload.get("source_name"), "source_name", max_len=160)
    title = _clean_text(payload.get("title"), "标题", max_len=500)
    raw_content = _clean_text(payload.get("raw_content"), "原始内容", max_len=2_000_000)
    file_hash = _clean_text(payload.get("file_hash"), "file_hash", max_len=128)
    if not file_hash and raw_content:
        file_hash = _canonical_hash(raw_content)
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        existing = session.execute(
            select(ResearchDocument).where(ResearchDocument.tenant_id == tenant_id, ResearchDocument.document_key == document_key)
        ).scalar_one_or_none()
        if existing:
            if existing.file_hash and file_hash and existing.file_hash != file_hash:
                raise ResearchValidationError("document_key 已存在但文件哈希不同，请使用新的 document_key 保存修订资料")
            return _row_dict(existing)
        source_id = payload.get("source_id")
        if source_id is not None:
            _get_scoped(session, ResearchSource, int(source_id))
        row = ResearchDocument(
            tenant_id=tenant_id,
            user_id=user_id,
            document_key=document_key,
            source_id=int(source_id) if source_id is not None else None,
            source_name=source_name,
            title=title,
            source_url=_clean_text(payload.get("source_url"), "source_url", max_len=1000),
            request_params=_json_value(payload.get("request_params"), "request_params", {}),
            published_at=_iso(payload.get("published_at"), "published_at"),
            effective_at=_iso(payload.get("effective_at"), "effective_at"),
            raw_file_path=_clean_text(payload.get("raw_file_path"), "raw_file_path", max_len=1000),
            raw_content=raw_content,
            file_hash=file_hash,
            source_version=_clean_text(payload.get("source_version"), "source_version", max_len=80),
            meta_json=_json_value(payload.get("meta_json"), "meta_json", {}),
            status=_clean_text(payload.get("status") or "raw", "status", max_len=20),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def list_documents(*, source_id: int | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        stmt = _scoped_select(ResearchDocument).order_by(ResearchDocument.collected_at.desc()).limit(max(1, min(int(limit), 500)))
        if source_id is not None:
            stmt = stmt.where(ResearchDocument.source_id == int(source_id))
        if status:
            stmt = stmt.where(ResearchDocument.status == status)
        rows = session.execute(stmt).scalars().all()
        result = []
        for row in rows:
            item = _row_dict(row)
            item["raw_content"] = item.get("raw_content", "")[:500]
            result.append(item)
        return result


def get_document(document_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        return _row_dict(_get_scoped(session, ResearchDocument, document_id))


# ---------- 事实、指标和事件 ----------
def record_fact(payload: dict[str, Any]) -> dict[str, Any]:
    fact_key = _clean_text(payload.get("fact_key"), "fact_key", required=True, max_len=180)
    domain = _validate_domain(payload.get("domain"))
    indicator = _clean_text(payload.get("indicator"), "indicator", required=True, max_len=160)
    status = _clean_text(payload.get("status") or "raw", "status", max_len=20)
    if status not in FACT_STATUSES:
        raise ResearchValidationError(f"无效的事实状态：{status}")
    value_float = payload.get("value_float")
    if value_float is not None:
        try:
            value_float = float(value_float)
        except Exception as exc:
            raise ResearchValidationError("value_float 必须是数字") from exc
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        source_document_id = payload.get("source_document_id")
        if source_document_id is not None:
            _get_scoped(session, ResearchDocument, int(source_document_id))
        revision = payload.get("revision")
        if revision is None:
            max_revision = session.execute(
                select(func.max(ResearchFact.revision)).where(
                    ResearchFact.tenant_id == tenant_id,
                    ResearchFact.fact_key == fact_key,
                )
            ).scalar()
            revision = int(max_revision or 0) + 1
        revision = int(revision)
        duplicate = session.execute(
            select(ResearchFact).where(
                ResearchFact.tenant_id == tenant_id,
                ResearchFact.fact_key == fact_key,
                ResearchFact.revision == revision,
            )
        ).scalar_one_or_none()
        if duplicate:
            return _row_dict(duplicate)
        row = ResearchFact(
            tenant_id=tenant_id,
            user_id=user_id,
            fact_key=fact_key,
            domain=domain,
            indicator=indicator,
            entity=_clean_text(payload.get("entity"), "entity", max_len=160),
            value_float=value_float,
            value_text=_clean_text(payload.get("value_text"), "value_text", max_len=10000),
            unit=_clean_text(payload.get("unit"), "unit", max_len=60),
            period=_iso(payload.get("period"), "period"),
            published_at=_iso(payload.get("published_at"), "published_at"),
            effective_at=_iso(payload.get("effective_at"), "effective_at"),
            source_document_id=int(source_document_id) if source_document_id is not None else None,
            revision=revision,
            status=status,
            confidence=_float_value(payload.get("confidence"), "confidence"),
            provenance_json=_json_value(payload.get("provenance_json"), "provenance_json", {}),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def list_facts(*, domain: str | None = None, indicator: str | None = None, fact_key: str | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        stmt = _scoped_select(ResearchFact).order_by(ResearchFact.effective_at.desc(), ResearchFact.id.desc()).limit(max(1, min(int(limit), 1000)))
        if domain:
            stmt = stmt.where(ResearchFact.domain == domain)
        if indicator:
            stmt = stmt.where(ResearchFact.indicator == indicator)
        if fact_key:
            stmt = stmt.where(ResearchFact.fact_key == fact_key)
        if status:
            stmt = stmt.where(ResearchFact.status == status)
        return [_row_dict(row) for row in session.execute(stmt).scalars().all()]


def get_fact(fact_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        return _row_dict(_get_scoped(session, ResearchFact, fact_id))


def record_metric(payload: dict[str, Any]) -> dict[str, Any]:
    metric_key = _clean_text(payload.get("metric_key"), "metric_key", required=True, max_len=180)
    domain = _validate_domain(payload.get("domain"))
    name = _clean_text(payload.get("name"), "指标名称", required=True, max_len=160)
    tenant_id, user_id = _scope()
    version = _clean_text(payload.get("calculation_version") or "v1", "calculation_version", max_len=40)
    with SessionLocal() as session:
        ids = _validate_ids(session, ResearchFact, _list_value(payload.get("input_fact_ids"), "input_fact_ids"), "input_fact_ids")
        existing = session.execute(
            select(ResearchMetric).where(
                ResearchMetric.tenant_id == tenant_id,
                ResearchMetric.metric_key == metric_key,
                ResearchMetric.calculation_version == version,
            )
        ).scalar_one_or_none()
        if existing:
            return _row_dict(existing)
        row = ResearchMetric(
            tenant_id=tenant_id,
            user_id=user_id,
            metric_key=metric_key,
            domain=domain,
            name=name,
            value_float=_float_value(payload.get("value_float"), "value_float"),
            value_text=_clean_text(payload.get("value_text"), "value_text", max_len=10000),
            unit=_clean_text(payload.get("unit"), "unit", max_len=60),
            period=_iso(payload.get("period"), "period"),
            formula=_clean_text(payload.get("formula"), "formula", max_len=5000),
            input_fact_ids=ids,
            calculation_version=version,
            status="derived",
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def record_event(payload: dict[str, Any]) -> dict[str, Any]:
    event_key = _clean_text(payload.get("event_key"), "event_key", required=True, max_len=180)
    name = _clean_text(payload.get("name"), "事件名称", required=True, max_len=300)
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        existing = session.execute(
            select(ResearchEvent).where(ResearchEvent.tenant_id == tenant_id, ResearchEvent.event_key == event_key)
        ).scalar_one_or_none()
        if existing:
            return _row_dict(existing)
        document_ids = _validate_ids(session, ResearchDocument, _list_value(payload.get("source_document_ids"), "source_document_ids"), "source_document_ids")
        row = ResearchEvent(
            tenant_id=tenant_id,
            user_id=user_id,
            event_key=event_key,
            event_type=_clean_text(payload.get("event_type") or "other", "event_type", max_len=50),
            name=name,
            published_at=_iso(payload.get("published_at"), "published_at"),
            effective_at=_iso(payload.get("effective_at"), "effective_at"),
            affected_assets=_list_value(payload.get("affected_assets"), "affected_assets"),
            source_document_ids=document_ids,
            raw_content=_clean_text(payload.get("raw_content"), "raw_content", max_len=200000),
            market_reaction=_json_value(payload.get("market_reaction"), "market_reaction", {}),
            follow_up_status=_clean_text(payload.get("follow_up_status") or "pending", "follow_up_status", max_len=30),
            status=_clean_text(payload.get("status") or "verified", "status", max_len=20),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def list_events(*, event_type: str | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        stmt = _scoped_select(ResearchEvent).order_by(ResearchEvent.effective_at.desc(), ResearchEvent.id.desc()).limit(max(1, min(int(limit), 500)))
        if event_type:
            stmt = stmt.where(ResearchEvent.event_type == event_type)
        if status:
            stmt = stmt.where(ResearchEvent.status == status)
        return [_row_dict(row) for row in session.execute(stmt).scalars().all()]


def get_event(event_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        return _row_dict(_get_scoped(session, ResearchEvent, event_id))


# ---------- 快照 ----------
def _snapshot_payload(session: Any, fact_ids: list[int], metric_ids: list[int], event_ids: list[int], as_of_time: str) -> dict[str, Any]:
    facts = [_get_scoped(session, ResearchFact, row_id) for row_id in fact_ids]
    metrics = [_get_scoped(session, ResearchMetric, row_id) for row_id in metric_ids]
    events = [_get_scoped(session, ResearchEvent, row_id) for row_id in event_ids]
    for fact in facts:
        if fact.published_at and _is_after(fact.published_at, as_of_time):
            raise ResearchValidationError(f"事实 {fact.fact_key} 的发布时间晚于数据截止时间")
    for event in events:
        if event.published_at and _is_after(event.published_at, as_of_time):
            raise ResearchValidationError(f"事件 {event.event_key} 的发布时间晚于数据截止时间")
    return {
        "as_of_time": as_of_time,
        "facts": [
            {"id": row.id, "key": row.fact_key, "revision": row.revision, "value_float": row.value_float, "value_text": row.value_text, "unit": row.unit, "status": row.status}
            for row in facts
        ],
        "metrics": [
            {"id": row.id, "key": row.metric_key, "version": row.calculation_version, "value_float": row.value_float, "value_text": row.value_text, "unit": row.unit}
            for row in metrics
        ],
        "events": [{"id": row.id, "key": row.event_key, "status": row.status} for row in events],
    }


def create_snapshot(payload: dict[str, Any], *, seal: bool = False) -> dict[str, Any]:
    as_of_time = _iso(payload.get("as_of_time"), "as_of_time", required=True)
    fact_ids = _int_list(payload.get("fact_ids"), "fact_ids", max_items=100_000)
    metric_ids = _int_list(payload.get("metric_ids"), "metric_ids", max_items=100_000)
    event_ids = _int_list(payload.get("event_ids"), "event_ids", max_items=100_000)
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        fact_ids = _validate_ids(session, ResearchFact, fact_ids, "fact_ids")
        metric_ids = _validate_ids(session, ResearchMetric, metric_ids, "metric_ids")
        event_ids = _validate_ids(session, ResearchEvent, event_ids, "event_ids")
        snapshot_payload = _snapshot_payload(session, fact_ids, metric_ids, event_ids, as_of_time)
        source_hash = _canonical_hash(snapshot_payload)
        snapshot_key = _clean_text(payload.get("snapshot_key") or f"snapshot:{as_of_time}:{source_hash[:24]}", "snapshot_key", required=True, max_len=180)
        existing = session.execute(
            select(ResearchSnapshot).where(ResearchSnapshot.tenant_id == tenant_id, ResearchSnapshot.snapshot_key == snapshot_key)
        ).scalar_one_or_none()
        if existing:
            return _row_dict(existing)
        if seal:
            bad_facts = [row["key"] for row in snapshot_payload["facts"] if row["status"] not in {"verified", "derived"}]
            if bad_facts:
                raise ResearchValidationError(f"以下事实尚未通过核实，不能封账：{', '.join(bad_facts[:8])}")
        row = ResearchSnapshot(
            tenant_id=tenant_id,
            user_id=user_id,
            snapshot_key=snapshot_key,
            name=_clean_text(payload.get("name"), "快照名称", max_len=200),
            domain=_clean_text(payload.get("domain") or "all", "domain", max_len=40),
            as_of_time=as_of_time,
            fact_ids=fact_ids,
            metric_ids=metric_ids,
            event_ids=event_ids,
            source_hash=source_hash,
            schema_version=_clean_text(payload.get("schema_version") or "v1", "schema_version", max_len=40),
            is_sealed=1 if seal else 0,
            status="sealed" if seal else "draft",
            sealed_at=_now() if seal else None,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def seal_snapshot(snapshot_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        row = _get_scoped(session, ResearchSnapshot, snapshot_id)
        if row.is_sealed:
            return _row_dict(row)
        fact_ids = _list_value(row.fact_ids, "fact_ids")
        facts = [_get_scoped(session, ResearchFact, int(item)) for item in fact_ids]
        bad_facts = [fact.fact_key for fact in facts if fact.status not in {"verified", "derived"}]
        if bad_facts:
            raise ResearchValidationError(f"以下事实尚未通过核实，不能封账：{', '.join(bad_facts[:8])}")
        row.is_sealed = 1
        row.status = "sealed"
        row.sealed_at = _now()
        row.updated_at = _now()
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def list_snapshots(*, domain: str | None = None, sealed: bool | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        stmt = _scoped_select(ResearchSnapshot).order_by(ResearchSnapshot.created_at.desc()).limit(max(1, min(int(limit), 500)))
        if domain:
            stmt = stmt.where(ResearchSnapshot.domain == domain)
        if sealed is not None:
            stmt = stmt.where(ResearchSnapshot.is_sealed == (1 if sealed else 0))
        return [_row_dict(row) for row in session.execute(stmt).scalars().all()]


def get_snapshot(snapshot_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        return _row_dict(_get_scoped(session, ResearchSnapshot, snapshot_id))


# ---------- 任务、观点和报告 ----------
def create_task(payload: dict[str, Any]) -> dict[str, Any]:
    report_type = _clean_text(payload.get("report_type"), "report_type", required=True, max_len=40)
    if report_type not in REPORT_TYPES:
        raise ResearchValidationError(f"不支持的报告类型：{report_type}")
    task_key = _clean_text(payload.get("task_key") or f"{report_type}:{payload.get('as_of_time') or ''}:{_canonical_hash(payload)[:10]}", "task_key", required=True, max_len=180)
    as_of_time = _iso(payload.get("as_of_time"), "as_of_time", required=True)
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        existing = session.execute(select(ResearchTask).where(ResearchTask.tenant_id == tenant_id, ResearchTask.task_key == task_key)).scalar_one_or_none()
        if existing:
            return _row_dict(existing)
        snapshot_id = payload.get("snapshot_id")
        if snapshot_id is not None:
            _get_scoped(session, ResearchSnapshot, int(snapshot_id))
        row = ResearchTask(
            tenant_id=tenant_id,
            user_id=user_id,
            task_key=task_key,
            report_type=report_type,
            period_start=_iso(payload.get("period_start"), "period_start"),
            period_end=_iso(payload.get("period_end"), "period_end"),
            as_of_time=as_of_time,
            scope=_list_value(payload.get("scope"), "scope"),
            core_question=_clean_text(payload.get("core_question"), "core_question", max_len=10000),
            allowed_source_keys=_list_value(payload.get("allowed_source_keys"), "allowed_source_keys"),
            snapshot_id=int(snapshot_id) if snapshot_id is not None else None,
            status="draft",
            review_status="pending",
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def get_task(task_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        return _row_dict(_get_scoped(session, ResearchTask, task_id))


def list_tasks(*, report_type: str | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        stmt = _scoped_select(ResearchTask).order_by(ResearchTask.updated_at.desc()).limit(max(1, min(int(limit), 500)))
        if report_type:
            stmt = stmt.where(ResearchTask.report_type == report_type)
        if status:
            stmt = stmt.where(ResearchTask.status == status)
        return [_row_dict(row) for row in session.execute(stmt).scalars().all()]


def update_task(task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as session:
        row = _get_scoped(session, ResearchTask, task_id)
        if row.status in {"published"}:
            raise ResearchValidationError("已发布任务不能直接修改，请创建新版本")
        if "snapshot_id" in payload and payload.get("snapshot_id") is not None:
            _get_scoped(session, ResearchSnapshot, int(payload["snapshot_id"]))
            row.snapshot_id = int(payload["snapshot_id"])
        if "status" in payload:
            status = _clean_text(payload.get("status"), "status", max_len=20)
            if status not in TASK_STATUSES:
                raise ResearchValidationError("无效的任务状态")
            if status in {"approved", "published"} and row.snapshot_id:
                snap = _get_scoped(session, ResearchSnapshot, row.snapshot_id)
                if not snap.is_sealed:
                    raise ResearchValidationError("任务使用的事实快照尚未封账")
            row.status = status
        if "review_status" in payload:
            row.review_status = _clean_text(payload.get("review_status"), "review_status", max_len=20)
        if "core_question" in payload:
            row.core_question = _clean_text(payload.get("core_question"), "core_question", max_len=10000)
        if "scope" in payload:
            row.scope = _list_value(payload.get("scope"), "scope")
        row.updated_at = _now()
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def create_claim(task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    claim_text = _clean_text(payload.get("claim_text"), "claim_text", required=True, max_len=20000)
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        _get_scoped(session, ResearchTask, task_id)
        fact_ids = _validate_ids(session, ResearchFact, _list_value(payload.get("fact_ids"), "fact_ids"), "fact_ids")
        event_ids = _validate_ids(session, ResearchEvent, _list_value(payload.get("event_ids"), "event_ids"), "event_ids")
        row = ResearchClaim(
            tenant_id=tenant_id,
            user_id=user_id,
            task_id=int(task_id),
            claim_text=claim_text,
            claim_type=_clean_text(payload.get("claim_type") or "hypothesis", "claim_type", max_len=30),
            support_conditions=_list_value(payload.get("support_conditions"), "support_conditions"),
            falsification_conditions=_list_value(payload.get("falsification_conditions"), "falsification_conditions"),
            fact_ids=fact_ids,
            event_ids=event_ids,
            status=_clean_text(payload.get("status") or "draft", "status", max_len=20),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def list_claims(task_id: int) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        _get_scoped(session, ResearchTask, task_id)
        rows = session.execute(
            select(ResearchClaim).where(ResearchClaim.tenant_id == _scope()[0], ResearchClaim.task_id == int(task_id)).order_by(ResearchClaim.created_at.asc())
        ).scalars().all()
        return [_row_dict(row) for row in rows]


def create_report_version(task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        task = _get_scoped(session, ResearchTask, task_id)
        snapshot_id = payload.get("snapshot_id", task.snapshot_id)
        snapshot = None
        if snapshot_id is not None:
            snapshot = _get_scoped(session, ResearchSnapshot, int(snapshot_id))
        content_json = _json_value(payload.get("content_json"), "content_json", {})
        content_text = _clean_text(payload.get("content_text"), "content_text", max_len=2_000_000)
        version = session.execute(
            select(func.max(ResearchReportVersion.version)).where(
                ResearchReportVersion.tenant_id == tenant_id,
                ResearchReportVersion.task_id == int(task_id),
            )
        ).scalar()
        next_version = int(version or 0) + 1
        status = _clean_text(payload.get("status") or "draft", "status", max_len=20)
        if status not in REPORT_STATUSES:
            raise ResearchValidationError("无效的报告状态")
        if status in {"approved", "published"} and (snapshot is None or not snapshot.is_sealed):
            raise ResearchValidationError("审核通过或发布的报告必须绑定已封账事实快照")
        row = ResearchReportVersion(
            tenant_id=tenant_id,
            user_id=user_id,
            task_id=int(task_id),
            version=next_version,
            snapshot_id=int(snapshot_id) if snapshot_id is not None else None,
            output_format=_clean_text(payload.get("output_format") or "internal", "output_format", max_len=30),
            content_json=content_json,
            content_text=content_text,
            ai_model=_clean_text(payload.get("ai_model"), "ai_model", max_len=120),
            reviewer=_clean_text(payload.get("reviewer"), "reviewer", max_len=120),
            review_notes=_clean_text(payload.get("review_notes"), "review_notes", max_len=20000),
            status=status,
            approved_at=_now() if status in {"approved", "published"} else None,
            published_at=_now() if status == "published" else None,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def list_report_versions(task_id: int) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        _get_scoped(session, ResearchTask, task_id)
        rows = session.execute(
            select(ResearchReportVersion).where(
                ResearchReportVersion.tenant_id == _scope()[0],
                ResearchReportVersion.task_id == int(task_id),
            ).order_by(ResearchReportVersion.version.desc())
        ).scalars().all()
        return [_row_dict(row) for row in rows]


def review_report_version(report_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as session:
        row = _get_scoped(session, ResearchReportVersion, report_id)
        decision = _clean_text(payload.get("decision"), "decision", required=True, max_len=20)
        if decision not in {"approved", "rejected", "reviewing"}:
            raise ResearchValidationError("审核结果必须是 approved、rejected 或 reviewing")
        if decision == "approved":
            if not row.snapshot_id:
                raise ResearchValidationError("报告没有绑定事实快照")
            snapshot = _get_scoped(session, ResearchSnapshot, row.snapshot_id)
            if not snapshot.is_sealed:
                raise ResearchValidationError("报告绑定的事实快照尚未封账")
        row.status = "approved" if decision == "approved" else ("draft" if decision == "rejected" else "reviewing")
        row.reviewer = _clean_text(payload.get("reviewer"), "reviewer", max_len=120)
        row.review_notes = _clean_text(payload.get("review_notes"), "review_notes", max_len=20000)
        row.approved_at = _now() if decision == "approved" else None
        task = _get_scoped(session, ResearchTask, row.task_id)
        task.review_status = "passed" if decision == "approved" else ("rejected" if decision == "rejected" else "pending")
        task.status = "approved" if decision == "approved" else ("reviewing" if decision == "reviewing" else "draft")
        task.updated_at = _now()
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def publish_report_version(report_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        row = _get_scoped(session, ResearchReportVersion, report_id)
        if row.status != "approved":
            raise ResearchValidationError("只有人工审核通过的报告才能发布")
        if row.snapshot_id:
            snapshot = _get_scoped(session, ResearchSnapshot, row.snapshot_id)
            if not snapshot.is_sealed:
                raise ResearchValidationError("报告绑定的事实快照尚未封账")
        row.status = "published"
        row.published_at = _now()
        task = _get_scoped(session, ResearchTask, row.task_id)
        task.status = "published"
        task.updated_at = _now()
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def link_evidence(payload: dict[str, Any]) -> dict[str, Any]:
    evidence_type = _clean_text(payload.get("evidence_type"), "evidence_type", required=True, max_len=30)
    if evidence_type not in {"fact", "metric", "event", "document"}:
        raise ResearchValidationError("不支持的证据类型")
    try:
        evidence_id = int(payload.get("evidence_id"))
    except Exception as exc:
        raise ResearchValidationError("evidence_id 无效") from exc
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        if evidence_type == "fact":
            _get_scoped(session, ResearchFact, evidence_id)
        elif evidence_type == "metric":
            _get_scoped(session, ResearchMetric, evidence_id)
        elif evidence_type == "event":
            _get_scoped(session, ResearchEvent, evidence_id)
        else:
            _get_scoped(session, ResearchDocument, evidence_id)
        report_id = int(payload["report_version_id"]) if payload.get("report_version_id") is not None else None
        claim_id = int(payload["claim_id"]) if payload.get("claim_id") is not None else None
        if report_id is not None:
            _get_scoped(session, ResearchReportVersion, report_id)
        if claim_id is not None:
            _get_scoped(session, ResearchClaim, claim_id)
        if payload.get("task_id") is not None:
            _get_scoped(session, ResearchTask, int(payload["task_id"]))
        existing = session.execute(
            select(ResearchEvidenceLink).where(
                ResearchEvidenceLink.tenant_id == tenant_id,
                ResearchEvidenceLink.report_version_id == report_id,
                ResearchEvidenceLink.claim_id == claim_id,
                ResearchEvidenceLink.evidence_type == evidence_type,
                ResearchEvidenceLink.evidence_id == evidence_id,
            )
        ).scalar_one_or_none()
        if existing:
            return _row_dict(existing)
        row = ResearchEvidenceLink(
            tenant_id=tenant_id,
            user_id=user_id,
            task_id=int(payload["task_id"]) if payload.get("task_id") is not None else None,
            report_version_id=report_id,
            claim_id=claim_id,
            evidence_type=evidence_type,
            evidence_id=evidence_id,
            locator=_json_value(payload.get("locator"), "locator", {}),
            note=_clean_text(payload.get("note"), "note", max_len=5000),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


# ---------- AI 审计和系统概览 ----------
def start_ai_run(payload: dict[str, Any]) -> dict[str, Any]:
    tenant_id, user_id = _scope()
    with SessionLocal() as session:
        task_id = int(payload["task_id"]) if payload.get("task_id") is not None else None
        snapshot_id = int(payload["snapshot_id"]) if payload.get("snapshot_id") is not None else None
        if task_id is not None:
            _get_scoped(session, ResearchTask, task_id)
        if snapshot_id is not None:
            _get_scoped(session, ResearchSnapshot, snapshot_id)
        row = ResearchAIRun(
            tenant_id=tenant_id,
            user_id=user_id,
            task_id=task_id,
            snapshot_id=snapshot_id,
            scene=_clean_text(payload.get("scene"), "scene", max_len=80),
            provider=_clean_text(payload.get("provider"), "provider", max_len=80),
            model=_clean_text(payload.get("model"), "model", max_len=120),
            prompt_version=_clean_text(payload.get("prompt_version"), "prompt_version", max_len=60),
            input_digest=_clean_text(payload.get("input_digest"), "input_digest", max_len=128),
            route_policy=_clean_text(payload.get("route_policy"), "route_policy", max_len=120),
            status="running",
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def finish_ai_run(run_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as session:
        row = _get_scoped(session, ResearchAIRun, run_id)
        status = _clean_text(payload.get("status"), "status", required=True, max_len=20)
        if status not in {"success", "failed", "blocked"}:
            raise ResearchValidationError("无效的 AI 运行状态")
        row.status = status
        row.output_digest = _clean_text(payload.get("output_digest"), "output_digest", max_len=128)
        row.fallback_status = _clean_text(payload.get("fallback_status") or "none", "fallback_status", max_len=40)
        row.input_tokens = int(payload.get("input_tokens", 0) or 0)
        row.output_tokens = int(payload.get("output_tokens", 0) or 0)
        row.cost_cny = float(payload.get("cost_cny", 0) or 0)
        row.error = _clean_text(payload.get("error"), "error", max_len=5000)
        row.finished_at = _now()
        session.commit()
        session.refresh(row)
        return _row_dict(row)


def get_overview() -> dict[str, Any]:
    tenant_id, _ = _scope()
    models = [
        ("sources", ResearchSource),
        ("documents", ResearchDocument),
        ("facts", ResearchFact),
        ("metrics", ResearchMetric),
        ("events", ResearchEvent),
        ("snapshots", ResearchSnapshot),
        ("tasks", ResearchTask),
        ("claims", ResearchClaim),
        ("reports", ResearchReportVersion),
        ("evidence_links", ResearchEvidenceLink),
        ("ai_runs", ResearchAIRun),
    ]
    with SessionLocal() as session:
        counts = {
            key: int(session.execute(select(func.count()).select_from(model).where(model.tenant_id == tenant_id)).scalar() or 0)
            for key, model in models
        }
        counts["sealed_snapshots"] = int(
            session.execute(
                select(func.count()).select_from(ResearchSnapshot).where(
                    ResearchSnapshot.tenant_id == tenant_id,
                    ResearchSnapshot.is_sealed == 1,
                )
            ).scalar()
            or 0
        )
        counts["pending_tasks"] = int(
            session.execute(
                select(func.count()).select_from(ResearchTask).where(
                    ResearchTask.tenant_id == tenant_id,
                    ResearchTask.status.in_(["draft", "collecting", "analyzing", "reviewing"]),
                )
            ).scalar()
            or 0
        )
    return {"ok": True, "tenant_id": tenant_id, "counts": counts, "schema_version": "research-foundation-v1"}
