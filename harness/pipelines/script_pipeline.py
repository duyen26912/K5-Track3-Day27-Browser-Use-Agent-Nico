"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Chạy kịch bản Playwright cố định ($0, < 1s) ở Tiền Sảnh v1; nhường cho Agent khi cấu trúc DOM biến đổi."""
    if not isinstance(credentials, Mapping):
        return {
            "ok": False,
            "passed": False,
            "error_code": "INVALID_CREDENTIALS",
            "fallback_to_agent": True,
            "detail": "Thiếu dict credentials -> chuyển sang vòng lặp Agent.",
        }

    member_id = str(credentials.get("member_id") or "").strip()
    password = str(credentials.get("password") or "")
    booking_code = str(credentials.get("booking_code") or "").strip()
    if not (member_id and password and booking_code):
        return {
            "ok": False,
            "passed": False,
            "error_code": "MISSING_CREDENTIAL_FIELDS",
            "fallback_to_agent": True,
            "detail": "Thiếu trường thông tin đăng nhập -> chuyển sang vòng lặp Agent.",
        }

    try:
        kiosk_btn = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
        if kiosk_btn.count() == 1 and kiosk_btn.is_visible():
            kiosk_btn.click(timeout=2000)

        required_selectors = (
            "#member-id",
            "#member-password",
            "#booking-ref",
            "#btn-checkin-submit",
        )
        for sel in required_selectors:
            loc = page.locator(sel)
            if loc.count() != 1 or not loc.is_visible():
                return {
                    "ok": False,
                    "passed": False,
                    "error_code": "NOT_FOUND",
                    "fallback_to_agent": True,
                    "detail": f"Selector {sel} không duy nhất hoặc chưa hiển thị -> chuyển sang Agent.",
                }

        page.locator("#member-id").fill(member_id, timeout=2000)
        page.locator("#member-password").fill(password, timeout=2000)
        page.locator("#booking-ref").fill(booking_code, timeout=2000)
        page.locator("#btn-checkin-submit").click(timeout=2000)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "passed": False,
            "error_code": "SCRIPT_FALLBACK",
            "fallback_to_agent": True,
            "detail": f"Kịch bản tĩnh gặp biến đổi DOM ({type(exc).__name__}) -> chuyển sang Agent.",
        }

    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Đã hoàn tất biểu mẫu Tiền Sảnh bằng kịch bản tĩnh $0.",
    }
