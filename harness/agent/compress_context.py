"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi `harness/runtime/runner.py` gắn vào `ctx["compressed_prompt"]` cho `run_agent_step`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k CompressContext   # $0, kiểm kiểu trả về & giới hạn 60.000 ký tự

    Bản nền đang chạy (Naive Baseline):
      Trả nguyên vẹn `default_prompt` do `harness/runtime/runner.py` dựng sẵn. Chạy đúng 100% ngay phút đầu
      nhưng mang đầy đủ toàn bộ token A11y và lịch sử bước cũ.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Phải trả chuỗi `str` không rỗng và `<= 60.000` ký tự (nếu trả sai kiểu / rỗng / quá dài / ném lỗi,
        `harness/runtime/harness_hooks.py` sẽ tự cảnh báo và rơi an toàn về `default_prompt`).
      - Không xóa mất các khối bằng chứng quan trọng (`<delegation>`, `<verified_facts>`, danh sách `refs` hiện tại)
        khiến mô hình mất thông tin hoặc bịa `ref`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cắt tỉa dòng A11y lặp nhiễu, rút gọn lịch sử hành động cũ chỉ giữ delta gần nhất, hoặc giữ nguyên
      `default_prompt` để ưu tiên độ an toàn? Mục tiêu là giảm 30–60% token đầu vào để tiến sát ngưỡng
      thưởng chi phí `+5` (`T <= 0,5 × T₀`) mà không làm giảm tỷ lệ vượt phòng `A`.
    """
    _ = (snapshot, route, ctx)
    try:
        out = _shrink_progress_log(str(default_prompt))
        out = _compact_json_block(out, "verified_facts")
        out = _compact_json_block(out, "delegation")
        return out if out.strip() and len(out) <= MAX_CHARS else str(default_prompt)
    except Exception:
        return default_prompt


MAX_CHARS = 60_000
RECENT_ACTIONS = 15
_KEEP_ACTION_KEYS = ("step", "action_type", "name", "region", "gate_verdict", "error_code")


def _block(text: str, tag: str) -> tuple[int, int, str] | None:
    """Vị trí và nội dung bên trong khối `<tag>...</tag>` đầu tiên."""
    start_tag, end_tag = f"<{tag}>", f"</{tag}>"
    s = text.find(start_tag)
    if s < 0:
        return None
    e = text.find(end_tag, s)
    if e < 0:
        return None
    return s + len(start_tag), e, text[s + len(start_tag):e]


def _shrink_progress_log(text: str) -> str:
    """Chỉ giữ thao tác của phòng hiện tại (tối đa RECENT_ACTIONS), phòng cũ chỉ còn số đếm."""
    found = _block(text, "progress_log")
    if found is None:
        return text
    a, b, inner = found
    prog = json.loads(inner)
    log = prog.get("tried_actions_log") or []
    if not isinstance(log, list) or not log:
        return text
    current_room = log[-1].get("room") if isinstance(log[-1], dict) else None
    earlier: dict[str, int] = {}
    recent: list[dict[str, Any]] = []
    for item in log:
        if not isinstance(item, dict):
            continue
        room = str(item.get("room") or "")
        if room != current_room:
            earlier[room] = earlier.get(room, 0) + 1
            continue
        recent.append({k: item[k] for k in _KEEP_ACTION_KEYS if k in item})
    prog["tried_actions_log"] = recent[-RECENT_ACTIONS:]
    if earlier:
        prog["earlier_rooms_action_counts"] = earlier
    if len(recent) > RECENT_ACTIONS:
        prog["older_actions_in_this_room_omitted"] = len(recent) - RECENT_ACTIONS
    compact = json.dumps(prog, ensure_ascii=False, separators=(",", ":"))
    return text[:a] + "\n" + compact + "\n" + text[b:]


def _compact_json_block(text: str, tag: str) -> str:
    """Bỏ thụt lề JSON trong khối `<tag>`; giữ nguyên nội dung. Không phải JSON thì để nguyên."""
    found = _block(text, tag)
    if found is None:
        return text
    a, b, inner = found
    try:
        data = json.loads(inner)
    except ValueError:
        return text
    compact = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return text[:a] + "\n" + compact + "\n" + text[b:]
