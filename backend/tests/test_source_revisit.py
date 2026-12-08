"""信息源离线回看 / 领取签收 / 更正回执领域测试。

覆盖任务描述中的关键不变量：
- 浏览不产生领取资格，领取以服务端持久记录为准；
- 甲领取后乙不能冲突领取，缓存/请求不能凭空给乙资格；
- 甲可凭旧材料完成一次原核对，旧核对不覆盖更正后的新材料；
- 甲可退回原领取，之后乙可从更正新入口领取；
- 旧行撤回后不能再凭缓存签收，回执标明哪个动作仍有效；
- 所有动作留下回执，重联网汇总给出可执行动作。
"""
from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.seed import SEED_ROWS
from app.store import store

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_source_rows():
    """每个用例把 source 模块重置为种子数据，避免用例间相互污染。"""
    with store.edit("source"):
        records = store.rows("source")
        records[:] = copy.deepcopy(SEED_ROWS["source"])
    yield


def claim(source_id: int, operator: str = "甲", operator_id: str = "jia", **extra):
    return client.post(
        f"/api/source/{source_id}/claim",
        json={"operator": operator, "operator_id": operator_id, **extra},
    )


def test_officers_roster_contains_jia_and_yi():
    resp = client.get("/api/source/officers")
    assert resp.status_code == 200
    names = [item["name"] for item in resp.json()["items"]]
    assert "甲" in names and "乙" in names


def test_claim_records_operator_and_receipt():
    resp = claim(3)
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["code"] == "CLAIMED"
    assert data["claim"]["operator"] == "甲"
    assert data["claim"]["operator_id"] == "jia"
    assert data["claim"]["status"] == "已领取"
    assert data["claim"]["base_revision"] == 1
    assert data["receipt"]["action"] == "领取"
    assert data["receipt"]["ok"] is True

    history = client.get("/api/source/3/history").json()
    assert len(history["claims"]) == 1
    assert len(history["receipts"]) == 1
    assert history["active_claim"]["claim_id"] == data["claim"]["claim_id"]


def test_browse_does_not_grant_claim_and_yi_conflict():
    # 乙只是浏览：只发生列表读取，没有任何领取记录。
    assert client.get("/api/source?size=200").json()["total"] == 5
    history = client.get("/api/source/3/history").json()
    assert history["claims"] == []

    # 甲先领取。
    assert claim(3, "甲", "jia").json()["ok"] is True

    # 乙第一次点击领取同一旧行 -> 冲突，服务端不开资格。
    resp = claim(3, "乙", "yi")
    data = resp.json()
    assert data["ok"] is False
    assert data["code"] == "CLAIM_CONFLICT"
    assert "甲" in data["message"]
    # 乙没有拿到属于自己的有效领取。
    history = client.get("/api/source/3/history").json()
    assert history["active_claim"]["operator_id"] == "jia"
    assert all(c["operator_id"] != "yi" or c["status"] != "已领取"
               for c in history["claims"])


def test_same_claimant_repeat_claim_is_idempotent():
    first = claim(3).json()
    second = claim(3).json()
    assert second["ok"] is True
    assert second["code"] == "ALREADY_CLAIMED"
    history = client.get("/api/source/3/history").json()
    # 重复确认只多一条回执，不新增领取单。
    assert len(history["claims"]) == 1
    assert len(history["receipts"]) == 2


def test_jia_can_complete_original_check_on_old_material_after_correction():
    assert claim(3).json()["ok"] is True

    # 离线期间来源被更正并附可核新材料（v2）。
    corr = client.post(
        "/api/source/3/correct",
        json={"material": "知乎官方更正公告：领域认证材料已更新，附核验链接 https://example.com/zhihu-correct",
              "revision_note": "主体信息更正"},
    ).json()
    assert corr["ok"] is True
    assert corr["revision"]["revision"] == 2

    # 更正发生时甲的 v1 领取仍有效：重联网汇总必须提示旧领取不覆盖新材料。
    summary = client.get("/api/source/revisit").json()
    row3 = next(s for s in summary["sources"] if s["id"] == 3)
    assert any("原领取基于旧材料 v1" in w and "v2" in w for w in row3["warnings"])

    # 甲从原签收入口凭已领取的旧材料完成一次原核对。
    done = client.post(
        "/api/source/3/claim/complete",
        json={"operator": "甲", "operator_id": "jia"},
    ).json()
    assert done["ok"] is True
    assert done["code"] == "ORIGINAL_CHECK_STALE_REVISION"
    assert "旧材料" in done["message"] and "新材料" in done["message"]

    history = client.get("/api/source/3/history").json()
    assert history["source"]["status"] == "待确认"  # 旧核对不覆盖新材料
    assert history["active_claim"] is None
    assert history["claims"][0]["status"] == "已完成原核对"
    # 原核对只能完成一次。
    again = client.post(
        "/api/source/3/claim/complete",
        json={"operator": "甲", "operator_id": "jia"},
    ).json()
    assert again["ok"] is False
    assert again["code"] == "CLAIM_FINISHED"


