from fastapi import APIRouter,HTTPException
from . import ai_router as routing, agy_provider as agy, llm
from .dakang import ACTIONS
from . import magpie_provider as mp
from ..tenant import is_multi_tenant_enabled

router=APIRouter(prefix="/api/settings/channels")


@router.get("")
def read():
    names={**llm.SCENE_DISPLAY_NAMES,"general":"其他任务","stock_research_digest":"个股深研"}
    names.update({f"dakang_{i}":"dakang · "+x for i,x in enumerate(ACTIONS)})
    return dict(config=routing.config(),names=names,local=not is_multi_tenant_enabled())


@router.put("")
def update(payload:dict):
    try:
        return routing.save(payload)
    except (ValueError,KeyError,TypeError) as exc:
        raise HTTPException(422,"请核对任务设置") from exc


@router.get("/status")
def status():
    try:
        return agy.status(True)
    except Exception as exc:
        raise HTTPException(503,str(exc) if isinstance(exc,agy.Offline) else "配额查询失败") from exc


@router.post("/test")
def test(payload:dict):
    try:
        model=payload["model"]
        routing.choose(agy.status(),model,routing.config()["reserve"],True)
        result=agy.generate(model,[dict(role="user",content="Return only DK_OK")],60,"subscription_test")
        if result.strip()!="DK_OK":
            raise agy.Offline("返回内容不符合测试预期")
        return dict(model=model,ok=True)
    except Exception as exc:
        raise HTTPException(503,str(exc) if isinstance(exc,agy.Offline) else "模型测试失败") from exc


@router.get("/summary")
def summary():
    from datetime import datetime
    from ..db import AIUsage, SessionLocal
    from sqlalchemy import select,func
    now=datetime.now()
    with SessionLocal() as db:
        rows=db.execute(select(AIUsage.provider,func.count(),func.sum(AIUsage.ok),
                    func.avg(AIUsage.elapsed_ms),func.sum(AIUsage.cost_cny))
                    .where(AIUsage.ts>=now.replace(day=1,hour=0,minute=0,second=0,microsecond=0))
                    .group_by(AIUsage.provider)).all()
    return [dict(name=p,count=n,success=ok or 0,seconds=round((elapsed or 0)/1000,1),
                 cost=round(cost or 0,4)) for p,n,ok,elapsed,cost in rows]


@router.get("/magpie")
def discover():
    try:
        return mp.status(True)
    except agy.Offline as exc:
        raise HTTPException(503,str(exc)) from exc
