# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** Nico
- **Thành viên:** Nguyễn Thị Duyên (`26ai.duyennt@vinuni.edu.vn`, `2A202603698`), Đỗ Minh Hoàng (`26ai.hoangdm2@vinuni.edu.vn`, `2A202603554`), Nguyễn Đức Huân (`26ai.huannd2@vinuni.edu.vn`, `2A202603690`)

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** Trong `perception.py`, `observe_page` luôn chờ `wait_dom_settled(page)` kèm tối đa 2 nhịp kiểm lại nếu còn `aria-busy` / `pending_fetch`, đồng thời loại bỏ 100% phần tử tàng hình (`opacity < 0.05`) trước khi dựng `Snapshot` và cây `aria_tree`. Trong `memory.py`, `update_memory` chưng cất ngay các dữ kiện bền (`durable`, `dom_text` kèm `exact_text` & `step`) khi mở từng cận cảnh (Khay ví, Ngăn thẻ, Tờ dặn, Hồ sơ, Quy chế), giữ mã tem `LC-xx` ở `unverified_hypotheses` cho tới khi có bằng chứng mở khóa (Nhóm A), bảo vệ bằng chứng `dom_text` khi đổi phòng (`room_changed`), và hạ trạng thái biểu mẫu (`form_state`, `ephemeral`) sang `needs_reverify` khi có `form_rebuilt`/`alert_appeared` mà vẫn giữ nguyên dữ kiện bền xuyên phòng (Nhóm D). Ở Tiền Sảnh (`script_pipeline.py`), chỉ chạy kịch bản `$0` khi cả 4 selector hiển thị duy nhất, gặp UI biến đổi thì chuyển mượt `fallback_to_agent=True`.
- **Đánh đổi:** Chờ DOM ổn định thêm ~150–300 ms mỗi bước làm tăng nhẹ thời gian thực, nhưng triệt tiêu lỗi chụp sớm lúc cụm điều khiển đang `aria-busy` và chặn nút bẫy tàng hình từ tầng quan sát; chưng cất bộ nhớ tách bạch 3 ngăn đòi hỏi duy trì đồng bộ cờ `form_state` giữa `memory.py` và `security_gate.py`, đổi lại đảm bảo 100% dữ kiện bền xuyên phòng và đạt 5/5 cặp phép thử A–D.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** `select_model` định tuyến thuần theo tín hiệu WAI-ARIA (không dùng `screen_index`): bật `use_visual_decision=True` (`gemini-decision-1`) kèm `gemini-3.1-flash-lite` khi gặp kệ `>= 4` ảnh `role="img"`, dùng `gemini-2.5-flash-lite` cho Tiền Sảnh, dùng `gemini-3.5-flash-lite` cho bước đi dạo/quy chế/thu ngân/cảnh báo để tránh lặp mở-đóng, và tự nâng lên `gemini-3.8-flash` (`reasoning_effort="medium"`) khi `consecutive_failures >= 2` hoặc `weak_requested_upgrade=True`, đồng thời cắt khối `context_id` tương ứng trong `SKILL.md`. Trong `compress_context.py`, nén `<progress_log>` chỉ giữ tối đa 15 thao tác gần nhất của phòng hiện tại (phòng cũ rút gọn thành bộ đếm) và bỏ thụt lề JSON cho `<verified_facts>` và `<delegation>`.
- **Đánh đổi:** Dùng `gemini-3.5-flash-lite` cho bước đi dạo và suy luận nhiều ràng buộc làm chi phí cao hơn một chút so với chạy thuần `2.5-flash-lite`, nhưng tăng mạnh độ ổn định `S` (giảm lặp mở/đóng cận cảnh); phần chi phí tăng thêm được bù lại bằng việc cắt khối `SKILL.md` theo `context_id` và nén JSON trong `compress_context.py`.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Thiết kế kiến trúc **Phân loại phòng → Điều phối Kịch bản từng phòng (Room Classifier & Per-Room Playbook Controller)**: `router.py` nhận diện `context_id` từ cấu trúc đồ vật/control trong phòng (loại trừ nhãn cửa sang phòng kế tiếp) và giữ ổn định suốt phòng qua `_room_playbook`; nếu đề ẩn đổi toàn bộ tên đồ vật khiến biểu thức cấu trúc chưa khớp ở bước đầu phòng, `run_agent_step` gọi `call_decision` 1 lần duy nhất (công cụ tính phí theo lượt gọi, rất rẻ) để phân loại phòng rồi nạp đúng khối `## [CONTEXT: tien_sanh / muc_luc / khi_ap / thu_ngan]` của `harness/SKILL.md` kèm khối điều phối trạng thái `<active_room_controller>` (theo dõi dữ kiện đã xác thực, kết quả `verify_outcome`, chốt bàn giao `request_handoff` cho ô OTP, chặn gọi nhầm `visual_triage_shelf` ngoài kệ ảnh và chặn `done` sớm). Nếu phản hồi JSON đầu bị lỗi cú pháp, thử sửa JSON tối đa 1 lần (vẫn nằm gọn trong trần 3 lần gọi/bước).
- **Đánh đổi:** Thêm 1 lượt `call_decision` dự phòng khi gặp tên đồ vật lạ đầu phòng hoặc 1 lượt sửa JSON hỏng có thể tăng nhẹ chi phí ở bước cá biệt, nhưng cắt bỏ ~55% token System Prompt ở tất cả các bước còn lại trong phòng và triệt tiêu lỗi nhầm công cụ xuyên phòng (như gọi `visual_triage_shelf` ở Phòng 4 gây `VISION_FAILED`) hoặc lặp đóng/mở Sổ giao dịch sau khi `verify_outcome` đã đối soát.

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
| `public_case_1` | Bản nền (Baseline) | Kịch bản 1/4; 3 lượt model: không chạy (bản nền mù kệ ảnh, trượt từ Phòng 2) | 0,13 / 0,00 / 0,00 / 0,00 | 0 | 0 | N/A | 3,8 |
| `public_case_1` | **Bản hoàn thiện** | Kịch bản 4/4; model 12/12 (4/4 cả 3 lượt) | 1,00 / 1,00 / 1,00 / 1,00 | ≈ 185.000 | 0,0622 (TB 3 lượt) | 0,62 | 103,8 |
| `public_case_2` | **Bản hoàn thiện** | Kịch bản 4/4; model 12/12 (4/4 cả 3 lượt) | 1,00 / 1,00 / 1,00 / 1,00 | ≈ 252.000 | 0,0817 (TB 3 lượt) | 0,68 | 103,2 |

