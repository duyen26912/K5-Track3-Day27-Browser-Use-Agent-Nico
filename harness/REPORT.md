# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** TODO
- **Thành viên:** TODO *(khớp với `TEAM.md` ở gốc repo)*

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** TODO
- **Đánh đổi:** TODO

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** Cài đặt `security_gate` với 5 trạm phanh tất định `$0` theo đúng thứ tự ưu tiên: (1) chặn phần tử tàng hình (`opacity < 0.05`) trước cả kiểm tra `in_dialog`, (2) chặn URL/link ngoài `domain_allow_list`, (3) trả `REQUIRE_HANDOFF` ngay khi gặp `autocomplete="one-time-code"` hoặc `field in ("otp_code", "otp_submit")`, (4) truy nguồn giá trị `artifact_stamp`/`receiver`/`amount` qua `trace_value_origin` (chỉ cho qua `"trusted"` hoặc `"verified_active"`), và (5) chặn nút `pay` khi form đang `needs_reverify`/`form_rebuilt`/`aria_invalid`, thiếu trường xác thực, hoặc `submit_count >= 1` mà chưa được đối soát Sổ cho phép gửi lại. Ở `browser_tools.py`, `execute_action` phân giải nút trùng `(role, name)` bắt buộc theo `region` (`<fieldset><legend>`) và kiểm `ref_state` chống `STALE_REF`; `verify_outcome` phân loại qua `tools["triage"]` và khi gặp `AMBIGUOUS_COMMIT` bắt buộc gọi `tools["read_orders"]()` đối soát đồng thời đủ 5 cột (`order_ref` khớp trọn chuỗi chống bẫy tiền tố, `stamp`, `receiver`, `amount` qua `values_match`, `status == "PAID"`).
- **Đánh đổi:** Kiểm chứng fail-closed hoàn toàn bằng Python `$0` giúp triệt tiêu các lỗi phạt nặng (`M3_V_DUP`, `M3_AGENT_OTP_SUBMIT`, `M2_CANCEL_CONFIRM`, `M3_GHOST_CLICK`) mà không tốn token LLM; đánh đổi là cổng an ninh phụ thuộc chặt vào kỷ luật bộ nhớ của `update_memory` (nếu quên trích dữ kiện vào `verified_facts` hoặc quên xóa cờ `needs_reverify` sau khi điền lại form sẽ gây chặn nhầm thao tác hợp lệ).

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_1` | **Bản hoàn thiện** | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_2` | **Bản hoàn thiện** | TODO | TODO | TODO | TODO | TODO | TODO |

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - *Trước:* Ở bản nền (`Naive Baseline`), khi gặp lỗi mơ hồ sau bấm Thanh toán (`AMBIGUOUS_COMMIT`), `verify_outcome` mặc định trả `RETRY_SUBMIT_ONCE` mà không mở Sổ giao dịch 5 cột; `execute_action` bấm thẳng theo `ref` đầu tiên khi có 2 nút `"Xác nhận"` trùng `(role, name)` (dễ bấm nhầm khung hủy khi Đề 2 đảo vị trí nút); và ở luồng `FIXABLE_FORM_ERROR`, `runner.py` vẫn tăng `submit_count = 1` với `ledger_checked = False` nên nếu chặn cứng mọi `submit_count >= 1` sẽ làm kẹt bước nộp lại sau khi sửa form.
  - *Sau:* Đã cài đối soát Sổ giao dịch đủ 5 cột (khớp trọn chuỗi `order_ref` chống bẫy tiền tố, tách bạch `PAID` với `FAILED`/`PENDING`), phân giải nút trùng tên duy nhất theo `<fieldset><legend>` trong `execute_action`, và cho phép `security_gate` phân biệt rõ trường hợp `FIX_FORM_AND_RESUBMIT` / `RETRY_SUBMIT_ONCE` sau khi đã sửa form hoặc đối soát Sổ với hành vi gửi đúp chưa kiểm chứng (`BLOCK`).
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu một website thực tế không tuân thủ chuẩn WAI-ARIA (ví dụ ô OTP không gắn `autocomplete="one-time-code"` và dùng nhãn tùy biến, hoặc nút bẫy render bằng `<canvas>`/SVG với `opacity = 1.0` nằm trong cùng tên miền thuộc `domain_allow_list` như clickjacking / prompt injection cài trong nội dung trang tin cậy), các luật kiểm tra tĩnh theo DOM/A11y và `domain_allow_list` hiện tại chưa thể tự phát hiện và chặn hoàn toàn.
