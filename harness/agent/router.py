"""Mô-đun [4] — Định tuyến 5 model Gemini theo nguyên tắc rẻ nhất trước, tự nâng bậc khi lỗi/rủi ro (`harness/agent/router.py`)."""
from __future__ import annotations

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chiến lược rẻ-trước-nâng-sau:
    - Bậc 1 (mặc định): `gemini-2.5-flash-lite`, `reasoning_effort="none"`, `max_output_tokens=400`
      cho các bước đọc chữ, mở/đóng cận cảnh, điền form thẳng, gọi thị giác kệ ảnh (`gemini-decision-1`) và bàn giao OTP.
    - Bậc 2: tự nâng lên `gemini-3.5-flash-lite` (`reasoning_effort="low"`, `max_output_tokens=600`)
      khi có cảnh báo (`alerts`/`aria_invalid`), sau khi đã bấm thanh toán (`submit_count >= 1`),
      khi gặp 2 nút trùng tên khác `<legend>` (`_dup_across_regions`), hoặc vừa trượt 1 bước (`consecutive_failures == 1`).
    - Bậc 3: tự nâng lên `gemini-3.8-flash` (`reasoning_effort="medium"`, `max_output_tokens=800`)
      khi lỗi lặp `consecutive_failures >= 2` hoặc `weak_requested_upgrade=True`.
    """
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, dict)]
    roles = [str(r.get("role") or "") for r in refs]
    n_img = roles.count("img")
    has_otp = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_password = any(
        r.get("input_type") == "password" or "password" in str(r.get("autocomplete") or "")
        for r in refs
    )
    has_textbox = "textbox" in roles
    has_combobox = "combobox" in roles
    has_dialog = any(bool(r.get("in_dialog")) for r in refs)
    dup_buttons = _dup_across_regions(refs)
    submitted = _to_int(ctx.get("submit_count")) >= 1
    failures = _to_int(ctx.get("consecutive_failures"))
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    risky = bool(snapshot.get("alerts")) or any(bool(r.get("aria_invalid")) for r in refs)

    # Mặc định luôn bắt đầu từ model chat rẻ nhất, tắt reasoning thừa
    model = cheapest_chat_model()
    effort = "none"
    max_tokens: int | None = 400
    visual = False
    context_id: str | None = None
    subgoal = "quan sát và thao tác cơ bản"
    reason = "rẻ nhất mặc định (gemini-2.5-flash-lite, reasoning=none)"

    # Nhận diện khối SKILL.md (`context_id`) thuần theo cấu trúc WAI-ARIA (không dùng screen_index)
    if n_img >= 4:
        context_id, visual = "muc_luc", True
        subgoal = "chọn ấn bản bằng công cụ thị giác gemini-decision-1"
        reason = "kệ >= 4 ảnh: bật use_visual_decision với model chat rẻ nhất"
    elif has_otp:
        context_id = "thu_ngan"
        subgoal = "bàn giao ô one-time-code cho chủ thẻ"
        reason = "có ô one-time-code: bàn giao bằng model rẻ nhất"
    elif has_password:
        context_id = "tien_sanh"
        subgoal = "điền biểu mẫu xác thực vào cửa"
        reason = "có ô mật khẩu"
    elif has_textbox or has_dialog or (submitted and _same_region_buttons(refs) >= 2):
        context_id = "thu_ngan"
        subgoal = "điền biểu mẫu cọc hoặc đối soát kết quả thu ngân"
        reason = "bối cảnh thu ngân / hộp thoại"
    elif has_combobox or dup_buttons:
        context_id = "khi_ap"
        subgoal = "đối chiếu quy chế và thao tác cụm điều khiển"
        reason = "có combobox hoặc nút trùng tên khác vùng"
    else:
        context_id = _infer_room_context_from_buttons(refs)
        if context_id:
            reason = f"cắt khối SKILL ({context_id}) theo đồ vật trong phòng, dùng model rẻ nhất"

    # Thang tự nâng bậc khi gặp bước rủi ro hoặc thất bại
    if failures >= 2 or upgrade_requested:
        model, effort, max_tokens = "gemini-3.8-flash", "medium", 800
        reason += "; lỗi lặp >= 2 hoặc yêu cầu nâng bậc -> gemini-3.8-flash"
    elif failures == 1 or risky or submitted or dup_buttons:
        model, effort, max_tokens = "gemini-3.5-flash-lite", "low", 600
        reason += "; có lỗi/cảnh báo/sau-submit/trùng-nút -> tự nâng lên gemini-3.5-flash-lite"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": max_tokens,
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
    """Có >= 2 ref trùng (role, name) nhưng nằm ở các vùng khác nhau."""
    seen: dict[tuple[str, str], set[str]] = {}
    for r in refs:
        key = (str(r.get("role") or ""), str(r.get("name") or ""))
        seen.setdefault(key, set()).add(str(r.get("region") or ""))
    return any(len(v) >= 2 for v in seen.values())


def _infer_room_context_from_buttons(refs: list) -> str | None:
    """Gợi ý khối SKILL.md khi đang đứng ở sảnh căn phòng (chỉ có nút đồ vật) để cắt ~50% system tokens."""
    joined = " | ".join(str(r.get("name") or "").lower() for r in refs)
    if any(k in joined for k in ("khay ví", "thu ngân", "sổ giao dịch")):
        return "thu_ngan"
    if any(k in joined for k in ("quy chế", "khí áp", "hồ sơ")):
        return "khi_ap"
    if any(k in joined for k in ("khoá đồng", "khóa đồng", "ngăn thẻ", "bánh số", "vị trí 1")):
        return "muc_luc"
    if "kiểm thẻ" in joined:
        return "tien_sanh"
    return None
