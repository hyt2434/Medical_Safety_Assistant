# Đồ án đang ở đâu? (Tình trạng ngày 08/12/2026)

Tài liệu này giải thích ngắn gọn, không cần đọc code, để cả nhóm biết đồ án đã làm được gì, còn thiếu gì và cần làm gì để đạt PA5.
Bản kỹ thuật có dẫn chứng từng file: [`vv/01-project-audit.md`](vv/01-project-audit.md). Danh sách việc: [`PA5-Plan.md`](PA5-Plan.md).

## 1. Kết luận nhanh

- **Phần lõi của ứng dụng đã chạy thật.** Đăng nhập, nhập thuốc (gõ tay, chụp ảnh đơn thuốc, giọng nói), gửi bác sĩ xem xét, nhắc uống thuốc và theo dõi việc uống thuốc đều đi hết đường: giao diện → máy chủ → cơ sở dữ liệu.
- **Còn khoảng một nửa số use case mới chỉ có giao diện mẫu**: màn hình có, nhưng dữ liệu là dữ liệu giả, không được lưu lại.
- **Chưa đạt yêu cầu PA5.** Thiếu chức năng, chưa đo được độ phủ (coverage) của test, và số kịch bản test tự động chưa đủ.
- **Vẫn kịp hoàn thành** nếu cả nhóm làm theo các issue #95–#130. Cơ sở dữ liệu cho những phần còn thiếu đã có sẵn, nên chủ yếu còn phải viết phần máy chủ (API) và nối giao diện vào.

## 2. Từng chức năng đang ở mức nào

Ý nghĩa ký hiệu:
- ✅ chạy thật và lưu dữ liệu
- ⚠️ chạy được một phần
- ❌ chỉ có giao diện mẫu hoặc chưa có

| Use case | Chức năng | Mức | Ghi chú dễ hiểu |
|---|---|---|---|
| UC-01 | Đăng nhập | ✅ | Có khóa tài khoản, giới hạn số lần nhập sai mật khẩu, phân quyền theo vai trò. |
| UC-02 | Nhập và xác nhận thông tin thuốc | ✅ | Gõ tay, ảnh đơn thuốc (OCR), giọng nói, chatbot. OCR, giọng nói và chatbot cần cài thêm phần mềm AI trên máy chạy demo. |
| UC-03 | Kiểm tra an toàn thuốc | ⚠️ | Code đã có, nhưng máy hiện tại thiếu bộ dữ liệu tương tác thuốc (DDInter) nên chưa kiểm tra được. |
| UC-04, UC-05 | Gửi bác sĩ xem xét, bác sĩ xem xét ca | ✅ | Còn một lỗi: gửi trùng yêu cầu khi yêu cầu cũ chưa xử lý (B007). |
| UC-06..UC-09 | Lịch nhắc, ghi nhận liều, lịch sử uống thuốc | ✅ | Nhắc ngay trong ứng dụng, chưa gửi thông báo ra điện thoại. Còn 2 lỗi về đề xuất đổi lịch (B005, B006). |
| UC-10 | Xem lịch sử thuốc và an toàn | ❌ | Màn hình dùng dữ liệu giả. |
| UC-11 | Hỏi đáp về thuốc | ⚠️ | Chatbot chạy được, nhưng phần trả lời thông tin thuốc đang bị tắt. |
| UC-12 | Tạo bản tóm tắt sức khỏe | ❌ | Màn hình dùng dữ liệu giả. |
| UC-13 | Chia sẻ tóm tắt cho bác sĩ | ❌ | Chỉ lưu tạm trên trình duyệt. |
| UC-14 | Rà soát dữ liệu thuốc tham chiếu | ❌ | Màn hình dùng dữ liệu giả. |
| UC-15 | Quản lý tài khoản và vai trò | ⚠️ | Cấp và thu hồi vai trò được; chưa tạo, khóa hay mở khóa tài khoản được. |
| UC-16, UC-17 | Báo lỗi kỹ thuật, xử lý yêu cầu hỗ trợ | ❌ | Chưa có phần máy chủ. |
| UC-18 | Hồ sơ sức khỏe bệnh nhân | ❌ | Màn hình dùng dữ liệu giả. |
| UC-19 | Tủ thuốc cá nhân | ❌ | Chưa có. |
| UC-20 | Tài khoản cá nhân | ⚠️ | Chỉ xem được thông tin; chưa sửa thông tin hay đổi mật khẩu được. |

