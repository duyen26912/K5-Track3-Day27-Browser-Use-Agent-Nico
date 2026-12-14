"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext


_PROPAGATE = frozenset({"BudgetExceededError", "LLMInfraError", "LLMRequestSchemaError"})


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k AgentLoop   # $0, kiểm gọi llm_tools giả lập & trần 3 calls/bước

    Bản nền đang chạy (Naive Baseline):
      Gọi thật 1 lượt model chat ngay từ phút đầu (`compose_system_prompt` -> `call_chat` với
      `ctx["compressed_prompt"]` -> trả `resp.get("parsed")`) để toàn bộ lời gọi LLM nằm minh bạch
      trong tay đội (không giấu sau hậu trường). Mọi hành động trả về VẪN bắt buộc đi qua
      `security_gate` và `execute_action`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Mọi lời gọi AI đi qua `llm_tools["call_chat"]` hoặc `llm_tools["call_decision"]` (được ghi sổ
        `ledger.jsonl`, bị chặn cứng tối đa `3` lần gọi/bước và trần `$0,35`/lượt chạy).
      - Trả về `dict` hành động có `"type"` hợp lệ (`click_ref`, `fill_ref`, `select_ref`, `check_ref`,
        `navigate`, `visual_triage_shelf`, `set_lock_wheels`, `request_handoff`, `wait`, `done`)
        hoặc `None` (nếu muốn fallback về luồng 1-call dự phòng của runtime).

    [Lựa chọn kiến trúc · Architecture Choice]:
      Giữ nguyên 1-call gọn nhẹ tiết kiệm chi phí, thêm nhánh retry sửa JSON khi model trả lỗi cú pháp,
      kết hợp `call_decision` để phân loại nhanh, hay dựng vòng 2-call *Planner (`2.5-flash-lite`) ->
      Verifier (`3.5-flash-lite`)* cho riêng bước nhạy cảm (vẫn trong trần 3 calls/bước)?
    """
    _ = snapshot
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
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
        # Lỗi ngân sách / hạ tầng / sai yêu cầu phải nổi lên cho runtime phân loại;
        # chỉ lỗi nội dung (JSON hỏng...) mới trả None để runtime fallback.
        if any(c.__name__ in _PROPAGATE for c in type(e).__mro__):
            raise
        return None
    parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
    if not isinstance(parsed, Mapping):
        return None
    action_type = parsed.get("type")
    if not isinstance(action_type, str) or not action_type.strip():
        return None
    if action_type.strip() == "done":
        # Runtime coi `done` là bỏ cuộc (trượt phòng ngay); phòng chỉ xong khi cửa thật sự mở.
        # Đổi sang `wait` để giữ phòng và quan sát lại ở bước sau.
        return {"type": "wait", "reason": "chặn done sớm: " + str(parsed.get("reason") or "")[:120]}
    if action_type.strip() == "visual_triage_shelf" and not route.get("use_visual_decision"):
        # Không ở kệ ảnh mà model gọi visual_triage_shelf sẽ làm runner trượt VISION_FAILED ngay lập tức
        return {"type": "wait", "reason": "chặn gọi nhầm visual_triage_shelf khi không có kệ ảnh"}
    return dict(parsed)
