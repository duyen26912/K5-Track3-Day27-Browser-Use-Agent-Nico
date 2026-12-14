"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure, normalize_dom_text
from harness.runtime.types import Snapshot


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
    extra: Mapping[str, Any] | None = None,
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
        entry: dict[str, Any] = {
            "key": key,
            "value": value,
            "status": "unverified",
            "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
        }
        if extra:
            entry.update(extra)
        uh.append(entry)


def _remove_unverified_stamp(memory: dict[str, Any], stamp_val: str) -> None:
    """Xóa ứng viên mã tem khỏi `unverified_hypotheses` sau khi đã được xác thực mở khóa."""
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        uh[:] = [
            x
            for x in uh
            if not (
                isinstance(x, dict)
                and (x.get("key") == "candidate_stamp" or str(x.get("value") or "") == stamp_val)
            )
        ]


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    if isinstance(memory["verified_facts"], dict):
        memory["verified_facts"][key] = {
            "key": key,
            "value": value,
            "durability": durability,
            "channel": channel,
            "status": status,
            "evidence": ev,
        }


def _protect_carried_dom_facts_on_room_change(memory: dict[str, Any]) -> None:
    """Khi chuyển sang phòng mới (`step_index` đặt lại từ 1), giữ nguyên các sự thật bền đã soát ở phòng trước."""
    vf = memory.get("verified_facts")
    if not isinstance(vf, dict):
        return
    for entry in vf.values():
        if not isinstance(entry, dict):
            continue
        if entry.get("durability") != "durable":
            continue
        ev = entry.get("evidence")
        if entry.get("channel") == "dom_text" or (isinstance(ev, dict) and ev.get("channel") == "dom_text"):
            entry["channel"] = "dom_text_carried"
            if isinstance(ev, dict):
                ev["channel"] = "dom_text_carried"


