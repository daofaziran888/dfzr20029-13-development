"""信息源管理 · 断网离线回看与领取/回执专用接口。

这些路径与通用资源路由共用 /api 前缀，但必须先于 ``/{module}/{entry_id}``
注册，否则 ``/api/source/revisit`` 这类静态路径会被整数路径参数拦截。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.services import service_for

router = APIRouter(prefix="/api/source", tags=["信息源离线回看"])


class OfficerMixin(BaseModel):
    operator: str | None = None
    operator_id: str | None = None
    note: str | None = None


class ClaimPayload(OfficerMixin):
    base_revision: int | None = None


class CompletePayload(OfficerMixin):
    claim_id: str | None = None


class ReleasePayload(OfficerMixin):
    claim_id: str | None = None
    reason: str | None = None


class CorrectPayload(BaseModel):
    material: str = Field(..., min_length=1)
    revision_note: str | None = None
    material_url: str | None = None
    changes: list[str] = Field(default_factory=list)
    operator: str | None = None
    operator_id: str | None = None
    as_new_entry: bool = False
    new_name: str | None = None


def _service():
    service = service_for("source")
    if service is None:  # pragma: no cover - 注册表恒定包含 source
        raise HTTPException(status_code=404, detail="未知业务模块：source")
    return service


def _officer_from_request(request: Request, payload: BaseModel) -> dict[str, str | None]:
    """请求体里的值班员优先；缺省时回退到 X-Officer-* 请求头。"""
    body_id = getattr(payload, "operator_id", None)
    body_name = getattr(payload, "operator", None)
    return {
        "operator_id": (body_id or request.headers.get("x-officer-id") or "").strip() or None,
        "operator": (body_name or request.headers.get("x-officer-name") or "").strip() or None,
    }


def _respond(result: dict[str, Any]) -> dict[str, Any]:
    if result.get("code") == "NOT_FOUND" or result.get("status_code") == 404:
        raise HTTPException(status_code=404, detail=result.get("message", "信息源不存在"))
    return result


@router.get("/officers")
def list_officers() -> dict[str, Any]:
    """值班员名册：离线缓存不保存办理资格，身份切换只影响后续服务端请求。"""
    return {"items": _service().officers()}


@router.get("/revisit")
def revisit_summary() -> dict[str, Any]:
    """重联网时的核对入口：仍待确认来源、有效领取、最新回执与可执行动作。"""
    return _service().revisit_summary()


@router.get("/{source_id}/history")
def source_history(source_id: int) -> dict[str, Any]:
    """单条来源的领取记录、更正材料版本与回执流水（只读）。"""
    history = _service().history(source_id)
    if history is None:
        raise HTTPException(status_code=404, detail=f"信息源 {source_id} 不存在或已归档")
    return history


@router.post("/{source_id}/claim")
def claim_source(source_id: int, payload: ClaimPayload, request: Request) -> dict[str, Any]:
    """领取/认领/签收来源；冲突、撤回等资格判定全部在服务端完成。"""
    officer = _officer_from_request(request, payload)
    result = _service().claim_source(
        source_id,
        operator_id=officer["operator_id"],
        operator=officer["operator"],
        note=payload.note,
        base_revision=payload.base_revision,
    )
    return _respond(result)


@router.post("/{source_id}/claim/complete")
def complete_original_check(
    source_id: int, payload: CompletePayload, request: Request
) -> dict[str, Any]:
    """原领取人凭已领取的旧材料完成一次原核对。"""
    officer = _officer_from_request(request, payload)
    result = _service().complete_original_check(
        source_id,
        claim_id=payload.claim_id,
        operator_id=officer["operator_id"],
        operator=officer["operator"],
    )
    return _respond(result)


@router.post("/{source_id}/claim/release")
def release_claim(source_id: int, payload: ReleasePayload, request: Request) -> dict[str, Any]:
    """退回原领取，等待更正后由接手人重新领取。"""
    officer = _officer_from_request(request, payload)
    result = _service().release_claim(
        source_id,
        claim_id=payload.claim_id,
        operator_id=officer["operator_id"],
        operator=officer["operator"],
        reason=payload.reason or payload.note,
    )
    return _respond(result)


@router.post("/{source_id}/correct")
def correct_source(source_id: int, payload: CorrectPayload, request: Request) -> dict[str, Any]:
    """登记更正与可核新材料（离线期间服务端侧的更正由核对脚本/管理员调用）。"""
    officer = _officer_from_request(request, payload)
    result = _service().add_correction(
        source_id,
        material=payload.material,
        revision_note=payload.revision_note,
        material_url=payload.material_url,
        changes=payload.changes,
        operator_id=officer["operator_id"],
        operator=officer["operator"],
        as_new_entry=payload.as_new_entry,
        new_name=payload.new_name,
    )
    return _respond(result)