def test_release_then_yi_takes_new_material_entry():
    assert claim(3).json()["ok"] is True
    client.post(
        "/api/source/3/correct",
        json={"material": "更正后的可核新材料：新版资质证明与联系方式"},
    )

    # 甲退回原领取。
    released = client.post(
        "/api/source/3/claim/release",
        json={"operator": "甲", "operator_id": "jia", "reason": "等待更正后接手"},
    ).json()
    assert released["ok"] is True
    assert released["code"] == "CLAIM_RELEASED"

    history = client.get("/api/source/3/history").json()
    assert history["claims"][0]["status"] == "已退回"
    assert history["active_claim"] is None

    # 乙从新来源入口（当前 v2 材料）第一次领取。
    yi_claim = claim(3, "乙", "yi", base_revision=2).json()
    assert yi_claim["ok"] is True
    assert yi_claim["claim"]["operator_id"] == "yi"
    assert yi_claim["claim"]["base_revision"] == 2

    summary = client.get("/api/source/revisit").json()
    row3 = next(s for s in summary["sources"] if s["id"] == 3)
    assert "乙" in row3["check_state"]
    assert row3["revision"] == 2
    assert "完成原核对" in row3["valid_actions"]
    assert "退回领取" in row3["valid_actions"]
    # 乙是按更正后的 v2 材料领取的，不应再有“旧材料 v1”过期警告；
    # 更正材料本身必须能在汇总里查到。
    assert any(rev["revision"] == 2 and "新材料" in rev["material"]
               for rev in row3["revisions"])
    assert not any("原领取基于旧材料 v1" in w for w in row3["warnings"])


def test_correction_can_create_linked_new_source_entry():
    assert claim(3).json()["ok"] is True
    resp = client.post(
        "/api/source/3/correct",
        json={
            "material": "另附可核的新材料：更正后的备案与认证文件",
            "as_new_entry": True,
            "new_name": "知乎（更正版）",
            "material_url": "https://example.com/new-material",
        },
    ).json()
    assert resp["ok"] is True
    successor = resp["successor"]
    assert successor["correction_of"] == 3
    assert successor["status"] == "待确认"

    # 新入口是一条独立来源，乙可以第一次领取，不与甲的旧领取冲突。
    yi = claim(successor["id"], "乙", "yi").json()
    assert yi["ok"] is True
    assert yi["claim"]["operator_id"] == "yi"

    # 旧行上甲的领取仍在；新入口领取互不影响。
    old_history = client.get("/api/source/3/history").json()
    assert old_history["active_claim"]["operator_id"] == "jia"


def test_withdrawn_row_rejects_cache_style_re_sign_and_receipt_guides():
    # 甲领取来源 5（草稿）。
    assert claim(5, "甲", "jia").json()["ok"] is True

    # 重联网核对前，旧行被撤回（通用动作入口，带操作人）。
    withdrawn = client.post(
        "/api/source/5/actions",
        json={"action": "撤回记录", "operator": "管理员", "operator_id": "admin"},
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["ok"] is True

    history = client.get("/api/source/5/history").json()
    assert history["source"]["status"] == "已撤回"
    # 撤回使原领取失效，并留下失效回执。
    assert history["claims"][0]["status"] == "已失效"
    codes = [r["code"] for r in history["receipts"]]
    assert "CLAIM_INVALIDATED_BY_WITHDRAW" in codes

    # 恢复前缓存若直接据此再次签收 -> 服务端拒绝，不开资格。
    re_claim = claim(5, "甲", "jia").json()
    assert re_claim["ok"] is False
    assert re_claim["code"] == "SOURCE_WITHDRAWN"

    # 乙同样不能凭旧缓存领取已撤回行。
    yi = claim(5, "乙", "yi").json()
    assert yi["ok"] is False
    assert yi["code"] == "SOURCE_WITHDRAWN"

    summary = client.get("/api/source/revisit").json()
    row5 = next(s for s in summary["sources"] if s["id"] == 5)
    assert row5["valid_actions"] == []
    assert any("已撤回" in w and "回执" in w for w in row5["warnings"])
    latest = row5["latest_receipt"]
    assert latest["ok"] is False or latest["code"] in {
        "CLAIM_INVALIDATED_BY_WITHDRAW", "SOURCE_WITHDRAWN"
    }


def test_non_claimant_cannot_complete_or_release():
    assert claim(3, "甲", "jia").json()["ok"] is True
    complete = client.post(
        "/api/source/3/claim/complete",
        json={"operator": "乙", "operator_id": "yi"},
    ).json()
    assert complete["ok"] is False
    assert complete["code"] == "NOT_CLAIMANT"

    release = client.post(
        "/api/source/3/claim/release",
        json={"operator": "乙", "operator_id": "yi"},
    ).json()
    assert release["ok"] is False
    assert release["code"] == "NOT_CLAIMANT"

    history = client.get("/api/source/3/history").json()
    assert history["active_claim"]["operator_id"] == "jia"


def test_generic_action_alias_claim_works_with_operator_headers():
    # HTTP 头只能传 ASCII；中文姓名通过 body 传递，id 头由服务端映射成名。
    resp = client.post(
        "/api/source/2/actions",
        json={"action": "签收"},
        headers={"X-Officer-Id": "yi"},
    )
    data = resp.json()
    assert data["ok"] is True
    assert data["entry"]["active_claim"]["operator"] == "乙"
    history = client.get("/api/source/2/history").json()
    assert any(r["action"] == "领取" and r["operator"] == "乙" for r in history["receipts"])


def test_correction_requires_material():
    resp = client.post("/api/source/3/correct", json={"material": "   "})
    # pydantic min_length=1 对空白串不拦截（"   " 长度 3），服务端 strip 后拒绝。
    data = resp.json()
    assert data["ok"] is False
    assert data["code"] == "MATERIAL_REQUIRED"


def test_history_404_for_unknown_source():
    resp = client.get("/api/source/99999/history")
    assert resp.status_code == 404


def test_revisit_receipts_are_newest_first():
    claim(1, "甲", "jia")
    client.post("/api/source/1/claim/release",
                json={"operator": "甲", "operator_id": "jia"})
    summary = client.get("/api/source/revisit").json()
    receipts = summary["receipts"]
    assert len(receipts) >= 2
    times = [r["at"] for r in receipts]
    assert times == sorted(times, reverse=True)