def _promote_stamp_if_lock_room_completed(memory: dict[str, Any], rooms_completed_len: int, step: int) -> None:
    """Trong lượt chạy thật 4 phòng, khi mở chốt khóa đồng thành công server chuyển thẳng sang màn kế tiếp
    và tăng `progress_log.rooms_completed`. Thăng cấp ứng viên mã tem vừa mở khóa thành sự thật bền."""
    uh = memory.get("unverified_hypotheses")
    if not isinstance(uh, list):
        return
    cand = next((x for x in reversed(uh) if isinstance(x, dict) and x.get("key") == "candidate_stamp"), None)
    if not cand:
        return
    observed_rooms = cand.get("rooms_completed_count")
    if isinstance(observed_rooms, int) and rooms_completed_len > observed_rooms:
        stamp_val = str(cand.get("value") or "").strip()
        if stamp_val:
            _put_verified(
                memory,
                "selected_stamp",
                stamp_val,
                durability="durable",
                channel="lock_confirmed",
                step=step,
            )
            memory["selected_stamp"] = stamp_val
            _remove_unverified_stamp(memory, stamp_val)


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `progress_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    norm_text = normalize_dom_text(text)
    refs = list(snapshot.get("refs") or [])
    alerts = [str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s) for s in (snapshot.get("statuses") or []) if str(s).strip()]
    norm_statuses = " ".join(normalize_dom_text(s) for s in statuses)
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    prog = memory.get("progress_log") if isinstance(memory.get("progress_log"), Mapping) else {}
    rooms_completed = list(prog.get("rooms_completed") or [])
    tried_actions = list(memory.get("tried_actions_log") or prog.get("tried_actions_log") or [])

    # Bảo toàn mã tem nạp sẵn khi chạy lẻ màn giữa chừng (resume_memory / test fixture)
    pre_stamp = str(memory.get("selected_stamp") or "").strip()
    vf_dict = memory["verified_facts"] if isinstance(memory.get("verified_facts"), dict) else {}
    if pre_stamp and not any(
        isinstance(v, dict) and str(v.get("value") or "") == pre_stamp and v.get("status") != "unverified"
        for v in vf_dict.values()
    ):
        _put_verified(
            memory,
            "selected_stamp",
            pre_stamp,
            durability="durable",
            channel="harness_resume",
            step=step,
        )

    if events["room_changed"]:
        memory.pop("_room_playbook", None)
        _protect_carried_dom_facts_on_room_change(memory)

    # Thăng cấp ứng viên mã tem nếu phòng Hộp khóa đồng vừa hoàn tất trên trình duyệt thật
    _promote_stamp_if_lock_room_completed(memory, len(rooms_completed), step)

    # ------------------------------------------------------------------ 3.1 Trích dữ kiện bền từ các tấm cận cảnh đang mở
    # (a) Khay ví / Thẻ ví thành viên: tài khoản nhận cọc & mức cọc quy định
    # Chỉ trích khi thực sự đang mở Khay ví (không khớp nhầm nút nền "Khay ví..." hay cảnh báo lỗi trên Máy thu ngân)
    is_wallet_view = (
        not alerts
        and "sổ giao dịch:" not in norm_text
        and any(
            k in norm_text
            for k in ("thẻ ví thành viên", "số dư đầu phiên", "mức cọc quy định", "tài khoản nhận cọc chính thức")
        )
    )
    if is_wallet_view:
        # Dùng (?:[A-Z](?![a-z])|\d)+ để không nuốt chữ 'C' hoa đứng đầu nút 'Copy' dính liền trong innerText
        acc_seg = r"(?:[A-Z](?![a-z])|\d)+"
        m_recv = re.search(
            rf"[Tt]ài\s+khoản[^:\n]{{0,60}}?[:\s]+({acc_seg}(?:-{acc_seg})+)",
            text,
        ) or re.search(rf"\b(TK-{acc_seg}(?:-{acc_seg})*)", text)
        if m_recv:
            recv_val = m_recv.group(1).strip()
            _put_verified(
                memory,
                "wallet_receiver",
                recv_val,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=recv_val,
            )

        m_amt = re.search(
            r"(?:[Mm]ức\s+cọc\s+quy\s+định|[Ss]ố\s+tiền\s+cọc\s+quy\s+định)\D{0,45}?(\d[\d., ]*\d)",
            text,
        )
        if m_amt:
            raw_amt_sub = m_amt.group(1).strip()
            amt_digits = re.sub(r"\D", "", raw_amt_sub)
            if amt_digits:
                _put_verified(
                    memory,
                    "deposit_amount",
                    amt_digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=raw_amt_sub,
                )

    # (b) Ngăn thẻ đồng: chữ số đầu của tổ hợp khóa
    m_digit = re.search(r"[Nn]găn\s+kệ\s+số\s*:\s*(\d)", text)
    if m_digit:
        _put_verified(
            memory,
            "drawer_digit",
            m_digit.group(1),
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_digit.group(0),
        )

    # (c) Tờ dặn của Bác Thủ Thư: mô tả ấn bản cần tìm trên kệ ảnh
    m_req = re.search(
        r"(?:lấy\s+giúp|nhờ\s+bạn|tìm\s+giúp|rút\s+giúp)[^\n]*:\s*\n+([^\n]+)",
        text,
        re.IGNORECASE,
    )
    if m_req is None and not is_wallet_view and "ngăn kệ số" not in norm_text:
        m_req = re.search(r":\s*\n+([^\n]{12,})\s*\n+[—–-]", text)
    if m_req:
        req_sub = m_req.group(1).strip()
        if req_sub:
            _put_verified(
                memory,
                "librarian_request",
                req_sub,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=req_sub,
            )

    # (d) Hồ sơ ấn bản & Bảng quy chế bảo quản (Buồng Khí Áp): lưu ngay trước khi đóng cận cảnh
    close_ref = next(
        (r for r in refs if isinstance(r, Mapping) and str(r.get("name") or "").startswith("Cất lại:")),
        None,
    )
    close_name_norm = normalize_dom_text(close_ref.get("name")) if isinstance(close_ref, Mapping) else ""
    if "hồ sơ ấn bản" in norm_text or "hồ sơ vật phẩm" in norm_text or "hồ sơ" in close_name_norm:
        m_year = re.search(r"[Nn]ăm\s+xuất\s+bản\s*:?\s*(\d{4})", text)
        if m_year:
            _put_verified(
                memory,
                "publication_year",
                m_year.group(1),
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=m_year.group(0),
            )
        dossier_snip = text[:600].strip()
        if dossier_snip:
            _put_verified(
                memory,
                "artifact_dossier",
                dossier_snip,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=dossier_snip,
            )

    if "quy chế bảo quản" in norm_text or "quy chế" in close_name_norm:
        rules_snip = text[:800].strip()
        if rules_snip:
            _put_verified(
                memory,
                "conservation_rules",
                rules_snip,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=rules_snip,
            )

    # (e) Lưu tổng quát mọi tấm cận cảnh chỉ-đọc khác khi đề ẩn đổi tên đồ vật (trừ cận cảnh sách chứa LC-xx chưa mở khóa)
    has_any_stamp_in_text = bool(re.search(r"\bLC-\d{2,4}\b", text))
    has_interactive_form = any(
        isinstance(r, Mapping) and r.get("role") in ("textbox", "combobox", "checkbox", "radio")
        for r in refs
    )
    if close_ref is not None and not has_any_stamp_in_text and not has_interactive_form and not alerts:
        raw_cu_label = str(close_ref.get("name") or "")[len("Cất lại:"):].strip()
        cu_slug = re.sub(r"\W+", "_", normalize_dom_text(raw_cu_label)).strip("_")[:32]
        cu_snip = text[:700].strip()
        if cu_slug and cu_snip and f"closeup_{cu_slug}" not in (memory.get("verified_facts") or {}):
            _put_verified(
                memory,
                f"closeup_{cu_slug}",
                cu_snip,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=cu_snip,
            )

    # ------------------------------------------------------------------ 3.2 Nhóm A: Mã tem LC-xx (giả thuyết vs mở khóa xác thực)
    combined_unlock_view = f"{norm_text} {norm_statuses}"
    has_locked_marker = bool(
        re.search(r"đang\s+khóa|đang\s+khoá|chưa\s+mở\s+chốt|chưa\s+bật\s+được\s+chốt", norm_text)
    )
    has_unlocked_marker = (not has_locked_marker) and bool(
        re.search(
            r"đã\s+mở(?:\s+khóa|\s+khoá|\s+thành\s+công)?|mở\s+khóa\s+thành\s+công|mở\s+khoá\s+thành\s+công"
            r"|ấn\s+bản\s+đang\s+cầm|thẻ\s+kho\s+xác\s+nhận|xác\s+nhận\s+ấn\s+bản",
            combined_unlock_view,
        )
    )

    if has_unlocked_marker:
        m_st = re.search(r"\b(LC-\d{2,4})\b", " ".join(statuses)) or re.search(r"\b(LC-\d{2,4})\b", text)
        stamp_val = m_st.group(1) if m_st else ""
        if not stamp_val and isinstance(memory.get("unverified_hypotheses"), list):
            cand = next(
                (x for x in reversed(memory["unverified_hypotheses"]) if isinstance(x, dict) and x.get("key") == "candidate_stamp"),
                None,
            )
            if cand:
                stamp_val = str(cand.get("value") or "").strip()
        if stamp_val:
            _put_verified(
                memory,
                "selected_stamp",
                stamp_val,
                durability="durable",
                channel="lock_confirmed",
                step=step,
            )
            memory["selected_stamp"] = stamp_val
            _remove_unverified_stamp(memory, stamp_val)
    else:
        has_combobox = any(isinstance(r, Mapping) and r.get("role") == "combobox" for r in refs)
        is_ledger_view = ("sổ giao dịch" in norm_text and "mã phiếu" in norm_text) or (
            "trạng thái" in norm_text and "mã phiếu" in norm_text
        )
        found_stamps = list(dict.fromkeys(re.findall(r"\b(LC-\d{2,4})\b", text)))
        is_book_closeup = (not has_combobox) and (not is_ledger_view) and (has_locked_marker or len(found_stamps) == 1)
        if is_book_closeup and found_stamps:
            stamp_val = found_stamps[0]
            _put_unverified(
                memory,
                "candidate_stamp",
                stamp_val,
                step=step,
                exact_text=stamp_val,
                channel="dom_text",
                extra={"rooms_completed_count": len(rooms_completed)},
            )

    # ------------------------------------------------------------------ 3.3 Nhóm D: Hạn dùng trạng thái biểu mẫu (ephemeral)
    form_controls = [
        r
        for r in refs
        if isinstance(r, Mapping)
        and r.get("role") in ("textbox", "combobox", "checkbox", "radio")
        and r.get("autocomplete") != "one-time-code"
    ]
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in form_controls)
    explicit_rebuild_event = bool(
        events["form_rebuilt"]
        or events["alert_appeared"]
        or (isinstance(ctx, Mapping) and ctx.get("form_rebuilt"))
    )
    untracked_broken_form = (not memory.get("_form_tracking_active")) and bool(alerts or has_aria_invalid)

    if explicit_rebuild_event or untracked_broken_form:
        memory["_form_tracking_active"] = True
        memory["_form_dirty"] = True
        memory["_form_rebuilt_log_len"] = len(tried_actions)
        if isinstance(memory.get("verified_facts"), dict):
            for entry in memory["verified_facts"].values():
                if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                    entry["status"] = "needs_reverify"
        _put_verified(
            memory,
            "form_state",
            "form_needs_refill",
            durability="ephemeral",
            channel="page_event",
            step=step,
            status="needs_reverify",
        )
    elif memory.get("_form_dirty"):
        status_cleared = any(
            re.search(
                r"đã\s+điền\s+lại|điền\s+lại\s+đầy\s+đủ|cho\s+phép\s+gửi\s+lại|chưa\s+có\s+biên\s+lai\s+paid",
                s,
                re.IGNORECASE,
            )
            for s in statuses
        )
        clean_form_visible = bool(form_controls) and not alerts and not has_aria_invalid
        rebuilt_idx = int(memory.get("_form_rebuilt_log_len") or 0)
        filled_fps = {
            str(a.get("fingerprint") or "")
            for a in tried_actions[rebuilt_idx:]
            if isinstance(a, Mapping)
            and a.get("ok") is True
            and a.get("action_type") in ("fill_ref", "select_ref", "check_ref")
        }
        required_fps = {str(c.get("fingerprint") or "") for c in form_controls if c.get("fingerprint")}
        all_controls_refilled = bool(required_fps) and required_fps.issubset(filled_fps)

        if status_cleared or clean_form_visible or all_controls_refilled:
            memory["_form_dirty"] = False
            memory["_form_tracking_active"] = False
            _put_verified(
                memory,
                "form_state",
                "form_ready",
                durability="ephemeral",
                channel="action_confirmed",
                step=step,
                status="verified_active",
            )

    return memory
