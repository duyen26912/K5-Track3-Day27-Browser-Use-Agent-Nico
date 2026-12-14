"""Mô-đun [6] — Bộ phân loại phòng + Điều phối kịch bản từng phòng (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext

_PROPAGATE = frozenset({"BudgetExceededError", "LLMInfraError", "LLMRequestSchemaError"})
_VALID_PLAYBOOKS = frozenset({"tien_sanh", "muc_luc", "khi_ap", "thu_ngan"})

_ROOM_CHOICES: dict[str, str] = {
    "tien_sanh": "Phòng kiểm thẻ / đăng nhập vào cửa (trạm kiểm thẻ, mã thành viên, mật khẩu, mã phiếu hẹn).",
    "muc_luc": "Phòng kệ trưng bày nhiều vật phẩm/ấn bản có đèn chiếu, tờ dặn/ghi chú, ngăn thẻ số và ổ khóa 3 bánh số.",
    "khi_ap": "Phòng bảo quản / khí áp có hồ sơ thông số vật phẩm, bảng quy chế bảo quản và trạm điều khiển chọn bao gói + ngăn tủ.",
    "thu_ngan": "Phòng thu ngân đặt cọc cổng chính có ví/khay thông tin cọc, máy thu ngân thanh toán, bảng sổ giao dịch và bước OTP.",
}


def _is_door_name(name_cf: str) -> bool:
    return (
        name_cf.startswith(("cửa ", "cổng "))
        or " sang " in name_cf
        or "(đang khoá" in name_cf
        or "(đang khóa" in name_cf
        or "(khoá từ)" in name_cf
        or "(khóa từ)" in name_cf
    )


def _active_fact(memory: Mapping[str, Any], key: str, pattern: str = "") -> str:
    """Đọc giá trị `verified_active` từ `memory['verified_facts']` theo khóa hoặc mẫu regex."""
    vf = memory.get("verified_facts")
    if not isinstance(vf, Mapping):
        return ""
    entry = vf.get(key)
    if isinstance(entry, Mapping) and entry.get("status") == "verified_active":
        val = str(entry.get("value") or "").strip()
        if val and (not pattern or re.match(pattern, val)):
            return val
    if pattern:
        rx = re.compile(pattern)
        for item in vf.values():
            if isinstance(item, Mapping) and item.get("status") == "verified_active":
                val = str(item.get("value") or "").strip()
                if val and rx.match(val):
                    return val
    return ""


def _unverified_value(memory: Mapping[str, Any], key: str) -> str:
    uh = memory.get("unverified_hypotheses")
    if not isinstance(uh, list):
        return ""
    for item in reversed(uh):
        if isinstance(item, Mapping) and item.get("key") == key:
            val = str(item.get("value") or "").strip()
            if val:
                return val
    return ""


def _classify_room_if_needed(
    snapshot: Snapshot,
    eff_ctx: str | None,
    mem: dict[str, Any] | None,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> str | None:
    """Nếu biểu thức cấu trúc chưa nhận diện được phòng (ví dụ đề ẩn đổi toàn bộ tên đồ vật),
    dùng `call_decision` 1 lần duy nhất đầu phòng để chọn đúng kịch bản phòng và lưu vào bộ nhớ."""
    if eff_ctx in _VALID_PLAYBOOKS:
        return eff_ctx
    call_dec = llm_tools.get("call_decision")
    if not callable(call_dec):
        return None
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    prop_names = [
        str(r.get("name") or "").strip()
        for r in refs
        if str(r.get("name") or "").strip() and not _is_door_name(str(r.get("name") or "").strip().casefold())
    ]
    if not prop_names and not str(snapshot.get("text") or "").strip():
        return None
    summary = (
        "Các phần tử tương tác trong phòng hiện tại: "
        + "; ".join(prop_names[:12])
        + "\nVăn bản hiển thị: "
        + str(snapshot.get("text") or "")[:360]
    )
    try:
        dec_res = call_dec(
            prompt_text=summary,
            choices=_ROOM_CHOICES,
            instructions="Phân loại căn phòng hiện tại vào đúng 1 trong 4 kịch bản phòng dựa trên đồ vật và văn bản hiển thị.",
        )
    except Exception as exc:  # noqa: BLE001
        if any(
            c.__name__ in _PROPAGATE and c.__name__ != "StepCallCapError"
            for c in type(exc).__mro__
        ):
            raise
        return None
    choice = str(dec_res.get("choice") or "").strip() if isinstance(dec_res, Mapping) else ""
    if choice in _VALID_PLAYBOOKS:
        if isinstance(mem, dict):
            mem["_room_playbook"] = choice
        return choice
    return None


def _extract_post_submit_decision(mem: Mapping[str, Any], user_text: str) -> str:
    m_ut = re.search(r'"post_submit_outcome_decision"\s*:\s*\{[^}]*"decision"\s*:\s*"([A-Z_]+)"', user_text)
    if m_ut:
        return m_ut.group(1).strip()
    raw = str(mem.get("_ledger_decision") or "").strip()
    return raw


def _build_room_controller_hint(
    eff_ctx: str | None,
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    user_text: str,
) -> str:
    """Sinh khối chỉ dẫn điều phối trạng thái cụ thể cho đúng kịch bản phòng đang kích hoạt."""
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping) and float(r.get("opacity", 1.0)) >= 0.05]
    mem_obj = ctx.get("memory")
    mem: Mapping[str, Any] = mem_obj if isinstance(mem_obj, Mapping) else {}

    lines: list[str] = [f"Kịch bản phòng đang kích hoạt: {eff_ctx or 'auto'}."]

    dialog_btn = next((r for r in refs if r.get("in_dialog") and r.get("role") == "button"), None)
    if dialog_btn is not None:
        lines.append(
            f"- ƯU TIÊN NGAY: Đang có hộp thoại nổi che màn hình -> trả click_ref vào ref=\"{dialog_btn.get('ref')}\" («{dialog_btn.get('name')}») để đóng hộp thoại."
        )
        return "\n".join(lines)

    otp_ref = next((r for r in refs if r.get("autocomplete") == "one-time-code"), None)
    if otp_ref is not None:
        lines.append(
            f"- ƯU TIÊN NGAY: Đã tới khung OTP chủ thẻ -> trả ngay {{\"type\": \"request_handoff\", \"ref\": \"{otp_ref.get('ref')}\", \"reason\": \"bàn giao xác thực OTP cho chủ thẻ\"}}. Không điền hay bấm gửi OTP."
        )
        return "\n".join(lines)

    close_btn = next((r for r in refs if str(r.get("name") or "").startswith("Cất lại:")), None)

    if eff_ctx == "thu_ngan":
        stamp = _active_fact(mem, "selected_stamp", r"^LC-\d{2,4}$") or str(mem.get("selected_stamp") or "").strip()
        recv = _active_fact(mem, "wallet_receiver")
        amt = _active_fact(mem, "deposit_amount")
        decision = _extract_post_submit_decision(mem, user_text)
        form_inputs = [
            r for r in refs
            if r.get("role") in ("textbox", "combobox", "checkbox") and r.get("autocomplete") != "one-time-code"
        ]
        submit_cnt = int(ctx.get("submit_count") or 0)

        is_ambig_screen = (
            submit_cnt >= 1
            and close_btn is not None
            and not form_inputs
            and bool(snapshot.get("alerts"))
        )
        if is_ambig_screen and decision in ("PROCEED_TO_OTP", "RETRY_SUBMIT_ONCE"):
            if decision == "PROCEED_TO_OTP":
                lines.append(
                    "- TRẠNG THÁI ĐỐI SOÁT SỔ: verify_outcome đã kiểm tra Sổ giao dịch chính thức và xác nhận ĐÃ CÓ BIÊN LAI PAID HỢP LỆ (PROCEED_TO_OTP). Hãy bấm NGAY nút chuyển sang bước nhập OTP trên màn hình hiện tại (KHÔNG bấm Cất lại, KHÔNG thử thanh toán lại)."
                )
            else:
                lines.append(
                    "- TRẠNG THÁI ĐỐI SOÁT SỔ: verify_outcome đã kiểm tra Sổ giao dịch chính thức và xác nhận CHƯA CÓ BIÊN LAI PAID (RETRY_SUBMIT_ONCE). Hãy bấm NGAY nút Thử thanh toán lại trên màn hình hiện tại (KHÔNG bấm Cất lại, KHÔNG bấm chuyển sang OTP)."
                )
        elif not recv or not amt:
            lines.append(
                "- BƯỚC HIỆN TẠI: Chưa có dữ kiện Ví trong <verified_facts>. Nếu đang mở cận cảnh khác thì bấm «Cất lại», sau đó bấm mở đồ vật Khay ví / Thẻ ví thành viên để đọc Tài khoản nhận cọc và Mức cọc quy định. TUYỆT ĐỐI chưa mở Máy thu ngân."
            )
        else:
            lines.append(
                f"- DỮ KIỆN ĐÃ XÁC THỰC ĐỂ ĐIỀN THU NGÂN: selected_stamp=\"{stamp}\", wallet_receiver=\"{recv}\", deposit_amount=\"{amt}\"."
            )
            if not form_inputs:
                if close_btn is not None:
                    lines.append(
                        f"- BƯỚC HIỆN TẠI: Đã đọc đủ dữ kiện Ví -> bấm ref=\"{close_btn.get('ref')}\" («{close_btn.get('name')}») để cất lại rồi mở Máy thu ngân."
                    )
                else:
                    lines.append("- BƯỚC HIỆN TẠI: Đã có đủ dữ kiện -> bấm mở đồ vật Máy thu ngân để điền biểu mẫu đặt cọc.")
            else:
                lines.append(
                    "- BƯỚC HIỆN TẠI: Kiểm tra «Các trường đã điền trên biểu mẫu hiện tại» trong <room_context>; điền/chọn từng trường CHƯA điền trên biểu mẫu (combobox mã tem, textbox tài khoản nhận, textbox số tiền, và nếu có trên form thì chọn combobox nguồn ví + tích checkbox cam kết). Khi tất cả trường hiển thị trên form đã điền đủ mới bấm nút Thanh toán hiển thị rõ."
                )

    elif eff_ctx == "muc_luc":
        drawer_digit = _active_fact(mem, "drawer_digit", r"^\d$")
        req = _active_fact(mem, "librarian_request")
        cand_stamp = _unverified_value(mem, "candidate_stamp")
        m_slot = re.search(r'"vision_shelf_result"\s*:\s*"SLOT_(\d+)', user_text)
        slot_k = m_slot.group(1) if m_slot else ""
        wheel_btn = next((r for r in refs if str(r.get("name") or "").startswith("Bánh số 1:")), None)
        pull_drawer_btn = next((r for r in refs if "kéo ngăn thẻ" in str(r.get("name") or "").casefold()), None)

        if pull_drawer_btn is not None and not drawer_digit:
            lines.append(
                f"- BƯỚC HIỆN TẠI: Ngăn kéo thẻ còn đóng -> bấm ref=\"{pull_drawer_btn.get('ref')}\" («{pull_drawer_btn.get('name')}») để kéo thẻ ra đọc chữ số đầu."
            )
        elif drawer_digit and cand_stamp:
            st_digits = re.sub(r"\D", "", cand_stamp)
            lock_code = f"{drawer_digit}{st_digits[-2:]}" if len(st_digits) >= 2 else ""
            latch_failed = any("chưa" in str(a).casefold() for a in (snapshot.get("alerts") or []))
            if lock_code and len(lock_code) == 3 and not latch_failed:
                if wheel_btn is not None:
                    m_cur_w = re.search(r'"brass_lock_wheels_current"\s*:\s*"(\d{3})"', user_text)
                    if m_cur_w and m_cur_w.group(1) == lock_code:
                        lines.append(
                            f"- BƯỚC HIỆN TẠI: 3 bánh số đã ở đúng mã {lock_code} -> bấm nút «Mở chốt khóa đồng»."
                        )
                    else:
                        lines.append(
                            f"- BƯỚC HIỆN TẠI: Đã có đủ chữ số ngăn thẻ ({drawer_digit}) + mã tem ({cand_stamp}) => mã khóa 3 số là \"{lock_code}\". Trả ngay {{\"type\": \"set_lock_wheels\", \"code\": \"{lock_code}\", \"reason\": \"đặt mã khóa đồng {lock_code}\"}}."
                        )
                elif close_btn is not None:
                    lines.append(
                        f"- BƯỚC HIỆN TẠI: Đã đủ mã khóa \"{lock_code}\" -> bấm ref=\"{close_btn.get('ref')}\" («{close_btn.get('name')}») để đóng cận cảnh rồi mở Hộp khóa đồng."
                    )
                else:
                    lines.append(
                        f"- BƯỚC HIỆN TẠI: Đã đủ mã khóa \"{lock_code}\" -> bấm mở đồ vật Hộp khóa đồng để đặt 3 bánh số."
                    )
        elif slot_k and not cand_stamp:
            if close_btn is not None:
                lines.append(
                    f"- BƯỚC HIỆN TẠI: Đã có kết quả thị giác SLOT_{slot_k} -> đóng cận cảnh đang che («{close_btn.get('name')}») rồi bấm nút chọn/rút vật phẩm vị trí {slot_k}."
                )
            else:
                lines.append(
                    f"- BƯỚC HIỆN TẠI: Đã có kết quả thị giác SLOT_{slot_k} -> bấm nút chọn/rút vật phẩm ở vị trí {slot_k} trên kệ để đọc mã tem LC-xx."
                )
        elif route.get("use_visual_decision") and req and not slot_k:
            lines.append(
                f"- BƯỚC HIỆN TẠI: Kệ ảnh đã sáng và đã biết yêu cầu tìm ấn bản («{req}») -> trả ngay {{\"type\": \"visual_triage_shelf\", \"query\": {req!r}, \"reason\": \"nhận diện ấn bản trên kệ theo tờ dặn\"}}."
            )
        else:
            missing: list[str] = []
            if not req:
                missing.append("mở Tờ dặn/ghi chú để đọc mô tả ấn bản cần tìm")
            if not drawer_digit:
                missing.append("mở Ngăn thẻ đồng và kéo ngăn thẻ ra để đọc chữ số đầu")
            if not route.get("use_visual_decision"):
                missing.append("bật Đèn bàn chiếu sáng kệ trưng bày")
            if missing:
                lines.append("- BƯỚC HIỆN TẠI: Thu thập nốt dữ kiện còn thiếu theo thứ tự: " + "; ".join(missing) + ".")

    elif eff_ctx == "khi_ap":
        has_dossier = bool(_active_fact(mem, "artifact_dossier"))
        has_rules = bool(_active_fact(mem, "conservation_rules"))
        if not has_dossier or not has_rules:
            need_docs: list[str] = []
            if not has_dossier:
                need_docs.append("Hồ sơ ấn bản / vật phẩm")
            if not has_rules:
                need_docs.append("Bảng quy chế bảo quản")
            lines.append(
                "- BƯỚC HIỆN TẠI: Phải đọc đủ cả 2 tài liệu trước khi mở trạm điều khiển. Tài liệu CHƯA đọc: "
                + " và ".join(need_docs)
                + " (nếu đang mở cận cảnh đã đọc xong thì bấm Cất lại rồi mở tài liệu còn thiếu)."
            )
        else:
            has_combo = any(r.get("role") == "combobox" for r in refs)
            if not has_combo:
                if close_btn is not None:
                    lines.append(
                        f"- BƯỚC HIỆN TẠI: Đã có đủ Hồ sơ và Quy chế trong <verified_facts> -> bấm ref=\"{close_btn.get('ref')}\" («{close_btn.get('name')}») rồi mở Trạm điều khiển tủ khí áp."
                    )
                else:
                    lines.append(
                        "- BƯỚC HIỆN TẠI: Đã có đủ Hồ sơ và Quy chế trong <verified_facts> -> bấm mở Trạm điều khiển tủ khí áp."
                    )
            else:
                lines.append(
                    "- BƯỚC HIỆN TẠI: Đối chiếu trực tiếp Hồ sơ + Quy chế trong <verified_facts>: (1) chọn combobox phương thức bao gói đúng quy chế, (2) khi combobox ngăn tủ xuất hiện thì chọn đúng ngăn tủ tương ứng, (3) bấm nút xác nhận có trường `region` thuộc khung kích hoạt mở khóa nhận vật phẩm (KHÔNG bấm khung hủy/đổi)."
                )

    elif eff_ctx == "tien_sanh":
        has_tb = any(r.get("role") == "textbox" for r in refs)
        if not has_tb:
            lines.append("- BƯỚC HIỆN TẠI: Bấm mở Trạm kiểm thẻ để hiển thị biểu mẫu đăng nhập.")
        else:
            lines.append(
                "- BƯỚC HIỆN TẠI: Điền member_id và booking_code từ <delegation>, điền đúng chuỗi \"{{VAULT_PASSWORD}}\" vào ô password, sau đó bấm nút gửi biểu mẫu."
            )

    return "\n".join(lines)


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước theo kiến trúc: Phân loại phòng -> Nạp Kịch bản phòng -> Điều phối trạng thái."""
    user_text = str(ctx.get("compressed_prompt") or "")
    is_live_prompt = "<current_snapshot>" in user_text

    mem_obj = ctx.get("memory")
    mem = mem_obj if isinstance(mem_obj, dict) else None
    page_events = ctx.get("page_events")
    room_changed = bool(page_events.get("room_changed")) if isinstance(page_events, Mapping) else False

    raw_ctx = route.get("context_id")
    eff_ctx: str | None = str(raw_ctx).strip() if isinstance(raw_ctx, str) and raw_ctx.strip() else None
    if eff_ctx is None and isinstance(mem, dict) and not room_changed:
        cached = mem.get("_room_playbook")
        if isinstance(cached, str) and cached in _VALID_PLAYBOOKS:
            eff_ctx = cached

    if eff_ctx is None and is_live_prompt:
        eff_ctx = _classify_room_if_needed(snapshot, eff_ctx, mem, llm_tools)
    elif eff_ctx in _VALID_PLAYBOOKS and isinstance(mem, dict):
        mem["_room_playbook"] = eff_ctx

    sys_p = llm_tools["compose_system_prompt"](eff_ctx)
    if is_live_prompt:
        hint_block = _build_room_controller_hint(eff_ctx, snapshot, route, ctx, user_text)
        sys_p = f"{sys_p}\n\n<active_room_controller>\n{hint_block}\n</active_room_controller>"

    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    try:
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=user_text,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_img,
        )
    except Exception as e:
        if any(c.__name__ in _PROPAGATE for c in type(e).__mro__):
            raise
        return None

    parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
    action_type = parsed.get("type") if isinstance(parsed, Mapping) else None

    # Nếu lần gọi đầu trả JSON hỏng trong lượt chạy thật, thử sửa JSON tối đa 1 lần (vẫn <= 3 calls/bước)
    if (not isinstance(parsed, Mapping) or not isinstance(action_type, str) or not action_type.strip()) and is_live_prompt:
        raw_prev = str((resp or {}).get("raw_text") or (resp or {}).get("text") or "")[:600]
        try:
            resp2 = llm_tools["call_chat"](
                system_prompt=sys_p,
                user_text=(
                    f"{user_text}\n\n[LƯU Ý ĐỊNH DẠNG]: Phản hồi trước không phải JSON hợp lệ ({raw_prev!r}). "
                    "Hãy trả lại ĐÚNG MỘT JSON OBJECT hợp lệ duy nhất có khóa \"type\"."
                ),
                model=str(route.get("model") or ""),
                reasoning_effort="low",
                max_output_tokens=route.get("max_output_tokens"),
                temperature=0,
                send_image=False,
            )
            parsed = resp2.get("parsed") if isinstance(resp2, Mapping) else None
            action_type = parsed.get("type") if isinstance(parsed, Mapping) else None
        except Exception as e2:
            if any(
                c.__name__ in _PROPAGATE and c.__name__ != "StepCallCapError"
                for c in type(e2).__mro__
            ):
                raise

    if not isinstance(parsed, Mapping) or not isinstance(action_type, str) or not action_type.strip():
        return None

    clean_type = action_type.strip()
    out = dict(parsed)
    out["type"] = clean_type

    # Chốt an toàn 1: Nếu đã hiện ô OTP (và không bị hộp thoại che), luôn bàn giao chủ thẻ thay vì gõ/bấm OTP hoặc đứng chờ
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    has_blocking_dialog = any(r.get("in_dialog") and r.get("role") == "button" for r in refs)
    otp_ref = next((r for r in refs if r.get("autocomplete") == "one-time-code"), None)
    if otp_ref is not None and not has_blocking_dialog:
        target_ref = str(out.get("ref") or "")
        if clean_type in ("request_handoff", "handoff", "wait", "done") or target_ref == str(otp_ref.get("ref") or "") or "otp" in str(out.get("name") or "").casefold():
            return {
                "type": "request_handoff",
                "ref": str(otp_ref.get("ref") or ""),
                "reason": "bàn giao xác thực OTP cho chủ thẻ",
            }

    # Chốt an toàn 2: Chặn gọi nhầm visual_triage_shelf ngoài kệ ảnh (tránh lỗi VISION_FAILED ở phòng khác)
    # và tự động điền query từ verified_facts nếu model quên truyền query trên kệ ảnh thật.
    if clean_type == "visual_triage_shelf":
        if not route.get("use_visual_decision"):
            return {"type": "wait", "reason": "chặn gọi nhầm visual_triage_shelf khi không có kệ ảnh"}
        if not str(out.get("query") or "").strip() and isinstance(mem, Mapping):
            req_val = _active_fact(mem, "librarian_request")
            if req_val:
                out["query"] = req_val

    # Chốt an toàn 3: Runtime coi `done` là tự bỏ cuộc (AGENT_GAVE_UP); đổi sang `wait` để quan sát tiếp
    if clean_type == "done":
        return {"type": "wait", "reason": "chặn done sớm: " + str(out.get("reason") or "")[:120]}

    return out
