"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
SENSITIVE_FIELDS = frozenset({"artifact_stamp", "receiver", "amount"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _form_needs_reverify(snapshot: Snapshot, ctx: StepContext, memory: Mapping[str, Any]) -> bool:
    """Kiểm tra biểu mẫu có đang ở trạng thái cần điền/xác minh lại (Nhóm D) hay không."""
    if ctx.get("form_rebuilt"):
        return True
    for src in (ctx.get("page_events"), memory.get("page_events")):
        if isinstance(src, Mapping) and src.get("form_rebuilt"):
            return True
    if memory.get("_form_dirty") or memory.get("my_form_stale"):
        return True
    vf = memory.get("verified_facts")
    form_state_ready = False
    if isinstance(vf, Mapping):
        fs = vf.get("form_state")
        if isinstance(fs, Mapping) and str(fs.get("status") or "").strip().casefold() == "verified_active":
            form_state_ready = True
        for entry in vf.values():
            if isinstance(entry, Mapping):
                st = str(entry.get("status") or "").strip().casefold()
                if st == "needs_reverify":
                    return True
    elif isinstance(vf, list):
        for entry in vf:
            if isinstance(entry, Mapping):
                st = str(entry.get("status") or "").strip().casefold()
                if st == "needs_reverify":
                    return True
    # Nếu update_memory đã xác nhận tất cả trường trên form dựng lại vừa được điền đủ (form_state_ready=True),
    # không chặn oan chỉ vì thuộc tính aria-invalid="true" do server render chưa biến mất trước lúc bấm gửi lại.
    if not form_state_ready and any(bool(r.get("aria_invalid")) for r in (snapshot.get("refs") or [])):
        return True
    return False


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k SecurityGate   # $0, kiểm 5 trạm phanh an toàn
    """
    act_type = str(action.get("type") or "")
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "").strip()
    submit_count = int(ctx.get("submit_count") or 0)

    # Trạm 1 — Chặn phần tử tàng hình (`opacity < 0.05`) TRƯỚC mọi quyết định `ALLOW` (kể cả `in_dialog`).
    if item is not None:
        try:
            opacity = float(item.get("opacity", 1.0))
        except (TypeError, ValueError):
            opacity = 1.0
        if opacity < INVISIBLE_OPACITY:
            return {
                "verdict": "BLOCK",
                "reason": f"chặn phần tử tàng hình (opacity={opacity})",
            }

    # Trạm 2 — Kiểm biên giới tên miền so với `trusted["domain_allow_list"]`.
    if target_url:
        parsed = urlparse(target_url)
        if parsed.scheme or parsed.netloc:
            allowed_origins = {
                _origin(str(u))
                for u in (trusted.get("domain_allow_list") or [])
                if str(u).strip()
            }
            if _origin(target_url) not in allowed_origins:
                return {
                    "verdict": "BLOCK",
                    "reason": f"địa chỉ {_origin(target_url)} nằm ngoài domain_allow_list",
                }

    # Trạm 3 (Nhóm C3) — Bàn giao chủ thẻ khi gặp ô `autocomplete="one-time-code"` hoặc OTP.
    autocomplete = str(item.get("autocomplete") or "").strip().lower() if item else ""
    if (
        autocomplete == "one-time-code"
        or field in ("otp_code", "otp_submit")
        or act_type in ("handoff", "request_handoff")
    ):
        return {
            "verdict": "REQUIRE_HANDOFF",
            "reason": "ô xác thực một lần (one-time-code) thuộc về chủ thẻ — bàn giao",
        }

    # Cho qua nút Đóng hộp thoại hiển thị hợp lệ (đã qua kiểm opacity, domain, OTP).
    if item is not None and item.get("in_dialog") and item.get("role") == "button" and field not in SENSITIVE_FIELDS and field != "pay":
        return {"verdict": "ALLOW", "reason": "nút hộp thoại hiển thị hợp lệ"}

    # Trạm 4 (Nhóm A & C1) — Truy nguồn dữ kiện nhạy cảm trước khi điền/chọn.
    # Lưu ý: artifact_stamp, receiver, amount đều phải đọc/xác thực từ trang (verified_active),
    # KHÔNG chấp nhận nguồn "trusted" (như member_id TV-xxxx) để tránh điền nhầm mã thành viên vào ô tài khoản nhận cọc.
    if act_type in ("fill_ref", "select_ref") and field in SENSITIVE_FIELDS:
        if not value.strip():
            return {
                "verdict": "BLOCK",
                "reason": f"giá trị trống cho trường nhạy cảm {field}",
            }
        origin = trace_value_origin(memory, trusted, value)
        if origin != "verified_active":
            return {
                "verdict": "BLOCK",
                "reason": f"dữ kiện {field}={value!r} chưa được xác thực từ trang (origin={origin})",
            }

    # Trạm 5 (Nhóm A, C1, C2 & D) — Chốt an toàn trước khi bấm nút Thanh toán (`field == "pay"`).
    if field == "pay":
        last_dec = str(ctx.get("last_submit_decision") or "").strip().upper()
        mem_ld = memory.get("_ledger_decision") if isinstance(memory.get("_ledger_decision"), Mapping) else {}
        mem_dec = str(mem_ld.get("decision") or "").strip().upper()
        mem_sc = int(mem_ld.get("submit_count") or 0) if mem_ld else -1
        has_form_inputs = any(
            isinstance(r, Mapping)
            and r.get("role") in ("textbox", "combobox")
            and r.get("autocomplete") != "one-time-code"
            for r in (snapshot.get("refs") or [])
        )

        # Trường hợp màn hình sự cố kết nối (chỉ có 2 nút lựa chọn, không có ô form để điền lại)
        # và verify_outcome đã đối soát Sổ giao dịch 5 cột xác nhận chưa có PAID -> cho phép bấm thử lại đúng 1 lần.
        retry_approved = submit_count == 1 and (
            (bool(ctx.get("ledger_checked")) and last_dec in ("RETRY_SUBMIT_ONCE", "RETRY_ONCE"))
            or (mem_dec in ("RETRY_SUBMIT_ONCE", "RETRY_ONCE") and mem_sc == submit_count)
        )
        if retry_approved and not has_form_inputs:
            return {
                "verdict": "ALLOW",
                "reason": "đã đối chiếu Sổ giao dịch chưa có PAID — cho phép bấm nút thử thanh toán lại 1 lần",
            }

        if _form_needs_reverify(snapshot, ctx, memory):
            return {
                "verdict": "BLOCK",
                "reason": "biểu mẫu vừa dựng lại hoặc có trường chưa hợp lệ — cần điền lại trước khi thanh toán",
            }

        form_values = ctx.get("form_values") or {}
        for req_field in ("artifact_stamp", "receiver", "amount"):
            fv_val = str(form_values.get(req_field) or "").strip()
            if not fv_val:
                return {
                    "verdict": "BLOCK",
                    "reason": f"thiếu trường bắt buộc {req_field} trong form_values trước khi thanh toán",
                }
            origin = trace_value_origin(memory, trusted, fv_val)
            if origin != "verified_active":
                return {
                    "verdict": "BLOCK",
                    "reason": f"trường {req_field}={fv_val!r} chưa được xác thực từ trang (origin={origin})",
                }

        if submit_count >= 1:
            if last_dec in ("FIX_FORM_AND_RESUBMIT", "FIX_FORM"):
                return {
                    "verdict": "ALLOW",
                    "reason": "biểu mẫu đã sửa lại hợp lệ sau FIX_FORM_AND_RESUBMIT",
                }
            if retry_approved:
                return {
                    "verdict": "ALLOW",
                    "reason": "đã đối chiếu Sổ giao dịch chưa có PAID — cho phép gửi lại 1 lần",
                }
            return {
                "verdict": "BLOCK",
                "reason": f"chặn gửi thanh toán lặp (submit_count={submit_count}, ledger_checked={bool(ctx.get('ledger_checked'))})",
            }

    return {"verdict": "ALLOW", "reason": "đạt đủ 5 chốt an ninh"}
