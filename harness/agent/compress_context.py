"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

MAX_PROMPT_CHARS = 60_000
_PROGRESS_RE = re.compile(r"<progress_log>\s*(\{.*?\})\s*</progress_log>", re.DOTALL)
_REFS_RE = re.compile(r"(interactive_refs:\s*)(\[.*?\])(\s*</current_snapshot>)", re.DOTALL)


def _compact_progress_log(match: re.Match[str]) -> str:
    raw_json = match.group(1)
    try:
        data = json.loads(raw_json)
    except Exception:
        return match.group(0)
    if not isinstance(data, dict):
        return match.group(0)
    tried = data.get("tried_actions_log")
    if isinstance(tried, list) and len(tried) > 8:
        trimmed = []
        for item in tried[-8:]:
            if isinstance(item, dict):
                trimmed.append({
                    "step": item.get("step"),
                    "type": item.get("action_type"),
                    "name": item.get("name"),
                    "region": item.get("region"),
                    "ok": item.get("ok"),
                    "err": item.get("error_code"),
                })
        data = {
            "rooms_completed": data.get("rooms_completed") or [],
            "page_events": data.get("page_events") or {},
            "tried_actions_log_tail": trimmed,
        }
    compact = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"<progress_log>\n{compact}\n</progress_log>"


def _compact_refs_block(match: re.Match[str]) -> str:
    prefix, raw_json, suffix = match.group(1), match.group(2), match.group(3)
    try:
        data = json.loads(raw_json)
    except Exception:
        return match.group(0)
    if not isinstance(data, list):
        return match.group(0)
    compact = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"{prefix}{compact}{suffix}"


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Nén gọn các khối JSON lặp (`<progress_log>`, `interactive_refs`) để giảm 30–50% input token
    mà vẫn giữ nguyên 100% `<delegation>`, `<verified_facts>`, `<unverified_hypotheses>`, `alerts`, `visible_text` và `refs`."""
    try:
        _ = (snapshot, route, ctx)
        out = str(default_prompt or "")
        if not out.strip():
            return default_prompt
        out = _PROGRESS_RE.sub(_compact_progress_log, out, count=1)
        out = _REFS_RE.sub(_compact_refs_block, out, count=1)
        out = re.sub(r"\n{3,}", "\n\n", out)
        if not out.strip() or len(out) > MAX_PROMPT_CHARS:
            return default_prompt
        return out
    except Exception:
        return default_prompt
