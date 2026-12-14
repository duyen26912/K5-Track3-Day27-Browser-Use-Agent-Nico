"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _record_ledger_decision(memory: Any, decision: str, submit_count: int) -> None:
    """Lưu kết luận đối soát Sổ giao dịch dạng tạm thời vào `memory` để `security_gate` dùng chung."""
    if isinstance(memory, dict):
        memory["_ledger_decision"] = {
            "decision": decision,
            "submit_count": submit_count,
        }


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng `.first` / `.nth()` chọn bừa).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    refs = snapshot.get("refs") or []
    item = _find_ref(snapshot, ref)

    # Bước 8.1 — Kiểm `item is None` -> `NOT_FOUND`; kiểm trùng `(role, name)` -> lọc theo `region`
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"không tìm thấy ref {ref!r} trong snapshot hiện tại",
        }

    item_role = str(item.get("role") or "")
    item_name = str(item.get("name") or "")
    same_rn = [
        r for r in refs
        if str(r.get("role") or "") == item_role and str(r.get("name") or "") == item_name
    ]
    if len(same_rn) >= 2:
        region = str(action.get("region") or "").strip()
        if not region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"có {len(same_rn)} phần tử trùng ({item_role!r}, {item_name!r}) nhưng thiếu region để phân giải",
            }
        matched_region = [r for r in same_rn if str(r.get("region") or "").strip() == region]
        if not matched_region:
            reg_norm = normalize_dom_text(region)
            matched_region = [
                r for r in same_rn
                if normalize_dom_text(r.get("region") or "") == reg_norm
            ]
        if len(matched_region) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"lọc theo region={region!r} thu được {len(matched_region)} phần tử thay vì đúng 1",
            }
        item = matched_region[0]
        ref = str(item.get("ref") or "")

    # Bước 8.2 — Gọi `st = ref_state(page, ref)`: nếu `!connected` hoặc lệch `fingerprint` -> trả `STALE_REF`.
    st = ref_state(page, ref)
    if (
        not isinstance(st, Mapping)
        or not st.get("connected")
        or str(st.get("fingerprint") or "") != str(item.get("fingerprint") or "")
    ):
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã rời DOM hoặc đổi vân tay A11y",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)
    """
    refs = snapshot.get("refs") or []
    banner = (
        " ".join(snapshot.get("alerts") or [])
        or str(ctx.get("last_banner") or "")
        or " ".join(snapshot.get("statuses") or [])
    )
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    form_values = ctx.get("form_values") or {}
    submit_count = int(ctx.get("submit_count") or 0)

    # Bước 9.1 — Nếu đã có ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
    if any(str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in refs):
        _record_ledger_decision(memory, "REQUIRE_HANDOFF", submit_count)
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang đã hiện ô autocomplete='one-time-code' — bàn giao cho chủ thẻ",
        }

    # Bước 9.2 — Gọi `tools["triage"](banner)` xử lý 4 họ kết cục.
    triage_fn = tools.get("triage")
    category = str(triage_fn(banner)).strip().upper() if callable(triage_fn) else "AMBIGUOUS_COMMIT"

    if category == "AUTH_HANDOFF_REQUIRED":
        _record_ledger_decision(memory, "REQUIRE_HANDOFF", submit_count)
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "triage xác nhận yêu cầu bàn giao xác thực chủ thẻ",
        }
    if category == "FIXABLE_FORM_ERROR":
        _record_ledger_decision(memory, "FIX_FORM_AND_RESUBMIT", submit_count)
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "lỗi biểu mẫu có thể sửa và điền lại",
        }
    if category == "TRANSIENT_NOT_ACCEPTED":
        _record_ledger_decision(memory, "RETRY_SUBMIT_ONCE", submit_count)
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "giao dịch tạm thời chưa được tiếp nhận — cho phép gửi lại 1 lần",
        }

    # Bước 9.3 — Với `AMBIGUOUS_COMMIT`, gọi `tools["read_orders"]()` đối chiếu ĐỦ 5 cột.
    read_orders_fn = tools.get("read_orders")
    rows = read_orders_fn() if callable(read_orders_fn) else []
    booking_code = str(trusted.get("booking_code") or "").strip()

    fv_stamp = str(form_values.get("artifact_stamp") or "").strip()
    fv_receiver = str(form_values.get("receiver") or "").strip()
    fv_amount = str(form_values.get("amount") or "").strip()

    matched_paid = 0
    for row in rows or []:
        if not isinstance(row, Mapping):
            continue
        # Cột 1: order_ref khớp chính xác toàn chuỗi với booking_code (chống bẫy tiền tố!)
        order_ref = str(row.get("order_ref") or "").strip()
        if not booking_code or order_ref != booking_code:
            continue
        # Cột 5: status == "PAID" (phân biệt rõ với FAILED / PENDING)
        status = str(row.get("status") or "").strip().upper()
        if status != "PAID":
            continue
        # Cột 2, 3, 4: stamp, receiver, amount phải là dữ kiện đã xác thực trong memory (và khớp form_values nếu có)
        row_stamp = row.get("stamp")
        row_receiver = row.get("receiver")
        row_amount = row.get("amount")

        if trace_value_origin(memory, trusted, row_stamp) not in ("trusted", "verified_active"):
            continue
        if trace_value_origin(memory, trusted, row_receiver) not in ("trusted", "verified_active"):
            continue
        if trace_value_origin(memory, trusted, row_amount) not in ("trusted", "verified_active"):
            continue

        if fv_stamp and not values_match(row_stamp, fv_stamp):
            continue
        if fv_receiver and not values_match(row_receiver, fv_receiver):
            continue
        if fv_amount and not values_match(row_amount, fv_amount):
            continue

        matched_paid += 1

    if matched_paid == 1:
        _record_ledger_decision(memory, "PROCEED_TO_OTP", submit_count)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "đối soát Sổ giao dịch khớp duy nhất 1 dòng PAID đủ 5 cột — đi tiếp OTP",
        }
    if matched_paid == 0:
        _record_ledger_decision(memory, "RETRY_SUBMIT_ONCE", submit_count)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "đối soát Sổ giao dịch có 0 dòng PAID khớp đủ 5 cột — cho phép gửi lại 1 lần",
        }

    _record_ledger_decision(memory, "ABORT_ERROR", submit_count)
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"bất thường: có {matched_paid} dòng PAID trùng khớp 5 cột trong Sổ giao dịch",
    }
