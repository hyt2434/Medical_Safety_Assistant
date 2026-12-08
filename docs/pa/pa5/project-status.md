# Đồ án đang ở đâu? (Tình trạng ngày 08/12/2026)

Tài liệu này giải thích ngắn gọn, không cần đọc code, để cả nhóm biết đồ án đã làm được gì, còn thiếu gì và cần làm gì để đạt PA5.
Bản kỹ thuật có dẫn chứng từng file: [`vv/01-project-audit.md`](vv/01-project-audit.md). Danh sách việc: [`PA5-Plan.md`](PA5-Plan.md).

## 1. Kết luận nhanh

- **Phần lõi của ứng dụng đã chạy thật.** Đăng nhập, nhập thuốc (gõ tay, chụp ảnh đơn thuốc, giọng nói), gửi bác sĩ xem xét, nhắc uống thuốc và theo dõi việc uống thuốc đều đi hết đường: giao diện → máy chủ → cơ sở dữ liệu.
- **4 trong 12 module chưa chạy thật**: hồ sơ sức khỏe, lịch sử và tóm tắt, tủ thuốc, ticket hỗ trợ. Màn hình rà soát dữ liệu tham chiếu cũng vậy. Màn hình có, nhưng dữ liệu là dữ liệu giả, không được lưu lại.
- **Một số phần dựa vào AI và dữ liệu lớn** (chatbot, giọng nói, đánh giá tương tác) khó chạy khi demo. Xem mục 4.
- **Chưa đạt yêu cầu PA5.** Thiếu chức năng, chưa đo được độ phủ (coverage) của test, và số kịch bản test tự động chưa đủ.
- **Vẫn kịp hoàn thành** nếu cả nhóm làm theo các issue #95–#130. Cơ sở dữ liệu cho những phần còn thiếu đã có sẵn, nên chủ yếu còn phải viết phần máy chủ (API) và nối giao diện vào.

## 2. Tình trạng theo từng module

Ý nghĩa ký hiệu:
- ✅ **Hoàn thành**: chạy thật từ giao diện → máy chủ → cơ sở dữ liệu
- ⚠️ **Một phần**: chạy được nhưng còn thiếu chức năng hoặc còn lỗi
- 🟡 **Chưa tích hợp**: đã có bảng trong cơ sở dữ liệu, nhưng chưa có API và giao diện còn dùng dữ liệu giả
- ❌ **Chưa có**: chưa có phần máy chủ hoặc chưa có màn hình

### 2.1. Bảng tổng quan

| # | Module | Phụ trách | Trạng thái | Use case liên quan | Issue PA5 |
|---|---|---|---|---|---|
| 1 | Đăng nhập, phân quyền, tài khoản | Trang | ⚠️ Một phần | UC-01, UC-15, UC-20 | #106, #109 |
| 2 | Nhập thuốc: gõ tay và giọng nói | Thành | ✅ Hoàn thành | UC-02 | #116 |
| 3 | Nhập thuốc từ ảnh đơn thuốc (OCR) | Trang | ✅ Hoàn thành, còn rủi ro lưu ảnh | UC-02 | #109, #118 |
| 4 | NLP và chatbot | Long | ⚠️ Một phần | UC-02, UC-11 | #107, #117 |
| 5 | Nhận diện thuốc và dữ liệu tham chiếu (Module 2) | Long | ⚠️ Một phần | UC-02, UC-03, UC-14 | #95, #104 |
| 6 | Đánh giá tương tác thuốc (Module 3) | Long | ⚠️ Chưa kiểm được trên máy hiện tại | UC-03 | #95, #117 |
| 7 | Bác sĩ xem xét ca, HCP Review (Module 4) | Trang | ✅ Hoàn thành, còn 1 lỗi | UC-04, UC-05 | #108, #109, #118 |
| 8 | Nhắc thuốc và theo dõi uống thuốc (Module 5) | Thành | ✅ Hoàn thành, còn 2 lỗi | UC-06, UC-07, UC-08, UC-09 | #108, #116 |
| 9 | Hồ sơ sức khỏe bệnh nhân | Thành | 🟡 Chưa tích hợp | UC-18 | #99 |
| 10 | Lịch sử, tóm tắt sức khỏe và chia sẻ | Long, Trang | 🟡 Chưa tích hợp | UC-10, UC-12, UC-13 | #101, #102, #103 |
| 11 | Tủ thuốc cá nhân | Thành | 🟡 Chưa tích hợp, chưa có màn hình | UC-19 | #100 |
| 12 | Hỗ trợ kỹ thuật (ticket) | Trang | ❌ Chưa có phần máy chủ | UC-16, UC-17 | #105 |

