"""鱼苗入场按区核销工作流 API。

路径前缀 ``/api/fry-entry``（连字符）承载带业务参数的动作；
通用资源路由 ``/api/fry_entry``（下划线）仍提供列表、登记与动作桥接。
所有业务校验失败统一返回 ``{ok: false, message}``（HTTP 200），与平台约定一致。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.services.fry_entry import FryEntryService

router = APIRouter(prefix="/api/fry-entry", tags=["鱼苗入场按区核销"])
service = FryEntryService()


class WorkflowIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    values: dict[str, Any] = Field(default_factory=dict)


class ApplyIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    检疫编号: str = ""
    养殖区: str = ""
    申请尾数: int | None = None
    数量: int | None = None
    申请时间: str | None = None
    申请人: str | None = None
    养殖区编号: str | None = None
    鱼苗品种: str | None = None
    原始尾数: int | None = None
    来源苗场: str | None = None
    到港时间: str | None = None
    到港地点: str | None = None
    签发人: str | None = None
    备注: str | None = None


class TallyIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    申请编号: str | None = None
    回执编号: str | None = None
    检疫编号: str | None = None
    点收单号: str | None = None
    终端流水号: str | None = None
    点收尾数: int | None = None
    数量: int | None = None
    地点: str = ""
    点收时间: str | None = None
    终端编号: str | None = None
    点收员: str | None = None
    来源: str | None = None
    备注: str | None = None


class WriteOffIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    回执编号: str | None = None
    申请编号: str | None = None
    点收单编号: str | None = None
    尾数: int | None = None
    数量: int | None = None
    养殖区: str | None = None
    点收时间: str | None = None
    登记时间: str | None = None
    登记员: str | None = None
    地点: str | None = None
    备注: str | None = None


class RevocationIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    检疫编号: str = ""
    撤销尾数: int | None = None
    数量: int | None = None
    撤销原因: str | None = None
    签发机构: str | None = None
    操作人: str | None = None
    撤销时间: str | None = None
    撤销编号: str | None = None
    备注: str | None = None


class ResumeIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    结束时间: str | None = None
    操作人: str | None = None
    恢复说明: str | None = None


class ReallocationIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    检疫编号: str | None = None
    源申请编号: str | None = None
    源回执编号: str | None = None
    改配尾数: int | None = None
    数量: int | None = None
    接收养殖区: str = ""
    接收员: str | None = None
    原因: str | None = None
    通知时间: str | None = None
    改配编号: str | None = None
    备注: str | None = None


class AcceptIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    接手时间: str | None = None
    接收员: str | None = None
    备注: str | None = None


def _result(artifact: dict[str, Any] | None, message: str, *, cert: str | None = None,
            snapshot: bool = False) -> dict[str, Any]:
    ok = artifact is not None
    body: dict[str, Any] = {"ok": ok, "message": message, "entry": artifact}
    if snapshot and cert:
        snap = service.build_snapshot(cert)
        body["snapshot"] = snap
        body["cert"] = cert
    return body


# ============================ 查询 ============================

@router.get("/batches")
def list_batches() -> dict[str, Any]:
    cases = service.list_cases()
    return {"ok": True, "items": cases, "total": len(cases)}


@router.get("/batches/{cert}")
def get_batch(cert: str) -> dict[str, Any]:
    snap = service.build_snapshot(cert)
    if not snap.get("ok"):
        return snap
    return snap


@router.get("/availability")
def availability(cert: str = Query(...)) -> dict[str, Any]:
    return service.availability(cert)


@router.get("/receipts")
def list_receipts(cert: str | None = None, status: str | None = None) -> dict[str, Any]:
    rows = service.list_artifacts("receipt", cert)
    if status:
        rows = [r for r in rows if r.get("回执状态") == status or r.get("status") == status]
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/applications")
def list_applications(cert: str | None = None) -> dict[str, Any]:
    rows = service.list_artifacts("application", cert)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/tally-slips")
def list_tallies(cert: str | None = None) -> dict[str, Any]:
    rows = service.list_artifacts("tally", cert)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/revocations")
def list_revocations(cert: str | None = None) -> dict[str, Any]:
    rows = service.list_artifacts("revocation", cert)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/reallocations")
def list_reallocations(cert: str | None = None) -> dict[str, Any]:
    rows = service.list_artifacts("reallocation", cert)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/ledger")
def list_ledger(cert: str | None = None, zone: str | None = None) -> dict[str, Any]:
    rows = service.list_artifacts("ledger", cert)
    if zone:
        rows = [r for r in rows if r.get("养殖区") == zone]
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/receiving-list")
def receiving_list(cert: str = Query(...)) -> dict[str, Any]:
    snap = service.build_snapshot(cert)
    if not snap.get("ok"):
        return snap
    return {"ok": True, "cert": cert, "items": snap["receiving_list"]}


@router.get("/zone-status")
def zone_status_query(cert: str = Query(...), zone: str = Query(...)) -> dict[str, Any]:
    return service.zone_status(cert, zone)


@router.get("/zones/{zone}/status")
def zone_status_path(zone: str, cert: str = Query(...)) -> dict[str, Any]:
    return service.zone_status(cert, zone)


# ============================ 动作 ============================

@router.post("/applications")
def apply_application(body: ApplyIn) -> dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    artifact, message = service.apply_entry(payload)
    cert = str(payload.get("检疫编号", ""))
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)


@router.post("/receipts/issue")
def issue_receipt(body: ApplyIn) -> dict[str, Any]:
    return apply_application(body)


@router.post("/tally-slips")
def submit_tally(body: TallyIn) -> dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    artifact, message = service.submit_tally(payload)
    cert = str((artifact or {}).get("检疫编号") or payload.get("检疫编号") or "")
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)


@router.post("/tallies")
def submit_tally_alias(body: TallyIn) -> dict[str, Any]:
    return submit_tally(body)


@router.post("/write-offs")
def write_off(body: WriteOffIn) -> dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    artifact, message = service.write_off(payload)
    cert = str((artifact or {}).get("检疫编号") or "")
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)


@router.post("/registrations")
def register_entry(body: WriteOffIn) -> dict[str, Any]:
    """养殖区登记：凭苗种入场回执确认实际入场（与 write-offs 同一领域动作）。"""
    return write_off(body)


@router.post("/revocations")
def create_revocation(body: RevocationIn) -> dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    artifact, message = service.create_revocation(payload)
    cert = str(payload.get("检疫编号", ""))
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)


@router.post("/revocations/{rev_ref}/resume")
def resume_revocation(rev_ref: str, body: ResumeIn | None = None) -> dict[str, Any]:
    payload = (body or ResumeIn()).model_dump(exclude_none=True)
    artifact, message = service.resume_revocation(rev_ref, payload)
    cert = str((artifact or {}).get("检疫编号", ""))
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)


@router.post("/revocations/{rev_ref}/end")
def end_revocation(rev_ref: str, body: ResumeIn | None = None) -> dict[str, Any]:
    return resume_revocation(rev_ref, body)


@router.post("/reallocations")
def create_reallocation(body: ReallocationIn) -> dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    artifact, message = service.create_reallocation(payload)
    cert = str((artifact or {}).get("检疫编号") or payload.get("检疫编号") or "")
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)


@router.post("/reallocations/{real_ref}/accept")
def accept_reallocation(real_ref: str, body: AcceptIn | None = None) -> dict[str, Any]:
    payload = (body or AcceptIn()).model_dump(exclude_none=True)
    artifact, message = service.accept_reallocation(real_ref, payload)
    cert = str((artifact or {}).get("检疫编号", ""))
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)


@router.post("/reallocations/{real_ref}/cancel")
def cancel_reallocation(real_ref: str) -> dict[str, Any]:
    artifact, message = service.cancel_reallocation(real_ref)
    cert = str((artifact or {}).get("检疫编号", ""))
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)


@router.post("/workflow")
def workflow_dispatch(body: WorkflowIn) -> dict[str, Any]:
    """统一工作流分派：``{"action": "...", "payload": {...}}`` 的备用入口。"""
    data = body.values
    action = str(data.get("action", "")).strip()
    payload = data.get("payload") if isinstance(data.get("payload"), dict) else {
        k: v for k, v in data.items() if k != "action"
    }
    dispatch = {
        "apply": service.apply_entry,
        "issue": service.apply_entry,
        "tally": service.submit_tally,
        "writeoff": service.write_off,
        "register": service.write_off,
        "revoke": service.create_revocation,
        "resume": lambda p: service.resume_revocation(str(p.get("撤销编号", p.get("id", ""))), p),
        "reallocate": service.create_reallocation,
        "accept": lambda p: service.accept_reallocation(str(p.get("改配编号", p.get("id", ""))), p),
        "cancel": lambda p: service.cancel_reallocation(str(p.get("改配编号", p.get("id", "")))),
    }
    handler = dispatch.get(action)
    if handler is None:
        return {"ok": False, "message": f"未知工作流动作：{action}"}
    artifact, message = handler(payload)
    cert = str((artifact or {}).get("检疫编号") or payload.get("检疫编号") or "")
    return _result(artifact, message, cert=cert if artifact else None, snapshot=artifact is not None)