Tóm lại, trong 20 use case:
- **8 chạy thật hoàn toàn**: UC-01, 02, 04, 05, 06, 07, 08, 09.
- **4 chạy một phần**: UC-03, 11, 15, 20.
- **8 chỉ có giao diện mẫu hoặc chưa có**: UC-10, 12, 13, 14, 16, 17, 18, 19.

## 3. So với yêu cầu PA5

| Yêu cầu PA5 | Hiện tại | Đạt chưa |
|---|---|---|
| a. Làm đủ mọi chức năng | 12 use case chưa xong hoàn toàn (mục 2) | Chưa |
| b. Mỗi use case ≥3 test case, đã chạy, có test report | Có 114 test case từ PA4; 72 Pass, 42 chưa chạy. Phải chạy hết và ghi kết quả thật | Một phần |
| c.1 Unit test bằng testing agent, chạy bằng 1 lệnh | Đã có khoảng 790 test Python, nhưng chưa có lệnh chạy chung và chưa có testing agent | Chưa |
| c.2 Test giao diện tự động ≥5 kịch bản mỗi use case, phủ ≥80% chức năng | Chỉ UC-01, 02, 05 đủ 5 kịch bản | Chưa |
| c.3 Độ phủ code ≥80% (dòng lệnh, hàm, nhánh) | Chưa cài công cụ đo nên chưa có con số | Chưa |
| c.4 Báo cáo automated testing | Chưa có | Chưa |
| d. Tracking trên GitHub | Có board và 36 issue chia theo ngày; cần cập nhật đều | Đang làm |
| e. Weekly report | Làm trên Google Docs | Đang làm |
| f. Thuyết trình và vấn đáp | Chưa chuẩn bị slide và câu hỏi | Chưa |

## 4. Những điểm cần sửa

**Lỗi và rủi ro bảo mật:**
- Khi chạy trên máy, ứng dụng dùng tài khoản quản trị của PostgreSQL, nên lớp chặn truy cập dữ liệu trong database không có tác dụng. Lớp kiểm tra trong code vẫn hoạt động. → #109
- Ảnh đơn thuốc tải lên được lưu lại mà không ghi là của ai và không bao giờ bị xóa. → #109
- Một vài kiểm tra nhỏ trong phần bác sĩ review và lịch nhắc. → #109

Tin tốt: **chưa thấy lỗ hổng cho phép bệnh nhân này xem dữ liệu của bệnh nhân khác.** Điều này vẫn cần test để xác nhận.

**Lỗi còn tồn từ PA4:** B001 (thiếu dữ liệu thuốc khi chạy test → #95), B005, B006, B007 (đề xuất lịch nhắc → #108).

**Tài liệu cũ:** hai tài liệu kiến trúc và phân quyền viết ngày 14/11 không còn đúng với code. → #110

## 5. Ai làm gì tiếp theo

| Người | Việc chính |
|---|---|
| **Trang** | Công cụ đo coverage và lệnh chạy test (#96, #97); chia sẻ tóm tắt (#103), ticket hỗ trợ (#105), tài khoản (#106), sửa bảo mật (#109); khung testing agent (#114); báo cáo automated testing, tracking, release, nộp bài |
| **Long** | Dữ liệu thuốc cho test (#95); lịch sử (#101), tóm tắt sức khỏe (#102), dữ liệu tham chiếu (#104), chatbot (#107); unit test phần NLP và an toàn thuốc (#117); slide (#127) |
| **Thành** | Danh sách feature (#98); hồ sơ sức khỏe (#99), tủ thuốc (#100), migration lịch nhắc (#108); workbook test case và test report (#111, #113); unit test phần nhắc thuốc và giọng nói (#116); demo (#128) |

Hạn chót từng việc nằm trong milestone theo ngày trên GitHub. Mỗi issue có mục *Depends on* cho biết phải chờ việc nào xong trước.

## 6. Lưu ý về độ tin cậy của đánh giá này

- Đánh giá được làm bằng cách **đọc code, database, test và tài liệu** ngày 08/12/2026.
- Đợt này **chưa chạy bộ test**. Chỉ có một lần chạy thử bản xem trước không cần PostgreSQL: máy chủ, giao diện và đăng nhập tài khoản demo đều hoạt động.
- Các con số test (644 pass, 85 error…) lấy từ lần chạy cuối của PA4.
- Kết luận chính thức sẽ cập nhật sau khi chạy lại toàn bộ test trong PA5.