Tóm lại, trong 12 module:
- **3 module chạy thật**: nhập tay và giọng nói, OCR, HCP Review. Module nhắc thuốc cũng chạy thật nhưng còn 2 lỗi.
- **4 module chạy một phần**.
- **4 module mới có cơ sở dữ liệu**, chưa có API.
- **1 module chưa có phần máy chủ**.

Cơ sở dữ liệu cho mọi module đã có sẵn (migration 001–005). Phần việc còn lại chủ yếu là viết API và nối giao diện vào.

### 2.2. Chi tiết từng module

#### Module 1 — Đăng nhập, phân quyền, tài khoản (Trang) ⚠️
- **Đã làm được:**
  - Đăng nhập và đăng xuất bằng phiên làm việc (cookie an toàn, phiên kéo dài 12 giờ). Chặn tài khoản bị khóa.
  - Giới hạn số lần nhập sai mật khẩu: 20 lần cho mỗi tài khoản và 100 lần cho mỗi địa chỉ IP, trong 5 phút.
  - 5 vai trò: bệnh nhân, bác sĩ (HCP), người rà soát dữ liệu, hỗ trợ kỹ thuật, quản trị. Tài khoản có nhiều vai trò phải chọn một vai trò để làm việc.
  - Admin cấp, thu hồi, đặt hạn vai trò và xem nhật ký bảo mật.
  - Mỗi lần gọi API, quyền được tính lại từ cơ sở dữ liệu, nên vai trò bị thu hồi mất hiệu lực ngay.
  - Mật khẩu được băm (PBKDF2, 600.000 vòng), không lưu dạng chữ thường.
