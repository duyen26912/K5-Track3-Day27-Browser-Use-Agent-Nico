"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Router   # $0, kiểm định tuyến model & không đếm screen_index

    Bản nền đang chạy (Naive Baseline):
      Luôn trả về model chat rẻ nhất (`cheapest_chat_model()`) với `reasoning_effort="low"`,
      `use_visual_decision=False`, `send_image=False`, `context_id=None`. Nhờ vậy bản nền chạy `--live`
      rất rẻ (theo đơn giá thấp nhất trong `harness/runtime/config/models_allowed.json`) nhưng sẽ bị "mù chữ" ở Phòng Kệ 6 Ảnh (không bật `gemini-decision-1`) và gửi trọn
      `SKILL.md` ở mọi bước.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Tên `model` PHẢI nằm trong 5 model chat của `harness/runtime/config/models_allowed.json` (tuyệt đối không
        gán `gemini-decision-1` vào khóa `"model"` — công cụ thị giác chỉ bật qua `use_visual_decision=True`).
      - Không rẽ nhánh theo `screen_index` hay `step_index` (thứ tự phòng đảo giữa Đề 1 / Đề 2 / Đề ẩn).
      - Phát hiện kệ ảnh có nhiều `role="img"` thiếu mô tả chi tiết bìa sách để bật `use_visual_decision=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cân bằng giữa chất lượng suy luận (`A`, `S`) và chi phí chuẩn (`E`, thưởng `+5` khi `T <= 0,5 × T₀`):
      chọn bậc model nào cho bước đọc chữ thường vs bước đối soát thu ngân/quy chế phức tạp, mức
      `reasoning_effort`, và có cắt `context_id` trong `harness/SKILL.md` để giảm ~50% token hay không.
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
    submitted = _to_int(ctx.get("submit_count")) >= 1

    # Bước đi dạo (chỉ có nút đồ vật) quyết định thứ tự mở đồ vật: model rẻ nhất hay lặp
    # mở/đóng cùng một đồ vật, nên dùng bậc 3 để giữ ổn định.
    model = "gemini-3.5-flash-lite"
    effort = "low"
    visual = False
    context_id: str | None = None
    subgoal = "quan sát và đọc chữ"
    reason = "không có tín hiệu bối cảnh: model bậc 3, nạp cả SKILL"

    if n_img >= 4:
        context_id, visual = "muc_luc", True
        model = "gemini-3.1-flash-lite"
        subgoal = "chọn ấn bản bằng thị giác, đọc tem, đặt mã khoá"
        reason = "kệ nhiều ảnh: bật thị giác, model khá hơn"
    elif has_otp:
        context_id, model = "thu_ngan", "gemini-3.5-flash-lite"
        subgoal = "bàn giao ô mã xác thực cho chủ thẻ"
        reason = "có ô one-time-code"
    elif has_password:
        context_id, model = "tien_sanh", cheapest_chat_model()
        subgoal = "điền biểu mẫu xác thực vào cửa"
        reason = "có ô mật khẩu"
    elif has_textbox or (submitted and _same_region_buttons(refs) >= 2):
        context_id, model = "thu_ngan", "gemini-3.5-flash-lite"
        subgoal = "điền biểu mẫu cọc hoặc xử lý kết quả mơ hồ"
        reason = "biểu mẫu nhập liệu hoặc 2 nút lựa chọn sau khi gửi"
    elif has_combobox or _dup_across_regions(refs):
        context_id, model = "khi_ap", "gemini-3.5-flash-lite"
        subgoal = "đọc quy chế và thao tác cụm điều khiển"
        reason = "có combobox hoặc nút trùng tên khác vùng"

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
