"""信息源管理领域服务。

除通用的字段、状态和动作骨架外，这里承载“断网离线回看”所需的三条领域事实：

1. 领取/签收（claim）：值班员对某条来源的一次领取，记录领取人、领取时点和
   领取时所依据的材料版本（旧材料快照）。浏览不会产生领取记录。
2. 更正材料（revision）：来源在离线期间被更正并附上新的可核材料时追加版本，
   旧领取仍只对旧材料版本负责，不能自动覆盖新材料。
3. 回执（receipt）：每一次领取、退回、原核对、更正、撤回都留下回执；重联网
   核对时，接手人凭最新回执判断哪个动作仍然有效。

缓存只存在于前端，服务端从不把缓存当作授权凭据；所有办理资格都以这里的
持久化领取记录和回执为准。

带 ``_locked`` 后缀的方法假定调用方已经持有 ``store.edit`` 写事务（通用动作
入口在基类事务内分派）；公开方法自行开启事务，供专用路由直接调用。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


# 值班员名册：前端切换器与接口缺省解析共用同一份口径。
OFFICERS: list[dict[str, str]] = [
    {"id": "jia", "name": "甲", "role": "值班员（原领取人）"},
    {"id": "yi", "name": "乙", "role": "值班员（浏览/接手）"},
    {"id": "zhangming", "name": "张明", "role": "信息源负责人"},
    {"id": "lihua", "name": "李华", "role": "信息源负责人"},
    {"id": "wangfang", "name": "王芳", "role": "信息源负责人"},
    {"id": "zhaolei", "name": "赵磊", "role": "信息源负责人"},
    {"id": "chenjing", "name": "陈静", "role": "信息源负责人"},
]

# 通用动作接口里可能出现的领取类动作别名，统一分派到领取领域流程。
CLAIM_ACTION_KINDS: dict[str, str] = {
    "领取": "claim",
    "认领": "claim",
    "签收": "claim",
    "提交领取": "claim",
    "认领来源": "claim",
    "退回领取": "release",
    "退回认领": "release",
    "退回签收": "release",
    "释放领取": "release",
    "放弃领取": "release",
    "退回原领取": "release",
    "完成原核对": "complete_original",
    "原核对完成": "complete_original",
    "凭旧材料核对": "complete_original",
    "完成核对": "complete_original",
}

CLAIM_STATUS_ACTIVE = "已领取"
CLAIM_STATUS_DONE = "已完成原核对"
CLAIM_STATUS_RETURNED = "已退回"
CLAIM_STATUS_INVALID = "已失效"


class SourceService(BaseModuleService):
    MODULE = "source"
    ENTITY = "信息源"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["源名称", "源类型", "URL", "采集频率", "负责人", "是否启用", "备注"]
    REQUIRED_FIELDS = ["源名称", "源类型", "URL"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交信息源": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------ 工具
    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def officers() -> list[dict[str, str]]:
        return [dict(item) for item in OFFICERS]

    def _resolve_operator(
        self, operator_id: str | None, operator_name: str | None
    ) -> tuple[str, str]:
        """把请求里的值班员标识归一化到名册；允许外部系统传自定义姓名。"""
        operator_id = (operator_id or "").strip()
        operator_name = (operator_name or "").strip()
        if operator_id:
            for officer in OFFICERS:
                if officer["id"] == operator_id:
                    return officer["id"], officer["name"]
        if operator_name:
            for officer in OFFICERS:
                if officer["name"] == operator_name:
                    return officer["id"], officer["name"]
            return f"custom:{operator_name}", operator_name
        return "duty", "值班员"

    @staticmethod
    def _ensure_revisit_fields(row: dict[str, Any]) -> dict[str, Any]:
        """为旧种子行补齐离线回看领域字段（不改变既有业务字段）。"""
        row.setdefault("revision", 1)
        row.setdefault("revisions", [])
        row.setdefault("claims", [])
        row.setdefault("receipts", [])
        row.setdefault("active_claim", None)
        row.setdefault("corrected", False)
        return row

    def _receipt(
        self,
        row: dict[str, Any],
        action: str,
        operator: str,
        message: str,
        *,
        ok: bool = True,
        code: str | None = None,
        claim_id: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._ensure_revisit_fields(row)
        receipt = {
            "receipt_id": f"RCPT-{row['id']}-{len(row['receipts']) + 1:03d}",
            "at": self._now(),
            "action": action,
            "operator": operator,
            "source_id": row["id"],
            "source_name": row.get("源名称", ""),
            "revision": int(row.get("revision", 1)),
            "claim_id": claim_id,
            "ok": ok,
            "code": code,
            "message": message,
        }
        if extra:
            receipt.update(extra)
        row["receipts"].append(receipt)
        return receipt

    @staticmethod
    def _active_claim(row: dict[str, Any]) -> dict[str, Any] | None:
        claim = row.get("active_claim")
        if claim and claim.get("status") == CLAIM_STATUS_ACTIVE:
            return claim
        return None

    def _find_claim(
        self, row: dict[str, Any], claim_id: str | None = None
    ) -> dict[str, Any] | None:
        if claim_id:
            for claim in row.get("claims", []):
                if claim.get("claim_id") == claim_id:
                    return claim
        return self._active_claim(row)

    def _find_actionable_claim(
        self, row: dict[str, Any], claim_id: str | None = None
    ) -> dict[str, Any] | None:
        """优先有效领取；未指定 claim_id 且无有效领取时，回退到最近一条领取
        记录，使重复提交能拿到 CLAIM_FINISHED 回执而不是笼统的“无记录”。"""
        claim = self._find_claim(row, claim_id)
        if claim is not None:
            return claim
        if claim_id:
            return None
        history_claims = row.get("claims", [])
        return history_claims[-1] if history_claims else None

    @staticmethod
    def _canonical_claim(
        row: dict[str, Any], claim: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        """JSON 落盘再读回后 active_claim 与 claims 历史是两份 dict，
        状态流转必须落到 claims 里的规范记录，否则历史状态不会更新。"""
        if claim is None:
            return None
        claim_id = claim.get("claim_id")
        for record in row.get("claims", []):
            if record.get("claim_id") == claim_id:
                return record
        row.setdefault("claims", []).append(claim)
        return claim

    @staticmethod
    def _finish_claim(row: dict[str, Any], claim: dict[str, Any], status: str, result: str) -> None:
        canonical = SourceService._canonical_claim(row, claim)
        assert canonical is not None
        canonical["status"] = status
        canonical["finished_at"] = SourceService._now()
        canonical["result"] = result
        # active_claim 可能是另一份反序列化副本，状态终结后统一清空。
        active = row.get("active_claim")
        if isinstance(active, dict) and active.get("claim_id") == canonical.get("claim_id"):
            row["active_claim"] = None

    def _claim_entry(
        self,
        row: dict[str, Any],
        operator_id: str,
        operator_name: str,
        note: str,
        base_revision: int,
    ) -> dict[str, Any]:
        claim = {
            "claim_id": f"CLM-{row['id']}-{len(row.get('claims', [])) + 1:03d}",
            "operator_id": operator_id,
            "operator": operator_name,
            "note": note or "",
            "claimed_at": self._now(),
            "status": CLAIM_STATUS_ACTIVE,
            "base_revision": int(base_revision),
            "base_material": self._material_summary(row, int(base_revision)),
            "finished_at": None,
            "result": "",
        }
        row.setdefault("claims", []).append(claim)
        row["active_claim"] = claim
        row["pending"] = True
        return claim

    @staticmethod
    def _material_summary(row: dict[str, Any], revision: int) -> str:
        for rev in row.get("revisions", []):
            if int(rev.get("revision", 1)) == revision:
                return str(rev.get("material") or rev.get("note") or "")[:120]
        # v1 没有显式更正记录时，用行内既有信息作为“到站旧材料”。
        return str(row.get("备注") or row.get("URL") or row.get("源名称") or "")[:120]

    @staticmethod
    def _not_found(source_id: int) -> dict[str, Any]:
        return {
            "ok": False,
            "code": "NOT_FOUND",
            "message": f"信息源 {source_id} 不存在或已归档",
            "entry": None,
            "claim": None,
            "receipt": None,
            "status_code": 404,
        }

    # ------------------------------------------------------------ 领取/签收
    def claim_source(self, source_id: int, **kwargs: Any) -> dict[str, Any]:
        """领取（认领/签收）一条来源。资格只由服务端持久记录决定。"""
        with store.edit(self.MODULE):
            return self._claim_source_locked(source_id, **kwargs)

    def _claim_source_locked(
        self,
        source_id: int,
        *,
        operator_id: str | None = None,
        operator: str | None = None,
        note: str | None = None,
        base_revision: int | None = None,
    ) -> dict[str, Any]:
        row = store.find(self.MODULE, source_id)
        if row is None:
            return self._not_found(source_id)
        self._ensure_revisit_fields(row)
        op_id, op_name = self._resolve_operator(operator_id, operator)

        if row.get("status") == "已撤回":
            receipt = self._receipt(
                row,
                "领取",
                op_name,
                f"「{row.get('源名称')}」已撤回，缓存中的旧行不能据此再次签收；"
                "请从最新回执与更正后的新来源入口办理。",
                ok=False,
                code="SOURCE_WITHDRAWN",
            )
            return {
                "ok": False,
                "code": "SOURCE_WITHDRAWN",
                "message": receipt["message"],
                "entry": row,
                "claim": None,
                "receipt": receipt,
            }

        active = self._active_claim(row)
        if active is not None:
            if active.get("operator_id") == op_id or active.get("operator") == op_name:
                receipt = self._receipt(
                    row,
                    "领取",
                    op_name,
                    f"{op_name}已领取「{row.get('源名称')}」，本次为重复确认，不重复开立领取资格。",
                    code="ALREADY_CLAIMED",
                    claim_id=active["claim_id"],
                )
                return {
                    "ok": True,
                    "code": "ALREADY_CLAIMED",
                    "message": f"你已领取该来源（{active['claimed_at']}）",
                    "entry": row,
                    "claim": active,
                    "receipt": receipt,
                }
            receipt = self._receipt(
                row,
                "领取",
                op_name,
                f"领取被拒绝：「{row.get('源名称')}」已由{active['operator']}于"
                f"{active['claimed_at']}领取（材料 v{active.get('base_revision', 1)}），"
                "需原领取人完成原核对或退回后才能接手。",
                ok=False,
                code="CLAIM_CONFLICT",
                claim_id=active["claim_id"],
            )
            return {
                "ok": False,
                "code": "CLAIM_CONFLICT",
                "message": receipt["message"],
                "entry": row,
                "claim": active,
                "receipt": receipt,
            }

        revision = int(base_revision or row.get("revision", 1))
        claim = self._claim_entry(row, op_id, op_name, note or "", revision)
        receipt = self._receipt(
            row,
            "领取",
            op_name,
            f"{op_name}领取了信息源「{row.get('源名称')}」，"
            f"依据读取时点材料 v{revision}；浏览不会产生领取资格。",
            code="CLAIMED",
            claim_id=claim["claim_id"],
            extra={"scope": "claim", "base_revision": revision},
        )
        return {
            "ok": True,
            "code": "CLAIMED",
            "message": f"已领取「{row.get('源名称')}」，可凭领取时的材料完成原核对或退回等待更正。",
            "entry": row,
            "claim": claim,
            "receipt": receipt,
        }

    # -------------------------------------------------------- 完成原核对/退回
    def complete_original_check(self, source_id: int, **kwargs: Any) -> dict[str, Any]:
        """原领取人凭已领取的旧材料完成一次原核对（仅一次）。"""
        with store.edit(self.MODULE):
            return self._complete_original_locked(source_id, **kwargs)

    def _complete_original_locked(
        self,
        source_id: int,
        *,
        claim_id: str | None = None,
        operator_id: str | None = None,
        operator: str | None = None,
    ) -> dict[str, Any]:
        row = store.find(self.MODULE, source_id)
        if row is None:
            return self._not_found(source_id)
        self._ensure_revisit_fields(row)
        op_id, op_name = self._resolve_operator(operator_id, operator)
        claim = self._find_actionable_claim(row, claim_id)

        if claim is None:
            receipt = self._receipt(
                row, "完成原核对", op_name,
                "没有可完成的有效领取记录：缓存里的已读状态不等于领取，不能据此完成核对。",
                ok=False, code="NO_ACTIVE_CLAIM",
            )
            return {"ok": False, "code": "NO_ACTIVE_CLAIM", "message": receipt["message"],
                    "entry": row, "claim": None, "receipt": receipt}

        if claim.get("status") != CLAIM_STATUS_ACTIVE:
            receipt = self._receipt(
                row, "完成原核对", op_name,
                f"领取 {claim.get('claim_id')} 状态为「{claim.get('status')}」，"
                "原核对只能凭当前有效领取完成一次；请查看最新回执选择仍有效的动作。",
                ok=False, code="CLAIM_FINISHED", claim_id=claim.get("claim_id"),
            )
            return {"ok": False, "code": "CLAIM_FINISHED", "message": receipt["message"],
                    "entry": row, "claim": claim, "receipt": receipt}

        if op_id != "duty" and claim.get("operator_id") not in (op_id, op_name) \
                and claim.get("operator") != op_name:
            receipt = self._receipt(
                row, "完成原核对", op_name,
                f"只有原领取人{claim.get('operator')}可以凭已领取的旧材料完成原核对；"
                "其他人的浏览缓存不带来办理资格。",
                ok=False, code="NOT_CLAIMANT", claim_id=claim.get("claim_id"),
            )
            return {"ok": False, "code": "NOT_CLAIMANT", "message": receipt["message"],
                    "entry": row, "claim": claim, "receipt": receipt}

        base_revision = int(claim.get("base_revision", 1))
        current_revision = int(row.get("revision", 1))
        self._finish_claim(
            row, claim, CLAIM_STATUS_DONE,
            f"凭领取时的旧材料 v{base_revision} 完成一次原核对",
        )
        claim = self._canonical_claim(row, claim) or claim

        if row.get("status") == "已撤回":
            receipt = self._receipt(
                row, "完成原核对", op_name,
                f"原核对已记录（旧材料 v{base_revision}），但来源行现已撤回，"
                "该结果不作为重新批准凭据；接手人请以新回执和新来源入口为准。",
                code="ORIGINAL_CHECK_DONE_WITHDRAWN",
                claim_id=claim["claim_id"],
                extra={"scope": "original_check", "base_revision": base_revision,
                       "still_valid": False},
            )
            return {"ok": True, "code": "ORIGINAL_CHECK_DONE_WITHDRAWN",
                    "message": receipt["message"], "entry": row, "claim": claim,
                    "receipt": receipt}

        if current_revision == base_revision:
            row["status"] = "已确认"
            row["pending"] = False
            message = (f"{op_name}凭已领取的旧材料 v{base_revision}完成原核对，"
                       f"「{row.get('源名称')}」已确认。")
            receipt = self._receipt(
                row, "完成原核对", op_name, message,
                code="ORIGINAL_CHECK_CONFIRMED",
                claim_id=claim["claim_id"],
                extra={"scope": "original_check", "base_revision": base_revision,
                       "still_valid": True},
            )
            return {"ok": True, "code": "ORIGINAL_CHECK_CONFIRMED", "message": message,
                    "entry": row, "claim": claim, "receipt": receipt}

        row["pending"] = True
        message = (f"{op_name}已凭已领取的旧材料 v{base_revision}完成一次原核对；"
                   f"该来源之后已更正到 v{current_revision} 并附新材料，"
                   "旧核对不覆盖新材料，需从新来源入口另行核对。")
        receipt = self._receipt(
            row, "完成原核对", op_name, message,
            code="ORIGINAL_CHECK_STALE_REVISION",
            claim_id=claim["claim_id"],
            extra={"scope": "original_check_old_material",
                   "base_revision": base_revision,
                   "current_revision": current_revision,
                   "still_valid": True},
        )
        return {"ok": True, "code": "ORIGINAL_CHECK_STALE_REVISION", "message": message,
                "entry": row, "claim": claim, "receipt": receipt}

    def release_claim(self, source_id: int, **kwargs: Any) -> dict[str, Any]:
        """原领取人把原领取退回，等待更正后由接手人重新领取。"""
        with store.edit(self.MODULE):
            return self._release_claim_locked(source_id, **kwargs)

    def _release_claim_locked(
        self,
        source_id: int,
        *,
        claim_id: str | None = None,
        operator_id: str | None = None,
        operator: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        row = store.find(self.MODULE, source_id)
        if row is None:
            return self._not_found(source_id)
        self._ensure_revisit_fields(row)
        op_id, op_name = self._resolve_operator(operator_id, operator)
        claim = self._find_actionable_claim(row, claim_id)
        if claim is None or claim.get("status") != CLAIM_STATUS_ACTIVE:
            receipt = self._receipt(
                row, "退回领取", op_name,
                "没有处于有效领取状态的记录可退回；缓存中的领取标记不能作为退回对象。",
                ok=False, code="NO_ACTIVE_CLAIM",
            )
            return {"ok": False, "code": "NO_ACTIVE_CLAIM", "message": receipt["message"],
                    "entry": row, "claim": None, "receipt": receipt}

        if op_id != "duty" and claim.get("operator_id") not in (op_id, op_name) \
                and claim.get("operator") != op_name:
            receipt = self._receipt(
                row, "退回领取", op_name,
                f"只有原领取人{claim.get('operator')}可以退回原领取。",
                ok=False, code="NOT_CLAIMANT", claim_id=claim.get("claim_id"),
            )
            return {"ok": False, "code": "NOT_CLAIMANT", "message": receipt["message"],
                    "entry": row, "claim": claim, "receipt": receipt}

        base_revision = int(claim.get("base_revision", 1))
        self._finish_claim(
            row, claim, CLAIM_STATUS_RETURNED,
            f"退回原领取（{reason or '等待更正后接手'}）",
        )
        claim = self._canonical_claim(row, claim) or claim
        row["pending"] = True
        message = (f"{op_name}已退回对「{row.get('源名称')}」的原领取"
                   f"（依据旧材料 v{base_revision}），等待更正后的新材料由接手人重新领取。")
        receipt = self._receipt(
            row, "退回领取", op_name, message,
            code="CLAIM_RELEASED",
            claim_id=claim["claim_id"],
            extra={"scope": "release", "base_revision": base_revision,
                   "reason": reason or ""},
        )
        return {"ok": True, "code": "CLAIM_RELEASED", "message": message,
                "entry": row, "claim": claim, "receipt": receipt}

    # ------------------------------------------------------------ 更正/新材料
    def add_correction(self, source_id: int, **kwargs: Any) -> dict[str, Any]:
        """登记一次来源更正并附上可核新材料（模拟断网期间服务端发生的更正）。"""
        with store.edit(self.MODULE):
            return self._add_correction_locked(source_id, **kwargs)

    def _add_correction_locked(
        self,
        source_id: int,
        *,
        material: str,
        revision_note: str | None = None,
        material_url: str | None = None,
        changes: list[str] | None = None,
        operator_id: str | None = None,
        operator: str | None = None,
        as_new_entry: bool = False,
        new_name: str | None = None,
    ) -> dict[str, Any]:
        material = (material or "").strip()
        if not material:
            return {"ok": False, "code": "MATERIAL_REQUIRED",
                    "message": "更正必须另附可核的新材料内容或链接。",
                    "entry": None, "revision": None, "receipt": None, "successor": None}
        row = store.find(self.MODULE, source_id)
        if row is None:
            return self._not_found(source_id)
        self._ensure_revisit_fields(row)
        op_id, op_name = self._resolve_operator(operator_id, operator)
        new_revision = int(row.get("revision", 1)) + 1
        revision = {
            "revision": new_revision,
            "corrected_at": self._now(),
            "note": (revision_note or "来源信息更正并附可核新材料").strip(),
            "material": material,
            "material_url": (material_url or "").strip(),
            "changes": changes or [],
            "operator": op_name,
            "operator_id": op_id,
        }
        row["revisions"].append(revision)
        row["revision"] = new_revision
        row["corrected"] = True
        receipt = self._receipt(
            row,
            "来源更正",
            op_name,
            f"「{row.get('源名称')}」已更正到材料 v{new_revision}，"
            f"另附可核新材料：{material[:60]}",
            code="CORRECTED",
            extra={"scope": "correction", "revision": new_revision},
        )

        successor = None
        if as_new_entry:
            rows = store.rows(self.MODULE)
            new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            successor = {
                "id": new_id,
                "status": "待确认",
                "pending": True,
                "abnormal": False,
                "源名称": (new_name or f"{row.get('源名称')}（更正版 v{new_revision}）"),
                "源类型": row.get("源类型", ""),
                "URL": material_url or row.get("URL", ""),
                "采集频率": row.get("采集频率", ""),
                "负责人": row.get("负责人", ""),
                "是否启用": "是",
                "备注": f"更正后可核新材料：{material}",
                "revision": 1,
                "revisions": [{
                    "revision": 1,
                    "corrected_at": revision["corrected_at"],
                    "note": revision["note"],
                    "material": material,
                    "material_url": revision["material_url"],
                    "changes": changes or [],
                    "operator": op_name,
                    "operator_id": op_id,
                    "based_on": source_id,
                }],
                "claims": [],
                "receipts": [],
                "active_claim": None,
                "corrected": False,
                "correction_of": source_id,
                "correction_revision": new_revision,
            }
            rows.append(successor)
            self._receipt(
                row, "更正生成新来源入口", op_name,
                f"更正材料同时登记为新来源入口 {new_id}「{successor['源名称']}」，"
                "接手人应从该入口领取并核对新材料。",
                extra={"scope": "new_entry", "new_source_id": new_id},
            )
            # 新入口自己也留一条登记回执。
            self._receipt(
                successor, "登记新来源入口", op_name,
                f"由来源 {source_id} 的更正材料 v{new_revision} 生成，等待接手人领取核对。",
                extra={"scope": "new_entry_registered", "correction_of": source_id},
            )

        return {
            "ok": True,
            "code": "CORRECTED",
            "message": f"更正已登记：材料版本 v{new_revision}"
                       + (f"，新来源入口 #{successor['id']}" if successor else ""),
            "entry": row,
            "revision": revision,
            "receipt": receipt,
            "successor": successor,
        }

    # ------------------------------------------------------------ 读取/汇总
    def history(self, source_id: int) -> dict[str, Any] | None:
        row = store.find(self.MODULE, source_id)
        if row is None:
            return None
        self._ensure_revisit_fields(row)
        return {
            "source": row,
            "claims": list(row.get("claims", [])),
            "revisions": list(row.get("revisions", [])),
            "receipts": list(row.get("receipts", [])),
            "active_claim": self._active_claim(row),
        }

    def revisit_summary(self) -> dict[str, Any]:
        """重联网核对用：仍待确认的来源、有效领取、最新回执与仍可执行的动作。"""
        rows = store.rows(self.MODULE)
        sources: list[dict[str, Any]] = []
        receipts: list[dict[str, Any]] = []
        for row in rows:
            self._ensure_revisit_fields(row)
            active = self._active_claim(row)
            current_revision = int(row.get("revision", 1))
            latest_receipt = row["receipts"][-1] if row.get("receipts") else None
            valid_actions: list[str] = []
            warnings: list[str] = []

            if row.get("status") == "已撤回":
                warnings.append(
                    "旧行已撤回：恢复前缓存里的领取/签收不能直接再次提交；"
                    "请查看最新回执，改走更正后的新来源入口。"
                )
            else:
                if active is None:
                    valid_actions.append("领取")
                else:
                    valid_actions.extend(["完成原核对", "退回领取"])
                    base_revision = int(active.get("base_revision", 1))
                    if current_revision > base_revision:
                        warnings.append(
                            f"来源已有更正材料 v{current_revision}，而原领取基于旧材料 "
                            f"v{base_revision}；原核对只覆盖旧材料，新材料需另从新来源入口核对。"
                        )
                if row.get("corrected") and active is None:
                    warnings.append(
                        f"来源已更正到 v{current_revision} 并附新材料，等待接手人领取核对。"
                    )

            if row.get("status") == "已撤回":
                check_state = "已撤回"
            elif active is not None:
                check_state = f"已被{active['operator']}领取（材料 v{active.get('base_revision', 1)}）"
            elif any(c.get("status") == CLAIM_STATUS_DONE for c in row.get("claims", [])):
                done = next(c for c in row["claims"] if c.get("status") == CLAIM_STATUS_DONE)
                if current_revision > int(done.get("base_revision", 1)):
                    check_state = "旧材料原核对已完成；更正新材料待核"
                else:
                    check_state = "已完成原核对"
            elif row.get("corrected"):
                check_state = f"已更正（v{current_revision}），待领取核对"
            else:
                check_state = "未领取/未核对"

            enriched = dict(row)
            enriched.update({
                "check_state": check_state,
                "valid_actions": valid_actions,
                "warnings": warnings,
                "latest_receipt": latest_receipt,
            })
            sources.append(enriched)
            receipts.extend(row.get("receipts", []))

        receipts.sort(
            key=lambda item: (item.get("at", ""), item.get("receipt_id", "")), reverse=True
        )
        return {
            "ok": True,
            "generated_at": self._now(),
            "officers": self.officers(),
            "sources": sources,
            "receipts": receipts[:60],
        }

    # ------------------------------------------------------------ 通用动作扩展
    def _run_action(
        self,
        entry_id: int,
        action: str,
        *,
        operator: str | None = None,
        operator_id: str | None = None,
        note: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        kind = CLAIM_ACTION_KINDS.get(action.strip())
        if kind == "claim":
            result = self._claim_source_locked(
                entry_id, operator_id=operator_id, operator=operator, note=note
            )
            # 通用动作契约以 entry 是否存在表示 ok；业务拒绝时不回传 entry。
            return (result.get("entry") if result.get("ok") else None), result["message"]
        if kind == "release":
            result = self._release_claim_locked(
                entry_id, operator_id=operator_id, operator=operator, reason=note
            )
            return (result.get("entry") if result.get("ok") else None), result["message"]
        if kind == "complete_original":
            result = self._complete_original_locked(
                entry_id, operator_id=operator_id, operator=operator
            )
            return (result.get("entry") if result.get("ok") else None), result["message"]

        entry, message = super()._run_action(
            entry_id,
            action,
            operator=operator,
            operator_id=operator_id,
            note=note,
        )
        if entry is not None:
            _op_id, op_name = self._resolve_operator(operator_id, operator)
            self._ensure_revisit_fields(entry)
            self._receipt(
                entry, action.strip(), op_name, message,
                code="LIFECYCLE_ACTION",
                extra={"scope": "lifecycle", "note": note or ""},
            )
            if action.strip() == "撤回记录":
                active = self._active_claim(entry)
                if active is not None:
                    self._finish_claim(
                        entry, active, CLAIM_STATUS_INVALID, "来源行被撤回，原领取失效"
                    )
                    self._receipt(
                        entry, "领取失效", op_name,
                        f"来源行已撤回，{active['operator']} 的领取 {active['claim_id']} "
                        "随之失效；恢复缓存不能据此再次签收，接手人请凭新回执办理有效动作。",
                        ok=False,
                        code="CLAIM_INVALIDATED_BY_WITHDRAW",
                        claim_id=active["claim_id"],
                    )
        return entry, message
