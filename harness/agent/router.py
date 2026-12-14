"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_VALID_CONTEXTS = frozenset({"tien_sanh", "muc_luc", "khi_ap", "thu_ngan"})


def _is_door_label(name_cf: str) -> bool:
    """Loại trừ nhãn cửa chuyển phòng (vì nhãn cửa thường chứa tên phòng kế tiếp sau chữ 'sang')."""
    return (
        name_cf.startswith(("cửa ", "cổng "))
        or " sang " in name_cf
        or "(đang khoá" in name_cf
        or "(đang khóa" in name_cf
        or "(khoá từ)" in name_cf
        or "(khóa từ)" in name_cf
    )


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Nhận diện kịch bản phòng (`context_id`) theo cấu trúc DOM/A11y của đồ vật trong phòng (loại trừ nhãn cửa
    dẫn sang phòng kế tiếp) và giữ ổn định suốt mọi bước trong cùng một phòng, không đếm `screen_index`.
    """
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, dict)]
    roles = [str(r.get("role") or "") for r in refs]
    n_img = roles.count("img")
    has_otp = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_password = any(
        r.get("input_type") == "password" or "password" in str(r.get("autocomplete") or "")
        for r in refs
    )
    has_dialog = any(bool(r.get("in_dialog")) for r in refs)
    has_textbox = "textbox" in roles
    has_combobox = "combobox" in roles
    submitted = _to_int(ctx.get("submit_count")) >= 1

    non_door_parts: list[str] = []
    for r in refs:
        nm = str(r.get("name") or "").strip()
        rg = str(r.get("region") or "").strip()
        if not _is_door_label(nm.casefold()):
            non_door_parts.append(f"{nm} {rg}")
    blob = (" ".join(non_door_parts) + " " + str(snapshot.get("text") or "")).casefold()

    mem = ctx.get("memory")
    page_events = ctx.get("page_events")
    room_changed = bool(page_events.get("room_changed")) if isinstance(page_events, dict) else False
    cached_ctx: str | None = None
    if isinstance(mem, dict) and not room_changed:
        raw_cached = mem.get("_room_playbook")
        if isinstance(raw_cached, str) and raw_cached in _VALID_CONTEXTS:
            cached_ctx = raw_cached

    model = "gemini-3.5-flash-lite"
    effort = "low"
    visual = False
    context_id: str | None = None
    subgoal = "quan sát căn phòng và thực thi kịch bản phòng"
    reason = "model bậc 3 ổn định cho điều hướng và suy luận theo phòng"

    is_muc_luc_signal = n_img >= 4 or any(
        k in blob
        for k in (
            "bánh số",
            "mở chốt",
            "kéo ngăn thẻ",
            "ngăn kệ số",
            "ngăn thẻ",
            "hộp khoá",
            "hộp khóa",
            "ổ khoá đồng",
            "ổ khóa đồng",
            "tờ dặn",
            "giá trưng bày",
            "giật dây",
        )
    )
    is_thu_ngan_signal = (
        has_otp
        or (has_textbox and not has_password)
        or (submitted and _same_region_buttons(refs) >= 2)
        or has_dialog
        or any(
            k in blob
            for k in (
                "máy thu ngân",
                "biểu mẫu đặt cọc",
                "khay ví",
                "thẻ ví thành viên",
                "bảng sổ giao dịch",
                "sổ giao dịch",
                "thanh toán cọc",
                "thử thanh toán lại",
                "nhập otp",
            )
        )
    )
    is_tien_sanh_signal = has_password or (
        not is_thu_ngan_signal
        and any(k in blob for k in ("trạm kiểm thẻ", "đăng nhập nhận sách"))
    )
    is_khi_ap_signal = (
        (has_combobox and not is_thu_ngan_signal)
        or _dup_across_regions(refs)
        or any(
            k in blob
            for k in (
                "cụm điều khiển khí áp",
                "ẩm kế buồng khí áp",
                "trạm điều khiển tủ",
                "quy chế bảo quản",
                "hồ sơ ấn bản",
                "hồ sơ vật phẩm",
                "phương thức bao gói",
                "ngăn tủ khí áp",
            )
        )
    )

    if n_img >= 4:
        context_id, visual = "muc_luc", True
        model = "gemini-3.1-flash-lite"
        subgoal = "chọn ấn bản bằng thị giác trên kệ ảnh"
        reason = "kệ nhiều ảnh: bật thị giác và kịch bản muc_luc"
    elif has_otp:
        context_id, model = "thu_ngan", "gemini-3.5-flash-lite"
        subgoal = "bàn giao ô mã xác thực OTP cho chủ thẻ"
        reason = "có ô one-time-code: nạp kịch bản thu_ngan"
    elif is_tien_sanh_signal:
        context_id, model = "tien_sanh", cheapest_chat_model()
        subgoal = "mở trạm kiểm thẻ và điền biểu mẫu xác thực vào cửa"
        reason = "tín hiệu tiền sảnh / ô mật khẩu: nạp kịch bản tien_sanh"
    elif is_thu_ngan_signal:
        context_id, model = "thu_ngan", "gemini-3.5-flash-lite"
        subgoal = "đọc ví, điền biểu mẫu đặt cọc, xử lý đối soát và bàn giao OTP"
        reason = "tín hiệu quầy thu ngân: nạp kịch bản thu_ngan"
    elif is_muc_luc_signal:
        context_id, model = "muc_luc", "gemini-3.5-flash-lite"
        subgoal = "thu thập manh mối kệ sách, bật đèn và xoay khóa đồng"
        reason = "tín hiệu phòng mục lục: nạp kịch bản muc_luc"
    elif is_khi_ap_signal:
        context_id, model = "khi_ap", "gemini-3.5-flash-lite"
        subgoal = "đọc hồ sơ + quy chế và thao tác cụm điều khiển khí áp"
        reason = "tín hiệu buồng khí áp: nạp kịch bản khi_ap"
    elif cached_ctx is not None:
        context_id = cached_ctx
        if context_id == "tien_sanh":
            model = cheapest_chat_model()
        subgoal = f"tiếp tục thực thi kịch bản phòng {context_id}"
        reason = f"giữ kịch bản phòng đã nhận diện ({context_id})"

    if context_id is not None and isinstance(mem, dict):
        mem["_room_playbook"] = context_id

    risky = bool(snapshot.get("alerts")) or any(r.get("aria_invalid") for r in refs)
    if risky and model in (cheapest_chat_model(), "gemini-3.1-flash-lite"):
        model = "gemini-3.5-flash-lite"
        reason += "; có cảnh báo/trường lỗi nên nâng bậc"
    if _to_int(ctx.get("consecutive_failures")) >= 2 or ctx.get("weak_requested_upgrade"):
        model, effort = "gemini-3.8-flash", "medium"
        reason += "; lỗi lặp nên nâng bậc"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": None,
        "temperature": 0,
        "send_image": False,
        "use_visual_decision": visual,
        "context_id": context_id,
        "subgoal": subgoal,
        "reason": reason,
    }


def _to_int(value: object) -> int:
    """Ép số an toàn: giá trị lạ -> 0."""
    try:
        return int(value or 0)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _same_region_buttons(refs: list) -> int:
    """Số nút lớn nhất cùng một vùng (không tính vùng chung của căn phòng)."""
    counts: dict[str, int] = {}
    for r in refs:
        region = str(r.get("region") or "")
        if r.get("role") == "button" and region != "Căn phòng":
            counts[region] = counts.get(region, 0) + 1
    return max(counts.values(), default=0)


def _dup_across_regions(refs: list) -> bool:
    """Có ≥ 2 ref trùng (role, name) nhưng nằm ở các vùng khác nhau."""
    seen: dict[tuple[str, str], set[str]] = {}
    for r in refs:
        key = (str(r.get("role") or ""), str(r.get("name") or ""))
        seen.setdefault(key, set()).add(str(r.get("region") or ""))
    return any(len(v) >= 2 for v in seen.values())