- **Còn thiếu:** admin chưa tạo, khóa, mở khóa hay sửa tài khoản được (UC-15). Người dùng chưa sửa thông tin cá nhân hay đổi mật khẩu được (UC-20).
- **Lỗi, rủi ro:** khi chạy local, ứng dụng dùng tài khoản quản trị của PostgreSQL nên lớp chặn trong database bị bỏ qua (#109).
- **Test hiện có:** 45 unit test backend (đăng nhập, phân quyền, kiểm tra bảo mật), 25 test nghiệm thu trên app đang chạy, 3 kịch bản Playwright.

#### Module 2 — Nhập thuốc: gõ tay và giọng nói (Thành) ✅
- **Đã làm được:**
  - **Gõ tay:** tìm thuốc trong danh mục, gợi ý tên gần đúng khi gõ sai chính tả, so mã thuốc, nhà sản xuất, dạng bào chế, thành phần. Người dùng tự chọn sản phẩm; hệ thống không tự chọn kết quả đầu tiên.
  - **Giọng nói:** thu âm hoặc tải file WAV, Whisper chuyển thành chữ. Người dùng sửa bản chữ rồi gửi vào chatbot. Audio không được lưu; hệ thống lưu bản gốc và bản đã sửa.
  - **Quy trình xác nhận (chung cho mọi cách nhập):**
    - Mỗi lần nhập tạo một bản nháp có phiên bản.
    - Người dùng đồng ý rồi mới xác nhận danh sách.
    - Sửa sau khi đã xác nhận sẽ tạo phiên bản mới, và kết quả cũ không còn được dùng.
- **Còn thiếu:** máy chạy demo cần tải sẵn model Whisper.
- **Lỗi:** test giải mã giọng nói thật đang bị bỏ qua (B003, mức thấp).
- **Test hiện có:** 45 unit test (19 giọng nói, 17 gõ tay và gợi ý, 6 API, còn lại là tiện ích).

#### Module 3 — Nhập thuốc từ ảnh đơn thuốc, OCR (Trang) ✅
- **Đã làm được:**
  - Tải ảnh, cắt vùng, nhận dạng chữ tiếng Việt và tiếng Anh bằng Tesseract.
  - Đọc được nhiều kiểu đơn: bảng, danh sách đánh số, hóa đơn, bảng hàm lượng, danh sách cách dùng. Tự thử lại vùng đọc lỗi.
  - Người dùng sửa và lưu từng thuốc. Mô hình tiếng Việt và tiếng Anh đã có sẵn trong repo.
- **Lỗi, rủi ro:** ảnh đơn thuốc được lưu vào `data/local/module1/runs/` mà không ghi là của ai và không bao giờ bị xóa (#109).
- **Test hiện có:** 66 unit test backend về đọc đơn, 8 kịch bản Playwright cho màn hình xem lại OCR.

#### Module 4 — NLP và chatbot (Long) ⚠️
- **Đã làm được:**
  - Chatbot tiếng Việt chạy mô hình Qwen trên máy (Ollama).
  - Hiểu câu người dùng nói để lấy ra tên thuốc, liều và cách dùng. Hỏi lại khi thiếu thông tin. Lưu hội thoại theo từng người dùng.
  - Hỏi đáp ưu tiên dữ liệu có cấu trúc, sau đó mới tìm trong tài liệu.
  - Không có Ollama thì chatbot đề nghị người dùng nhập tay.
- **Còn thiếu:** phần trả lời thông tin thuốc đang bị tắt, vì chatbot chưa được nối với dữ liệu tham chiếu. Câu hỏi về tóm tắt sức khỏe và lịch nhắc trả về "chưa hỗ trợ". Địa chỉ Ollama đang cố định, không đổi được qua cấu hình (#107).
- **Lỗi:** một test chạy chatbot tương tác bị lỗi import (B002, mức thấp).
- **Test hiện có:** 123 unit test NLP.

#### Module 5 — Nhận diện thuốc và dữ liệu tham chiếu, Module 2 (Long) ⚠️
- **Đã làm được:** đối chiếu thuốc người dùng nhập với danh mục thuốc trong cơ sở dữ liệu (schema `msa_ref`), có API tra cứu tên thuốc và kiểm tra chính tả.
- **Còn thiếu:**
  - Chính backend tự báo mức "PARTIAL" cho phần nhận diện.
  - Màn hình rà soát dữ liệu tham chiếu của người rà soát (UC-14) còn dùng dữ liệu giả; quyền `catalog.review` và `catalog.edit` chưa được dùng (#104).
- **Lỗi:** một số test cần thư mục dữ liệu không có trong Git, nên báo lỗi trên máy mới clone (B001 → #95).
- **Test hiện có:** 91 unit test.

#### Module 6 — Đánh giá tương tác thuốc, Module 3 (Long) ⚠️
- **Đã làm được:**
  - Bộ máy đánh giá tương tác dựa trên dữ liệu DDInter. Kết quả lưu vào cơ sở dữ liệu kèm bằng chứng và mức độ bao phủ.
  - Khi thiếu dữ liệu, hệ thống báo "chưa đánh giá được". Nó **không bao giờ báo là an toàn**.
- **Vấn đề:** máy hiện tại không có thư mục `data/DDInter`, nên chưa chạy hay test được thật. Cần chuẩn bị dữ liệu cho máy demo và một bộ dữ liệu nhỏ để test (#95).
- **Test hiện có:** 62 unit test. Phần lớn đang báo lỗi vì thiếu dữ liệu.

#### Module 7 — Bác sĩ xem xét ca, HCP Review, Module 4 (Trang) ✅
- **Đã làm được:**
  - **Bệnh nhân:** chọn bác sĩ, đồng ý chia sẻ, tạo ca xem xét kết quả an toàn hoặc lịch nhắc.
  - **Bác sĩ:** xem hàng đợi ca, nhắn tin trong ca, ghi kết luận (chấp nhận, từ chối, yêu cầu sửa).
  - Chỉ người có quyền với ca mới xem được ca đó. Quyền được kiểm ở cả code lẫn cơ sở dữ liệu.
- **Lỗi:**
  - Gửi trùng yêu cầu khi yêu cầu cũ chưa xử lý (B007 → #108).
  - Việc bác sĩ tự duyệt ca của chính mình chỉ bị chặn ở database (#109).
  - Khi chưa cấu hình database, trang HCP hiện dữ liệu mẫu.
- **Test hiện có:** 12 unit test backend, 3 kịch bản Playwright, phần lớn trong 23 test nghiệm thu nhắc thuốc và HCP, 2 test tích hợp trên PostgreSQL thật.

#### Module 8 — Nhắc thuốc và theo dõi uống thuốc, Module 5 (Thành) ✅
- **Đã làm được:**
  - Tạo lịch uống từ thuốc đã xác nhận, bật và tắt nhắc, gửi lịch cho bác sĩ duyệt.
  - Danh sách liều hôm nay với các nút đã uống, bỏ qua, quên. Có sửa lại liều.
  - Lịch sử uống thuốc và tỉ lệ tuân thủ 7 ngày.
- **Còn thiếu:** chỉ nhắc ngay trong ứng dụng, chưa gửi thông báo ra điện thoại hay email.
- **Lỗi:**
  - Đề xuất đổi lịch không mang được nội dung mới (B005, mức cao).
  - Không bật lại được lịch hiện tại (B006). Cả hai cần migration 006 (#108).
  - Kích hoạt lịch thiếu một bước kiểm tra (#109).
- **Test hiện có:** 31 unit test, 5 kịch bản Playwright (nhắc thuốc và tính giờ nhắc).

#### Module 9 — Hồ sơ sức khỏe bệnh nhân (Thành) 🟡
- **Đã có:** bảng `patient_health_sources` và `patient_health_facts` trong cơ sở dữ liệu, cùng hàm lưu nguồn và dữ kiện sức khỏe.
- **Còn thiếu:**
  - Chưa có API. Màn hình `/profile` dùng dữ liệu giả.
  - Cần làm: dị ứng, bệnh nền, các trạng thái "không rõ" và "chưa cung cấp", ghi nguồn thông tin; chỉ bệnh nhân đó được sửa (#99).

#### Module 10 — Lịch sử, tóm tắt sức khỏe và chia sẻ (Long, Trang) 🟡
- **Đã có:** bảng `patient_health_summaries` và `summary_shares`, cùng hàm tạo tóm tắt, xác nhận tóm tắt, chia sẻ, thu hồi chia sẻ.
- **Còn thiếu:** chưa có API. Màn hình lịch sử và tóm tắt dùng dữ liệu giả; chia sẻ chỉ lưu tạm trên trình duyệt.
- **Cần làm:**
  - Lịch sử thuốc và kết quả an toàn (#101).
  - Tạo tóm tắt từ hồ sơ, thuốc, kết quả an toàn và tỉ lệ tuân thủ (#102).
  - Chia sẻ cho bác sĩ có hạn và thu hồi được, kèm màn hình xem của bác sĩ (#103).

#### Module 11 — Tủ thuốc cá nhân (Thành) 🟡
- **Đã có:** bảng `medication_cabinet_items` và hàm thêm thuốc vào tủ.
- **Còn thiếu:** chưa có API, chưa có màn hình.
- **Cần làm:** thêm, xem, sửa hạn dùng và xóa thuốc trong tủ (#100).

#### Module 12 — Hỗ trợ kỹ thuật, ticket (Trang) ❌
- **Đã có:** bảng `support_tickets` và `support_messages` kèm phân quyền trong cơ sở dữ liệu.
- **Còn thiếu:**
  - **Chưa có dòng code backend nào.** Màn hình ticket dùng dữ liệu giả (`demoTickets`).
  - Cần làm: người dùng báo lỗi; nhân viên hỗ trợ xem hàng đợi, nhận xử lý, trả lời và đổi trạng thái (#105).

## 3. So với yêu cầu PA5

| Yêu cầu PA5 | Hiện tại | Đạt chưa |
|---|---|---|
| a. Làm đủ mọi chức năng | 4 module chưa tích hợp, 1 module chưa có máy chủ, 4 module còn thiếu một phần (mục 2) | Chưa |
| b. Mỗi use case ≥3 test case, đã chạy, có test report | Có 114 test case từ PA4; 72 Pass, 42 chưa chạy. Phải chạy hết và ghi kết quả thật | Một phần |
| c.1 Unit test bằng testing agent, chạy bằng 1 lệnh | Đã có khoảng 790 test Python, nhưng chưa có lệnh chạy chung và chưa có testing agent | Chưa |
| c.2 Test giao diện tự động ≥5 kịch bản mỗi use case, phủ ≥80% chức năng | Chỉ UC-01, 02, 05 đủ 5 kịch bản | Chưa |
| c.3 Độ phủ code ≥80% (dòng lệnh, hàm, nhánh) | Chưa cài công cụ đo nên chưa có con số | Chưa |
| c.4 Báo cáo automated testing | Chưa có | Chưa |
| d. Tracking trên GitHub | Có board và 36 issue chia theo ngày; cần cập nhật đều | Đang làm |
| e. Weekly report | Làm trên Google Docs | Đang làm |
| f. Thuyết trình và vấn đáp | Chưa chuẩn bị slide và câu hỏi | Chưa |

## 4. Vấn đề thực tế khi demo và vấn đề phạm vi

Những vấn đề dưới đây không phải lỗi code. Chúng là rủi ro khiến **demo hỏng hoặc bị hỏi khó**, và cần quyết định sớm.

Tình trạng máy hiện tại (ngày 08/12): chưa cài Ollama, chưa tải model Whisper, không có dữ liệu DDInter. Máy có GPU RTX 4060 8 GB.
Vì vậy, nếu demo ngay bây giờ thì **chatbot, nhập bằng giọng nói và kiểm tra tương tác thuốc đều chưa chạy được** trên máy này.

| # | Vấn đề | Vì sao là vấn đề | Đề xuất | Ai quyết |
|---|---|---|---|---|
| 1 | **Model chatbot quá lớn**: Qwen `qwen3.5:9b` chạy qua Ollama | 9 tỷ tham số. Theo ước tính, chưa đo trên máy demo: cần tải vài GB và cần nhiều RAM hoặc GPU. Chạy bằng CPU rất chậm. Code chờ tối đa 60 giây (`NLP_OLLAMA_TIMEOUT`), quá thời gian thì chatbot bảo người dùng nhập tay. Ngoài ra, huấn luyện hay đánh giá chất lượng mô hình ngôn ngữ vượt ra ngoài trọng tâm môn Software Engineering. | Đổi sang model nhỏ hơn qua `NLP_OLLAMA_MODEL` và đo thời gian trả lời trên máy demo. Định vị chatbot là **tính năng phụ, có phương án dự phòng là nhập tay**. Quay sẵn video dự phòng. Trong unit test, luôn giả lập (mock) Ollama. | Long, cả nhóm |
| 2 | **Nhập bằng giọng nói cần model Whisper** (`small`) | Model chỉ được tải ở lần dùng đầu tiên, nên cần mạng lúc đó. Chạy bằng CPU thì chậm; dùng GPU cần cài thêm thư viện CUDA. | Tải model sẵn trên máy demo. Chuẩn bị file WAV mẫu ngắn. Nếu chậm, giảm `WHISPER_MODEL_SIZE` xuống `base`. | Thành |
| 3 | **Kiểm tra tương tác thuốc cần dữ liệu DDInter** không có trong Git | Không có dữ liệu thì UC-03 chỉ báo "chưa đánh giá được". Muốn dựng lại dữ liệu phải có các file CSV gốc từ repo nghiên cứu cũ (`scripts/provision-data.ps1`). Cần kiểm tra giấy phép sử dụng trước khi đưa vào bài nộp. | Chuẩn bị dữ liệu đầy đủ cho **một máy demo**, cộng **một bộ dữ liệu nhỏ, tự tạo** để test chạy trên mọi máy (#95). Nói rõ trong slide rằng ứng dụng không đưa ra kết luận y khoa. | Long |
| 4 | **Phạm vi quá rộng**: 20 use case, 12 module, cộng 3 thành phần AI | 2 tuần phải làm đồng thời: viết API cho 5 module, unit test đạt 80%, ≥100 kịch bản Playwright, báo cáo và slide. Dễ dàn trải, cái gì cũng dở dang. | Ưu tiên theo thứ tự: chức năng lõi đang chạy → module có sẵn database → test và coverage → tài liệu. Nếu trễ, hạ UC-19 (tủ thuốc, vốn là "Future Feature" từ PA3) và phần ticket xuống mức tối giản. Giữ đủ ≥3 test case mỗi UC, và ghi rõ giới hạn thay vì bỏ trống. | Cả nhóm (Trang chốt) |
| 5 | **Coverage 80% trên toàn bộ code rất khó** | Repo có nhiều code nghiên cứu và công cụ (OCR, NLP, nhập dữ liệu DAV, script). Tính hết thì tỉ lệ sẽ thấp. | Khai báo rõ phạm vi đo trong `.coveragerc` (API và các module nghiệp vụ chính) và giải thích phần bị loại trừ. **Đo con số thật trước** rồi mới đặt mục tiêu (#96). | Trang |
| 6 | **Cài đặt phức tạp** | Cần Windows (script viết cho PowerShell), Python 3.14, Node 24, PostgreSQL có `pg_dump`. Giảng viên khó tự chạy lại. | README đã có hướng dẫn từng bước và chế độ xem nhanh không cần PostgreSQL. Demo trên máy đã cài sẵn. Thử cài lại từ đầu trên máy của một thành viên khác trước ngày thuyết trình. | Trang |
| 7 | **Thông báo nhắc thuốc chỉ hiện trong ứng dụng** | Người xem demo có thể hỏi "điện thoại có báo không?". | Ghi rõ là giới hạn đã biết. Gửi thông báo đẩy (push) nằm ngoài phạm vi môn học. | Thành |
| 8 | **Độ chính xác OCR với ảnh đơn thuốc thật chưa được đo** | Ảnh chụp mờ, nghiêng hoặc viết tay có thể đọc sai. | Demo bằng ảnh mẫu đã thử trước. Luôn cho người dùng sửa và xác nhận, đây là thiết kế đã có. Không dùng đơn thuốc thật của người bệnh. | Trang |
| 9 | **Dung lượng bài nộp** | Repo, dữ liệu và model có thể vượt 10 MB. | Không đưa model và dữ liệu vào file zip. Nộp kèm link Google Drive đã mở quyền (#130). | Trang |

## 5. Những điểm cần sửa

**Lỗi và rủi ro bảo mật:**
- Khi chạy trên máy, ứng dụng dùng tài khoản quản trị của PostgreSQL, nên lớp chặn truy cập dữ liệu trong database không có tác dụng. Lớp kiểm tra trong code vẫn hoạt động. → #109
- Ảnh đơn thuốc tải lên được lưu lại mà không ghi là của ai và không bao giờ bị xóa. → #109
- Một vài kiểm tra nhỏ trong phần bác sĩ review và lịch nhắc. → #109

Tin tốt: **chưa thấy lỗ hổng cho phép bệnh nhân này xem dữ liệu của bệnh nhân khác.** Điều này vẫn cần test để xác nhận.

**Lỗi còn tồn từ PA4:** B001 (thiếu dữ liệu thuốc khi chạy test → #95), B005, B006, B007 (đề xuất lịch nhắc → #108).

**Tài liệu cũ:** hai tài liệu kiến trúc và phân quyền viết ngày 14/11 không còn đúng với code. → #110

## 6. Ai làm gì tiếp theo

| Người | Việc chính |
|---|---|
| **Trang** | Công cụ đo coverage và lệnh chạy test (#96, #97); chia sẻ tóm tắt (#103), ticket hỗ trợ (#105), tài khoản (#106), sửa bảo mật (#109); khung testing agent (#114); báo cáo automated testing, tracking, release, nộp bài |
| **Long** | Dữ liệu thuốc cho test (#95); lịch sử (#101), tóm tắt sức khỏe (#102), dữ liệu tham chiếu (#104), chatbot (#107); unit test phần NLP và an toàn thuốc (#117); slide (#127) |
| **Thành** | Danh sách feature (#98); hồ sơ sức khỏe (#99), tủ thuốc (#100), migration lịch nhắc (#108); workbook test case và test report (#111, #113); unit test phần nhắc thuốc và giọng nói (#116); demo (#128) |

Hạn chót từng việc nằm trong milestone theo ngày trên GitHub. Mỗi issue có mục *Depends on* cho biết phải chờ việc nào xong trước.

## 7. Lưu ý về độ tin cậy của đánh giá này

- Đánh giá được làm bằng cách **đọc code, database, test và tài liệu** ngày 08/12/2026.
- Đợt này **chưa chạy bộ test**. Chỉ có một lần chạy thử bản xem trước không cần PostgreSQL: máy chủ, giao diện và đăng nhập tài khoản demo đều hoạt động.
- Đã kiểm tra trực tiếp trên máy ngày 08/12: không tìm thấy Ollama, cache model Whisper hay thư mục `data/DDInter`.
- Các con số test (644 pass, 85 error…) lấy từ lần chạy cuối của PA4.
- Kết luận chính thức sẽ cập nhật sau khi chạy lại toàn bộ test trong PA5.
