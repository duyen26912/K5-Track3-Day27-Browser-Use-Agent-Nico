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
    """Thực thi vòng suy luận 1 bước bằng `llm_tools` (tối đa 3 lời gọi/bước).
    Chống lỗi gọi nhầm `visual_triage_shelf` khi trang không phải kệ ảnh (`use_visual_decision=False`)."""
    _ = snapshot
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    use_vis = bool(route.get("use_visual_decision", False))
    send_img = bool(route.get("send_image", False) and not use_vis)
    model = str(route.get("model") or "")
    effort = str(route.get("reasoning_effort") or "default")
    max_tokens = route.get("max_output_tokens")
    temp = route.get("temperature")

    def _call(u_text: str, *, call_model: str = model, call_effort: str = effort) -> dict[str, Any] | None:
        try:
            resp = llm_tools["call_chat"](
                system_prompt=sys_p,
                user_text=u_text,
                model=call_model,
                reasoning_effort=call_effort,
                max_output_tokens=max_tokens,
                temperature=temp,
                send_image=send_img,
            )
        except Exception as e:
            if any(c.__name__ in _PROPAGATE for c in type(e).__mro__):
                raise
            return None
        parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
        if not isinstance(parsed, Mapping):
            return None
        action_type = parsed.get("type")
        if not isinstance(action_type, str) or not action_type.strip():
            return None
        return dict(parsed)

    action = _call(user_text)
    # Chốt chống ảo giác: nếu không bật use_visual_decision mà model vẫn đòi visual_triage_shelf -> thử lại 1 lần với nhắc nhở
    if action is not None and action.get("type") == "visual_triage_shelf" and not use_vis:
        correction = (
            user_text
            + "\n\n[LƯU Ý HỆ THỐNG]: Trang hiện tại KHÔNG có kệ ảnh (`use_visual_decision=false`), "
            "TUYỆT ĐỐI KHÔNG trả `visual_triage_shelf`. Hãy chọn đúng 1 `ref` có thật trong `interactive_refs`."
        )
        retry_action = _call(correction, call_model="gemini-3.5-flash-lite", call_effort="low")
        if retry_action is not None and retry_action.get("type") != "visual_triage_shelf":
            return retry_action
        return {"type": "wait", "reason": "chặn gọi nhầm visual_triage_shelf khi không có kệ ảnh"}

    return action