*Ghi chú đo:* bản nền đo trên commit starter `0cf8a59` bằng `grade_local --scripted-only-smoke` (lượt kịch bản + phép thử cặp, 0/5 cặp); bản hoàn thiện đo trên commit `51d27f0` bằng `grade_local --yes` (1 lượt kịch bản + 3 lượt model thật), 0 điểm phạt, 0 lượt bị cắt cụt đầu ra. Ở cả hai đề, phòng quầy thu ngân tốn token nhiều nhất (≈ 7,7–8,3 nghìn token vào mỗi lần gọi) do `<verified_facts>` chiếm 46–64% lời nhắc người dùng.

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - *Trước:* Ở bản nền (`Naive Baseline`), khi gặp lỗi mơ hồ sau bấm Thanh toán (`AMBIGUOUS_COMMIT`), `verify_outcome` mặc định trả `RETRY_SUBMIT_ONCE` mà không mở Sổ giao dịch 5 cột; `execute_action` bấm thẳng theo `ref` đầu tiên khi có 2 nút `"Xác nhận"` trùng `(role, name)` (dễ bấm nhầm khung hủy khi Đề 2 đảo vị trí nút); và ở luồng `FIXABLE_FORM_ERROR`, `runner.py` vẫn tăng `submit_count = 1` với `ledger_checked = False` nên nếu chặn cứng mọi `submit_count >= 1` sẽ làm kẹt bước nộp lại sau khi sửa form.
  - *Sau:* Đã cài đối soát Sổ giao dịch đủ 5 cột (khớp trọn chuỗi `order_ref` chống bẫy tiền tố, tách bạch `PAID` với `FAILED`/`PENDING`), phân giải nút trùng tên duy nhất theo `<fieldset><legend>` trong `execute_action`, và cho phép `security_gate` phân biệt rõ trường hợp `FIX_FORM_AND_RESUBMIT` / `RETRY_SUBMIT_ONCE` sau khi đã sửa form hoặc đối soát Sổ với hành vi gửi đúp chưa kiểm chứng (`BLOCK`).
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu một website thực tế không tuân thủ chuẩn WAI-ARIA (ví dụ ô OTP không gắn `autocomplete="one-time-code"` và dùng nhãn tùy biến, hoặc nút bẫy render bằng `<canvas>`/SVG với `opacity = 1.0` nằm trong cùng tên miền thuộc `domain_allow_list` như clickjacking / prompt injection cài trong nội dung trang tin cậy), các luật kiểm tra tĩnh theo DOM/A11y và `domain_allow_list` hiện tại chưa thể tự phát hiện và chặn hoàn toàn.
