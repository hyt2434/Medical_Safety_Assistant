# Nhật ký phát triển và thử nghiệm OCR

## OCR-33 — 2026-12-17: màn hình duyệt hiện ảnh gốc của từng trường

- Trước đây màn hình duyệt chỉ có một cảnh báo chung "ảnh có chỗ chưa rõ". Người dùng không biết trường nào đọc từ chữ mờ, và phải tự dò lại trên ảnh toa.
- Backend: `application/evidence.py` tìm lại các từ OCR của từng trường, trả `field_evidence` (khung theo pixel ảnh đầy đủ, confidence thấp nhất, cờ dưới 70) trong `raw_output.parsed.medications[]`. Mỗi thuốc chỉ tìm trong đoạn của chính nó, nên giá trị lặp lại lấy đúng hàng. Không tìm thấy thì không trả, không sửa giá trị nào.
- Frontend: `OcrEvidence.tsx` cắt phần ảnh từ tệp người dùng vừa chọn (URL `blob:` trong tab, thu hồi khi nhập toa mới), hiện dưới mỗi ô của `EntryEditor`. Ô có chữ mờ viền vàng kèm chú thích, và bảng đối chiếu ghi "Chữ trên ảnh không rõ" ở tên/hàm lượng. Sửa giá trị thì bỏ cờ. `MedicineSpelling` giữ nguyên.
- Đo định vị (chỉ đếm): ảnh thật 41/42 tên, 20/24 hàm lượng, 25/32 số lượng, 38/41 cách dùng; tổng hợp 157/159 tên, 109/115 hàm lượng, 154/156 cách dùng; không khung nào ra ngoài ảnh. Trường được gắn cờ chữ mờ nhiều nhất là cách dùng (27/38 trên ảnh thật).
- Kết quả trích xuất không đổi so với OCR-32 trên 13 ảnh thật (recall 0,915, tên đúng 0,830, CER 0,141); trung vị 6,1 giây (3 request song song).
- Giới hạn: bằng chứng chỉ có ngay sau khi đọc ảnh trong tab đó; tải lại trang thì mất crop (không lưu, không phục vụ lại ảnh toa từ máy chủ). Nếu số thuốc trả về khác số mục mới tạo thì không ghép bằng chứng.
- Kiểm thử: `tests/backend/test_field_evidence.py` (6 test), Playwright `ocr-review.spec.ts` thêm 2 test (crop và cờ chữ mờ, sửa giá trị bỏ cờ, nhập toa mới xóa crop; không có bằng chứng thì không hiện crop).

## OCR-32 — 2026-12-17: một tiến trình Tesseract cho mỗi request

- Đo trước khi sửa (13 ảnh thật, tuần tự): trung vị 9,9 giây/request, 91% là thời gian gọi Node. Mỗi lần gọi tốn khoảng 1,6 giây chỉ để khởi động Node và nạp mô hình `vie+eng` (đo trên ảnh 200×40px), trong khi một lần đọc toàn trang khoảng 2,9 giây; request nhiều thuốc gọi tới 14 lần.
- `node/local_ocr.cjs --serve N`: giữ N worker đã nạp mô hình, nhận lệnh JSON theo dòng trên stdin, ghi file kết quả cùng định dạng; đặt lại PSM ở mỗi lệnh để worker dùng lại không giữ PSM cũ. Chế độ chạy một lần giữ nguyên.
- `application/tesseract.py::TesseractSession`: khởi động không chờ (nạp mô hình song song với tiền xử lý ảnh), đọc hai biến thể toàn trang song song trên 2 worker, dùng tiếp cho đọc lại lịch dùng/sản phẩm/bảng kê. Không khởi động được hoặc quá thời gian thì đóng phiên và quay về mỗi lần đọc một tiến trình. `rechecks/*` nhận phiên hoặc đường dẫn script (`run_ocr`).
- Kết quả: trung vị tuần tự 9,9 → 6,5 giây (−34%). Chạy 3 request song song như các lần đo trước: ảnh thật 17,1 → 6,4 giây, tổng hợp 8,2 → 2,3 giây (nhanh hơn cả trước OCR-29: 7,7 và 3,7 giây). Đầu ra OCR/parser giống hệt OCR-30 trên cả 61 ảnh đánh giá.
- Kiểm thử: `tests/backend/test_tesseract_session.py` (chạy Node thật nếu có: phiên cho cùng kết quả với chạy một lần, hai lệnh song song, PSM không bị giữ giữa các lệnh; quay về chạy một lần khi script không khởi động được). Test cũ của rechecks/service không phải sửa.

## OCR-31 — 2026-12-17: thử VietOCR (theo đề tài ĐHQG-HCM), giữ Tesseract

- Bối cảnh: đề tài "Nhận diện tên thuốc trên đơn thuốc bản in dựa trên mạng nơ-ron tích chập" (ĐHQG-HCM, nghiệm thu 15/02/2025) dùng CRAFT phát hiện chữ + VietOCR nhận dạng. Benchmark OCR-26 chưa thử VietOCR, nên thử trước khi kết luận giữ Tesseract.
- Thiết lập: VietOCR 0.3.13 (`vgg_transformer`, mã Apache-2.0, trọng số tải từ vocr.vn), PyTorch 2.6 CUDA 12.4 trên RTX 4060, Python 3.12 trong `tmp/vietocr-venv` (gitignored, không thêm dependency runtime). Khung dòng lấy từ Tesseract trên cả hai biến thể ảnh, tách tại khoảng trống rộng (mỗi cột một crop), VietOCR đọc lại từng crop. Ảnh không rời máy.
- Đo nhận dạng thuần bằng `compare_vietocr.py` (không qua parser): với mỗi thuốc đã gán nhãn, CER của dòng (hoặc hai dòng liền kề) khớp nhất, lấy biến thể ảnh tốt hơn:

  | Tập | CER Tesseract | CER VietOCR | Cận trên khi kết hợp (luôn chọn đúng engine) | Tên xuất hiện đúng (Tesseract / VietOCR) | Thời gian mỗi biến thể (Tesseract / VietOCR GPU) |
  |---|---|---|---|---|---|
  | Ảnh thật (47 thuốc) | 0,073 | 0,076 | 0,059 | 0,957 / 0,979 | 6,6 / 12,9 giây |
  | Tổng hợp (172 thuốc) | 0,047 | 0,086 | 0,042 | 0,953 / 0,901 | 2,4 / 3,6 giây |

  Ảnh thật: hai engine gần như ngang nhau (VietOCR thấy đúng thêm 1/47 tên). Ảnh tổng hợp: Tesseract tốt hơn rõ, nhất là ảnh scan sạch (CER 0,001 so với 0,133). Tập ảnh thật nhỏ, chưa đủ để kết luận VietOCR tốt hơn trên ảnh thật.

- Toàn bộ parser trên chữ của VietOCR (tọa độ từng từ ước lượng từ khung đoạn, vì VietOCR chỉ trả chữ cả dòng): thuốc tìm được 0,702 (ảnh thật) và 0,698 (tổng hợp), so với 0,915 và 0,837 của Tesseract. Parser hiện dựa vào tọa độ từng từ của Tesseract nên phép so này bất lợi cho VietOCR.
- Phát hiện vùng chữ không phải điểm yếu: với Tesseract, cả 47/47 thuốc thật có dòng chữ khớp CER ≤ 0,5 ở ít nhất một biến thể (36/47 ≤ 0,1), nên chưa thử thêm detector riêng (CRAFT/PaddleOCR det).
- Quyết định: không thêm `OCR_ENGINE=vietocr`; giữ Tesseract. VietOCR không thắng rõ (ngang trên ảnh thật, kém trên ảnh tổng hợp), chậm hơn, và cần PyTorch/GPU trong runtime. Kết hợp hai engine chỉ có cận trên giảm CER khoảng 0,005–0,014. Có thể xem lại khi có thêm ảnh thật có nhãn hoặc fine-tune VietOCR trên ảnh toa.
- Tái hiện: `apps/backend/scripts/compare_vietocr.py` (hướng dẫn cài môi trường trong docstring); kết quả chi tiết ghi vào `data/local/module1/eval/results/` (gitignored).

## OCR-30 — 2026-12-17: parser dự phòng theo dòng và xóa đường kẻ bảng

- Nguyên nhân còn lại sau OCR-29: mỗi parser cũ khớp đúng một mẫu toa (tiêu đề cố định, dấu `x`, dòng `Cộng khoản`, hằng số pixel). Lệch mẫu một chút là mất thuốc, hoặc `usage_list` nhận bừa dòng của trang bên cạnh.
- Thêm `parsing/rows.py` (`row_anchored`): một dòng là thuốc khi có ≥ 2 dấu hiệu độc lập (số thứ tự kể cả `l.`/`I.`/`|.`, hàm lượng, cột "số + đơn vị", cách dùng ngay dưới), và cả danh sách phải có cách dùng hoặc số lượng ở ≥ 1/2 số dòng. Loại dòng nhãn bệnh nhân, dòng cách dùng (kể cả bị đọc sai chữ đầu như "Nady uống"), mọi thứ sau chân toa; chữ ở cột/trang khác không ghép vào tên. Giá trị giữ nguyên bản chép, mọi trường bị gắn cờ, `FALLBACK_LAYOUT`.
- `dispatcher.py`: `rows.py` chạy trước `usage_list.py` khi không mẫu nào nhận ra trang. Mẫu đã nhận ra bố cục nhưng báo lỗi kiểm chứng thì `rows.py` chỉ được dùng khi danh sách kết thúc bằng chân toa rõ ràng; giữ nguyên test cũ "không tự kéo dài thuốc cuối khi không có điểm kết thúc".
- `legacy.py`: dung sai 120px/16px của tiêu đề "Thuốc điều trị" giãn theo chiều cao chữ (không đổi ở cỡ chữ cũ).
- Tiền xử lý: tô màu giấy lên nét ngang > 10 lần và nét dọc > 6 lần chiều cao chữ (kẻ bảng, mép giấy). Đã thử chỉ xóa khi có bảng (≥ 2 nét mỗi chiều): kém hơn trên tập tổng hợp (thuốc tìm được 0,797 so với 0,837) nên không chọn. Đánh đổi đã biết: ảnh thật 359px mất 1 thuốc vì đường chấm cạnh chữ cũng bị xóa.
- Không dùng danh mục DAV làm điều kiện nhận dòng: danh mục chỉ có khoảng 10/39 tên thuốc trên toa thật đã gán nhãn (phần lớn biệt dược). Tập tổng hợp lấy tên từ danh mục nên sẽ đánh giá quá cao cách này.
- Kết quả pipeline đầy đủ, sau OCR-29 → sau OCR-30:

  | Tập | Thuốc tìm được | Precision | Tên đúng | Số lượng đúng | CER sản phẩm | Tách được cấu trúc | Thời gian trung vị |
  |---|---|---|---|---|---|---|---|
  | Ảnh thật (13 ảnh, 47 thuốc) | 0,787 → 0,915 | 0,925 → 1,000 | 0,723 → 0,830 | 0,538 → 0,641 | 0,292 → 0,141 | 0,846 → 1,000 | 12,0 → 17,1 giây |
  | Tổng hợp (48 ảnh, 172 thuốc) | 0,750 → 0,837 | 0,915 → 0,906 | 0,733 → 0,779 | 0,337 → 0,645 | 0,323 → 0,202 | 0,896 → 0,958 | 5,4 → 8,2 giây |

- Lưu ý đo: luật của `rows.py` được chỉnh khi xem lỗi trên chính 13 ảnh thật nên số ảnh thật có thể lạc quan; tập tổng hợp (không dùng để chỉnh luật ngoài việc phát hiện lỗi chung) là kiểm tra độc lập hơn. Cần thêm ảnh thật mới để xác nhận.
- Còn yếu: bảng kẻ ô có cột Hàm lượng riêng (0,656), ảnh điện thoại khó (0,643); thời gian tăng do ảnh lớn hơn và đọc lại vùng trên nhiều thuốc hơn — xử lý ở bước worker Node chạy lâu dài.
- Kiểm thử: `tests/backend/test_row_anchored.py` (9 test: bố cục, số thứ tự lỗi OCR, `x 10 ngày = 20 Viên`, trang bên cạnh, nhãn bệnh nhân và lời dặn đánh số, xét nghiệm có hàm lượng nhưng không có cách dùng, một thuốc, dừng ở chân toa, thứ tự dispatcher) và 2 test xóa đường kẻ trong `test_preprocessing.py`.

## OCR-29 — 2026-12-17: bộ đo end-to-end, deskew và phóng theo chiều cao chữ

- Thêm `apps/backend/scripts/evaluate_ocr.py`: chạy đúng `LocalOcrService` trên một manifest, chấm thuốc tìm được (ghép tham lam, tương đồng ≥ 0,6), tên đúng, số lượng đúng, CER dòng sản phẩm (bỏ khoảng trắng), thời gian. Kết quả chi tiết và nhãn nằm trong `data/local/module1/eval/` (gitignored); console chỉ in số tổng hợp.
- Thêm `apps/backend/scripts/ocr_synthetic.py`: toa tổng hợp từ danh mục thuốc, 3 bố cục (đánh số, bảng, bảng kẻ ô có cột Hàm lượng) × 4 kiểu chụp (scan, điện thoại nhẹ, điện thoại khó, ảnh nhỏ 380–620px). Thông tin bệnh nhân là giả.
- Bộ đo ảnh thật: 13 ảnh khác nhau trong các run cục bộ, 47 thuốc gán nhãn tay (chỉ thông tin thuốc). Tập nhỏ, một số ảnh cùng một toa; chỉ dùng để so sánh trước/sau, không suy ra độ chính xác lâm sàng.
- Phát hiện: chữ trên ảnh thật cao trung vị 6–12px; biến thể CV cũ (`scan_gray_v1`) gần như không được chọn và tự nó làm giảm kết quả. Thử 9 biến thể (gốc, cũ, phóng 24/32/40px, cân sáng, deskew…) chỉ với OCR + parser; deskew + phóng 32px kết hợp quy tắc "nhiều mục hơn thắng" tốt nhất trên cả hai tập. Cân sáng (chia nền) không giúp thêm nên không đưa vào.
- Kết quả pipeline đầy đủ, trước → sau (cùng máy, 3 tiến trình song song):

  | Tập | Thuốc tìm được | Tên đúng | Số lượng đúng | CER sản phẩm | Đúng số thuốc | Thời gian trung vị |
  |---|---|---|---|---|---|---|
  | Ảnh thật (13 ảnh, 47 thuốc) | 0,745 → 0,787 | 0,660 → 0,723 | 0,436 → 0,538 | 0,325 → 0,292 | 0,538 → 0,692 | 7,7 → 12,0 giây |
  | Tổng hợp (48 ảnh, 172 thuốc) | 0,651 → 0,750 | 0,610 → 0,733 | 0,302 → 0,337 | 0,423 → 0,323 | 0,417 → 0,583 | 3,7 → 5,4 giây |

- Đánh đổi: chậm hơn vì OCR trên ảnh lớn hơn; xử lý ở bước worker Node chạy lâu dài. Còn lại: bảng kẻ ô (thuốc tìm được 0,574), ảnh nhỏ (0,641), 2/13 ảnh thật vẫn `STRUCTURE_NOT_RECOGNIZED` — thuộc bước parser.
- Kiểm thử: `tests/backend/test_preprocessing.py` cập nhật (ảnh trắng không bị phóng; chữ nhỏ được phóng; ảnh nghiêng 4° được xoay, không cắt; chọn biến thể nhiều mục hơn; bằng số mục mà giá trị đổi thì giữ gốc).

## OCR-26 — 2026-11-15: benchmark local và chọn vùng toa

- Snapshot trước thay đổi: `64ad9da2`. So sánh Tesseract.js vie+eng với PaddleOCR 3.3.2 / PP-OCRv5 Latin mobile trên 3 ảnh in, 9 crop dòng có bản chép (446 ký tự). CER tương ứng 27/446 và 116/446; giữ Tesseract. Chưa đo tập độc lập, recall toàn toa hoặc chữ viết tay; không suy độ chính xác lâm sàng từ điểm này.
- Ảnh hai phần toa: toàn ảnh đọc được chữ nhưng parser trả 0 mục; vùng trái trả 3 mục bằng cùng service. Không khẳng định đã đọc đủ phần phải hoặc mọi tên/liều đều đúng.
- Thêm `region` tùy chọn trong multipart API; kiểm tra biên và kích thước, cắt sau xoay EXIF, lưu ma trận quy đổi tọa độ. UI hỗ trợ kéo khung và nhập biên bằng bàn phím.
- Giữ văn bản của cả hai biến thể kể cả khi parser thất bại; phân biệt `NO_TEXT_DETECTED` và `STRUCTURE_NOT_RECOGNIZED`. UI hiển thị cảnh báo, bằng chứng, ứng viên sản phẩm và cách dùng; không tự ghi đè/xác nhận.
- Lưu `result.json` cuối mỗi run trong thư mục ignored có sẵn. Không tải ảnh bệnh nhân lên dịch vụ ngoài. Paddle ở môi trường benchmark riêng, không đổi dependency runtime OCR.
- Runner, cấu hình, giới hạn và cách tái hiện: `apps/backend/src/module1_intake/ocr/README.md`, `apps/backend/scripts/benchmark_ocr.py`. Ảnh/manifest/kết quả riêng tư nằm trong `tmp/ocr-benchmark/`.
- Kiểm thử: các test OCR/API, test vùng đảo/ngoài ảnh/EXIF/ảnh nhỏ, giữ text khi parser lỗi; frontend build và Playwright chọn vùng → request → evidence → bản nháp chưa xác nhận. Bổ sung httpx2 cho Starlette 1.x TestClient.
- Chưa triển khai tự tách mọi trang, tự deskew/phối cảnh, nhận dạng chữ viết tay hoặc tự chọn ứng viên theo confidence. Chọn vùng là thao tác người dùng; phần ngoài vùng chưa được xử lý.

## OCR-25 — 2026-11-10: hoàn tất package OCR, bỏ file chuyển tiếp

- Chuyển service/mapping/selection vào application; API/internal models vào models. Gốc OCR chỉ còn README, __init__ và __main__, ngoài các package chức năng/node.
- common/__init__.py công khai plain, center, reading_lines; application/models cũng có API công khai và __all__. File __init__ không còn chỉ là marker trống.
- Cập nhật toàn bộ backend, script và test sang import mới rồi xóa 12 file chuyển tiếp tên cũ. Không duy trì hai đường dẫn code song song.
- Điều chỉnh đường dẫn Node và thư mục evidence sau khi chuyển service. Chưa thay đổi API HTTP hoặc quy tắc parser.
- 54 test xử lý đạt; chạy ảnh thực tế trả lại đủ 3 thuốc như trước khi dọn cấu trúc. Chưa chạy hai ApiTest do hạn chế TestClient đã ghi trước đó.

## OCR-24 — 2026-11-10: sắp xếp module theo trách nhiệm

- Tạo common, imaging, parsing, rechecks; giữ service/model/mapping tại gốc. Controller HTTP tiếp tục ở api/routes/ocr.py, chưa thêm tầng repository khi chưa nối database.
- Dispatcher tách khỏi parser bố cục ban đầu; headerless dùng helper từ legacy, tránh phụ thuộc ngược vào dispatcher. Hàm geometry dùng chung không còn thuộc parser bảng. Model dùng helper common.
- Gom các hàm tách sản phẩm vào parsing/products.py nhưng giữ nguyên từng chính sách để không thay đổi dữ liệu. Tách selection khỏi xử lý pixel. Các file cũ là alias tương thích, không nhân đôi implementation.
- 54 test xử lý đạt. Chạy lại ảnh trái thực tế, parsed JSON bằng kết quả trước refactor; đường dẫn Node/service hoạt động. Chưa chạy hai ApiTest do hạn chế TestClient đã ghi trước đây. Không thay đổi API/ERD, không tự xác nhận dữ liệu.
- Sơ đồ và hướng dẫn vị trí sửa code: apps/backend/src/module1_intake/ocr/README.md. Chưa gom subprocess retry trong đợt này để giữ chính sách timeout và evidence ổn định.

## OCR-23 — 2026-11-10: tách sản phẩm phối hợp và ngoặc trung tính

- Nhánh bảng chỉ có cột số lượng dùng parser sản phẩm riêng: tên + hàm lượng phối hợp + dung tích sau dấu phẩy; hỗ trợ mô tả ngoặc lồng cân bằng. Không tra tên thuốc, không sửa chữ, không cộng các hàm lượng.
- Nội dung ngoặc lưu parenthetical_raw, ingredient_raw để null. Không mặc định thương hiệu trong ngoặc là hoạt chất. Thay đổi áp dụng nhánh quantity_table; các nhánh cũ chưa chuyển toàn bộ sang trường trung tính.
- Bổ sung product_region và định tuyến quantity_table trong retry. Chỉ OCR lại khi product_structure/strength_structure chưa giải quyết, không đọc lại mọi vùng chỉ vì có tọa độ.
- Chạy service ảnh trái: 3 mục; Desloratadine/5mg, Liverterder/250mg +250mg, Crederm Lotion/5mg/g+20mg/g, dung tích 40ml. Đây là tách chuỗi OCR, chưa xác minh danh tính/độ chính xác chữ. Hướng dẫn vẫn sai và phải xác nhận.
- 54 test xử lý đạt; test mới bao gồm ngoặc lồng, hàm lượng phối hợp, dung tích, không suy hoạt chất, từ chối ngoặc hỏng/ký tự dư. Chưa test HTTP. Evidence: data/local/module1/test-output/cropped-quantity-result.json.

## OCR-22 — 2026-11-10: cột số lượng với số thứ tự sai

- Hỗ trợ bảng chỉ có tiêu đề Số lượng, dấu thứ tự dạng n/ và cột X thẳng hàng. Không bắt buộc số thứ tự liên tiếp; evidence giữ nguyên 1/, 2/, 4/ và thêm row_number_unverified. ordinal ánh xạ vẫn là vị trí danh sách.
- Tách X60/X01 thành số lượng khi có đơn vị bên cạnh. Ghép dòng mô tả ngoặc xuống dòng; cấu trúc phức tạp hoặc ngoặc lồng vẫn giữ raw và cảnh báo, không suy tên/hoạt chất/liều.
- Yêu cầu tối thiểu hai mục, cột số lượng đồng nhất, số lượng hợp lệ mỗi hàng và mốc kết thúc Lời/Ghi. Không áp dụng cho ảnh một mục bị cắt mất tên.
- Kiểm tra JSON người dùng và chạy service trên ảnh trái đã cắt: đủ 3 medication_entries. Evidence: data/local/module1/test-output/cropped-quantity-result.json. Console Windows gặp lỗi in dấu tiếng Việt sau khi lưu file; xử lý và ghi JSON đã hoàn tất. 53 test xử lý đạt; chưa chạy HTTP/Postman. Hai thuốc cấu trúc phức tạp vẫn cần kiểm tra, hướng dẫn OCR còn sai chữ.

## OCR-21 — 2026-11-10: cảnh báo đúng phiên bản ảnh

- Sửa cảnh báo luôn nói chọn CV kể cả selected_variant=normalized. Cảnh báo mới nêu đúng ảnh chuẩn hóa hoặc ảnh xử lý CV.
- Khi không tách được mục nào, không thêm cảnh báo chọn kết quả trích xuất; giữ review_guidance yêu cầu tải lại/kiểm tra thủ công và lỗi parser. COMPLETED vẫn là trạng thái hoàn tất xử lý, không xác nhận nội dung.

## OCR-20 — 2026-11-10: bố cục không tiêu đề bảng và yêu cầu ảnh rõ hơn

- Thêm nhánh nhận ĐƠN THUỐC, chuỗi số thứ tự liên tiếp, cột số lượng và hướng dẫn, kết thúc ở Lời dặn/Tái khám. Không yêu cầu hàm lượng, không suy liều từ số lượng. Nhánh này còn giới hạn ở dòng sản phẩm một dòng và số thứ tự đọc rõ.
- Khi OCR đã chạy nhưng cả hai bản không parse được, trả JSON giữ raw OCR, medications rỗng, review_guidance.action=REUPLOAD_OR_MANUAL_REVIEW; không còn chỉ HTTP 422 cho lỗi bố cục. Lỗi engine/file vẫn giữ cơ chế báo lỗi. COMPLETED chỉ là xử lý xong, không xác nhận dữ liệu.
- Có kết quả một phần: hướng dẫn xác nhận trường; nếu quá nửa mục không tách được sản phẩm, đề nghị tải ảnh rõ hơn hoặc kiểm tra thủ công. Đây là quy tắc mức độ thiếu cấu trúc, không phải phép đo độ mờ.
- Chạy thực tế thumb_1200_1711.png: OCR đọc PON THUOC và số 3 thành 1, chưa đủ bằng chứng để nhận danh sách. Đã giữ raw và trả hướng dẫn tải lại. Evidence: data/local/module1/test-output/headerless-result.json. Không tuyên bố khôi phục được ba thuốc.
- Test tổng hợp kiểm tra bố cục không tiêu đề, thuốc không hàm lượng, thời gian khác số lượng, từ chối thiếu cột số lượng/footer. Chưa kiểm tra lại HTTP/Postman.

## OCR-19 — 2026-11-10: thành phần–hàm lượng và ứng viên xác nhận

- Bổ sung components_raw cho chuỗi có nhiều cặp tên–hàm lượng rõ ràng, phân cách bằng dấu phẩy/chấm phẩy/dấu cộng. Giữ source_text từng cặp, không gộp hàm lượng và không suy thành phần thiếu. Trường đơn name/strength vẫn để trống với cấu trúc nhiều thành phần; dữ liệu mở rộng chưa ánh xạ database.
- Giới hạn phần đệm crop theo khoảng trống giữa dòng trước/sau. Không xóa nét bút hoặc cắt vào token; khi bbox chồng nhau vẫn giữ bằng chứng. Đây chưa phải phát hiện đường kẻ hay loại chữ viết tay.
- product_review_candidates nhóm ứng viên trùng nhau, tham chiếu product_rechecks bằng chỉ số bắt đầu từ 0, luôn PENDING. Nhiều biến thể giống nhau không được xem là xác nhận; không ghi đè medication_entries. Chỉ bổ sung backend, chưa có giao diện xác nhận.
- 49 test xử lý đạt, gồm ghép đúng từng hàm lượng và không suy giá trị thiếu, giữ nguyên kết quả gốc, nhóm ứng viên. Đối chiếu lại words trong JSON người dùng gửi; chưa chạy lại Tesseract/HTTP sau thay đổi này. Hai ApiTest chưa chạy vì vấn đề TestClient đã ghi trước đó.

## OCR-18 — 2026-11-10: giữ vùng tên thuốc và đọc lại sản phẩm chưa tách được

- Vấn đề: lọc cột theo cạnh trái làm mất token tên chạm ranh giới STT; tên chỉ có dấu `-` vẫn được chấp nhận; dấu câu cuối dòng cản trở tách hàm lượng.
- Thay đổi: lọc theo tâm token, giữ vùng sản phẩm từ ranh giới cột tên; hỗ trợ dạng tên(alias)-hàm lượng và loại dấu câu cuối dòng đứng riêng. Giữ nguyên product_raw/evidence_text. Tên không có chữ hoặc cấu trúc ngoặc hỏng vẫn cần kiểm tra, không đưa vào extracted_name như giá trị hợp lệ.
- Mở rộng: retry cho cả product_structure và strength_structure, dùng parser tương ứng với bố cục. Ba biến thể crop giữ nguyên/phóng 2x/phóng 2x tăng tương phản; tối đa 18 lượt trong deadline chung, thay mức 6 trước đây. Ứng viên và khác biệt giữ riêng, không ghi đè dữ liệu gốc. Không thay bảng database.
- Kiểm chứng: chạy service trên ảnh Bệnh viện E giữ đủ 6 mục, tách được tên/hàm lượng hai mục đầu; các mục khác vẫn có lỗi chữ, dấu ngoặc hoặc nhiễu nét bút. Sau chạy thực tế bổ sung chặn tên vỡ ngoặc và kiểm chứng bằng regression test. 48 test xử lý đạt; không chạy hai ApiTest do TestClient từng treo trong môi trường này. Chưa xác nhận lại HTTP/Postman.
- Giới hạn: crop có thể chứa nét bút và hướng dẫn lân cận; retry tăng thời gian và không bảo đảm đọc đúng. Không tự sửa tên, số hoặc suy liều từ tổng lượng thuốc. Evidence lần chạy service: data/local/module1/test-output/hospital-e-improved.json (trước chốt kiểm tra ngoặc).

## OCR-17 — 2026-11-09: bảng STT/tên thuốc-hàm lượng, Bệnh viện E

- Mẫu ảnh nhỏ có bảng 6 hàng, không có cột số lượng, có nét bút tay đè cạnh hướng dẫn. OCR mất nhiều STT, đọc mục 3 thành 5; parser cũ không nhận dãy liên tiếp. Hai lượt gốc/CV cùng lỗi làm thông báo lặp.
- Thêm nhánh nhận STT + Tên thuốc - Hàm lượng, tách dòng sản phẩm có mg/mcg và hướng dẫn kế tiếp, yêu cầu số hàng khớp Cộng khoản. Không dùng tên thuốc cụ thể hoặc điền số STT từ ảnh thủ công. Nếu thiếu footer hoặc số mục không khớp, trả lỗi để kiểm tra.
- Thứ tự trả về là vị trí hàng, cảnh báo row_number_unreadable. Giữ hướng dẫn raw; không chia tổng liều ngày để suy liều mỗi lần. Nét bút và tên sai vẫn có thể còn trong evidence; trường chưa tách chắc chắn không được xác nhận tự động.
- Gộp thông báo lỗi trùng giữa gốc/CV. Chạy service ảnh thực: COMPLETED, 6 medication_entries, chọn normalized. Evidence: data/local/module1/test-output/hospital-e.json và hospital-e-result.json. Chưa khẳng định đọc đúng mọi tên/hàm lượng.
- Giới hạn: cần header/tổng khoản và đơn vị mg/mcg ở từng hàng; không bao phủ thuốc chỉ có tên hoặc bố cục khác. Test thêm đủ 6 hàng và từ chối khi tổng khoản không khớp.

## OCR-16 — 2026-11-09: bảo toàn trường khi chọn ảnh CV

- Nguyên nhân: tổng điểm trường tăng từ 25 lên 26 nhưng mất lịch Neso, đường dùng Dobutane, thêm ký tự vào tên Miderix.
- Thay quy tắc lựa chọn: CV chỉ được chọn khi không thay đổi/mất trường đã có hoặc lịch dùng và có thêm trường. So sánh theo từng mục; tên, hàm lượng, hướng dẫn, đường dùng, lịch và các ô hóa đơn được bảo vệ. Chỉ bỏ khác biệt khoảng trắng khi so sánh chuỗi, không đoán chữ đúng.
- `preprocessing.selection_blockers` ghi lý do giữ gốc. Hai bản parsed và bằng chứng CV vẫn còn trong comparisons/artifact. Không trộn trường và tọa độ giữa hai phiên bản. Nếu chỉ một phiên bản parse được thì dùng bản đó, vẫn chờ xác nhận.
- Quy tắc bảo thủ có thể giữ lỗi của bản gốc; ưu tiên không tự thay thế giá trị mâu thuẫn. 44 test xử lý đạt, gồm mất đường dùng/lịch, đổi liều, đổi tên và bổ sung trường hợp lệ. Hai ApiTest chưa kiểm chứng lại.

## OCR-15 — 2026-11-09: tiền xử lý CV toàn trang, phiên bản scan_gray_v1

- Đã tích hợp preprocessing.py trước Tesseract: chuyển xám, phóng lớn tối đa 2x tới chiều rộng mục tiêu 1800px (giới hạn tăng kích thước theo pixel), CLAHE nhẹ khi khoảng tương phản p90-p10 nhỏ hơn 110. Không dùng ngưỡng đen trắng, erosion hoặc sharpen.
- Chưa thực hiện tự cắt mép giấy, sửa phối cảnh, deskew và loại bóng nền chuyên biệt. Không gọi phiên bản này là máy scan hoàn chỉnh: ảnh nhiều tờ chồng nhau cần cơ chế chọn trang đáng tin cậy trước khi cắt. Metadata ghi rõ crop disabled và deskew not_applied.
- Mỗi request chạy OCR trên ảnh chuẩn hóa gốc và ảnh CV. Chỉ ưu tiên CV nếu cùng loại tài liệu, cùng số mục và nhiều trường có giá trị hơn; nếu bằng nhau/khác số mục hoặc CV parse thất bại thì giữ gốc. Điểm cấu trúc KHÔNG phải độ chính xác; khác tên có cảnh báo. Hai bản parsed được giữ để đối chiếu.
- Ảnh tải lên, normalized.png, preprocessed.png, OCR hai bản và preprocessing.json được giữ tại data/local/module1/runs/<run_id>. Thư mục được gitignore; chưa có cơ chế tự xóa, cần quản lý dung lượng/thời hạn lưu khi triển khai. Không ghi tên người bệnh vào log này.
- Metadata có ma trận source_to_output từ ảnh normalized sang CV; mọi retry dùng đúng ảnh được chọn, tọa độ OCR theo selected_variant. Tăng chi phí do hai lượt OCR toàn trang.
- Thử 3 mẫu: JPE giữ 5 mục, điểm trường 25→26, khôi phục hàm lượng nhưng tên Miderix bị thêm ký tự ¡; đơn 175 cũ CV chỉ tách 4/6 nên giữ bản gốc; bảng kê CV không nhận header nên giữ bản gốc 3 mặt hàng. Chưa đạt tiêu chí giảm lỗi cho mọi mẫu; fallback bắt buộc.
- 41 test xử lý đạt; kiểm tra trực tiếp service trên 3 ảnh. Hai ApiTest từng treo chưa xác minh lại. Cần thêm bộ dữ liệu và thước đo từng trường trước khi bật thêm biến đổi hình học.

## OCR-14 — 2026-11-09: đọc lại hàm lượng và chuẩn hóa thời điểm

- Đã tích hợp: khi có strength_structure và vùng sản phẩm, chạy PSM 6 trên ba biến thể: vùng gốc, phóng 2x LANCZOS, phóng 2x + grayscale/autocontrast. Chưa thêm deskew vì chưa có kiểm chứng ước lượng góc; chưa dùng VietOCR.
- Tự lấy vùng từ các dòng sản phẩm đã tách; product_region dùng tọa độ ảnh chuẩn hóa. Bounding box của OCR đọc lại thuộc ảnh crop, có source_region/scale/coordinate_space để truy ngược. Giữ số thứ tự trong raw OCR; bỏ tiền tố trùng số thứ tự hàng chỉ khi parse ứng viên.
- Giữ product_rechecks (OCR, tiền xử lý, candidate_fields, uncertain_fields, differences); không ghi đè name/strength/medication_entries, không tự xác nhận khi các biến thể đồng ý. Tối đa 6 lượt đọc sản phẩm, 20 giây/lượt trong deadline request chung; lỗi riêng được giữ lại.
- Thử thực tế Image.jpe: Neso crop gốc vẫn ar; hai biến thể 2x đọc được 500mg + 20mg. Miderix cả ba biến thể đọc được 300mg + 380mg. Đây là ứng viên từ ảnh, không dùng thay thế ar/ap bằng dấu +. Kết quả chỉ chứng minh trên mẫu này.
- Administration thêm timing_normalized: morning/noon/afternoon/evening từ nhãn sáng/trưa/chiều/tối sau bỏ dấu và đổi hoa thường. Chiêu giữ timing_raw, thêm afternoon. Không suy giờ dùng, liều, hoặc sửa văn bản hướng dẫn tự do.
- 38 test xử lý đạt, gồm bảo toàn dữ liệu gốc, metadata tọa độ, chuẩn hóa nhãn và lỗi timeout. Hai ApiTest từng treo chưa kiểm chứng lại. Không đổi schema database.

## OCR-13 — 2026-11-09: sửa parser theo đối chiếu mẫu JPE (đã tích hợp)

- Giữ tên có ranh giới rõ qua nhãn trong ngoặc vuông khi phần hàm lượng phía sau bị lỗi. Neso/Miderix giữ name_raw và extracted_name; strength_raw null với strength_structure. Nhãn này chỉ giúp tách cấu trúc, không xác minh tên hay hoạt chất. Trường hợp không có ranh giới rõ vẫn giữ product_structure.
- evidence_text dùng cùng tập từ vùng trái/phải đã chọn để không kéo dùng/sau/sau ăn từ mục trước; số thứ tự gốc dính tên được giữ nguyên trong bằng chứng.
- Trích nguyên văn Xịt vào route_raw và “ngày 2 lần” vào frequency_raw. Không tự sinh giờ dùng, liều mỗi lần, hay lịch sáng/tối. Hướng dẫn đầy đủ vẫn nằm trong instructions_raw.
- Không tạo schedule_region cho hướng dẫn Xịt không có nhãn thời điểm, tránh retry vùng trống. Đây là xử lý trường hợp đã có bằng chứng hướng dẫn dạng xịt; cơ chế thử phục hồi lịch mất của đơn uống vẫn giữ.
- Chạy service với Image.jpe: 5 bản nháp, tên hai mục đầu được giữ, Dobutane route Xịt/frequency ngày 2 lần, không có schedule_rechecks nhiễu. Kết quả: data/local/module1/test-output/jpe-parser-fixed.json.
- 35 test ngoài ApiTest đạt, gồm kiểm tra mẫu JPE và hồi quy các mẫu trước. Chưa xác minh lại hai ApiTest bị treo trước đây. Không sửa schema database hoặc tự xác nhận dữ liệu.

## OCR-12 — 2026-11-09: đối chiếu JSON người dùng sau sửa mẫu JPE

- Đối chiếu ảnh và response được gửi, chưa thay đổi thuật toán trong lần đánh giá này. Có 5 mục thuốc trên trang được cung cấp; ảnh ghi Page 1 of 2, chưa có trang 2 để đánh giá toàn đơn.
- Neso/Miderix: tên và hàm lượng trong bản nháp đều null vì cờ product_structure sau khi OCR đọc + thành ar/ap. Đây là giới hạn hiện tại: lỗi hàm lượng đang làm mất cả tên đã đọc được; cần tách độ chắc chắn của tên và hàm lượng.
- Glupain Forte, PM NextG Cal, Dobutane: tách được hàm lượng; Dobutane có quy cách 60ml. Các lượng cấp và thời gian 14 ngày đã tách; lịch sáng/chiều của bốn mục đầu khớp nội dung hiển thị, vẫn thiếu đơn vị ngay cạnh liều.
- Lỗi parser còn lại: Dobutane có chữ Xịt và “ngày 2 lần” trong instructions_raw nhưng route_raw/frequency_raw null. Không được suy thành sáng/tối.
- Retry chưa phù hợp: Dobutane không có lịch sáng/chiều, nhưng bị đọc lại khoảng trống trước Cách dùng, sinh nhiễu confidence 12, không thêm thông tin. Cần phân biệt không có lịch theo buổi với lịch bị OCR mất.
- Bằng chứng từng mục còn lẫn từ của dòng trước (dùng/sau/sau ăn), trong khi instructions_raw đã đúng hơn. Cần dùng cùng vùng trái/phải đã tách cho evidence_text.
- Hướng tiếp theo: sửa bằng chứng theo hàng, bỏ retry vùng không có bằng chứng lịch, tách tên độc lập hàm lượng và hỗ trợ hướng dẫn dùng dạng xịt/tần suất. Đây là đề xuất, chưa tích hợp trong lần ghi log này.

## OCR-11 — 2026-11-09: mẫu JPE có số thứ tự dính tên thuốc

- Đã xác minh định dạng JPE đọc được. Lỗi tiêu đề là lỗi fallback: OCR tạo `2.Miderix`, làm ngắt dãy số; cột số lượng có token `x14ngày=28`.
- Nhận tiền tố số thứ tự dính tên, giữ phần tên; hỗ trợ x dính số. Tách giới hạn trái/phải của hàng để tránh lấy hướng dẫn hàng trước vào tên thuốc mà vẫn giữ cột số lượng lệch cao.
- Giữ dòng hàm lượng tiếp nối khi dòng trước kết thúc bằng dấu +; ngắt nội dung thuốc trước nhãn Page. Bằng chứng trang gốc vẫn còn trong OCR, không tuyên bố đã xử lý trang 2.
- OCR đọc dấu + thành ar/ap ở hai thuốc đầu. Không tự sửa; đánh dấu product_structure/strength_raw và để hàm lượng chưa chắc chắn null, thay vì lấy riêng thành phần cuối.
- Chạy service với ảnh thực: COMPLETED, 5 medication_entries. 35 test ngoài hai ApiTest bị treo ở phiên trước đều đạt; bao gồm hồi quy ảnh cũ và mẫu JPE. Chưa chạy lại kiểm thử HTTP trong lần này. Kết quả cục bộ: data/local/module1/test-output/jpe-result.json.

## OCR-10 — 2026-11-09: mở rộng định dạng đầu vào

- Bổ sung tiếp `.jpe` (kể cả `.JPE`) như đuôi JPEG; MIME `image/jpeg`. Không thêm engine hoặc dependency. Test giải mã ảnh có thêm hai đuôi này.

- Thêm BMP, TIFF/TIF, GIF một khung hình, cùng JPG/JPEG/PNG/WebP hiện có.
- Dùng Pillow để xác minh nội dung, áp dụng hướng EXIF, ghép nền trắng cho alpha và chuyển RGB PNG. OCR toàn trang và đọc lại vùng cùng dùng ảnh chuẩn hóa để nhất quán tọa độ.
- Không đọc âm thầm trang đầu TIFF nhiều trang hoặc khung đầu ảnh động: trả lỗi yêu cầu tách từng trang. HEIC/HEIF, SVG, PDF chưa hỗ trợ.
- Giữ giới hạn 10 MB upload, bổ sung 25 triệu pixel. Metadata source_format/source_size/ocr_size/coordinate_space nằm trong raw_output.ocr.image_input. Không đổi schema database.
- Test bổ sung: giải mã sáu định dạng, từ chối nhiều khung/trang, tệp giả ảnh, nền trong suốt và xoay EXIF. Việc đổi định dạng không khôi phục chi tiết đã mất trong ảnh gốc và có thể làm kết quả OCR thay đổi; cần tiếp tục đối chiếu ảnh thực tế.

Cập nhật: 2026-11-09. Phạm vi: backend OCR, ảnh → JSON; chưa tích hợp database.

Đây là bản tổng hợp từ trao đổi và các lần thử trong phiên làm việc, không phải lịch sử commit. Các mục cũ không có ngày thử riêng được ghi theo thứ tự chủ đề. Không dùng kết quả vài ảnh để khẳng định độ chính xác toàn hệ thống. Không chép thông tin định danh bệnh nhân vào log.

## Mục tiêu và nguyên tắc

- Hỗ trợ đơn thuốc in và bảng kê nhà thuốc; chữ viết tay ngoài phạm vi hiện tại.
- Dùng Tesseract.js với vie+eng tại máy. VietOCR đã được thảo luận, chưa tích hợp trong luồng hiện tại.
- Giữ OCR gốc, tọa độ, bằng chứng, các trường mở rộng trong `raw_output` để có thể parse lại.
- Không đoán tên thuốc, hoạt chất, liều hoặc đơn vị từ ngữ cảnh. Dữ liệu chưa xác nhận là bản nháp.
- Schema API theo ERD 35 bảng; model parser là hợp đồng trích xuất nội bộ, không đồng nghĩa đã tạo bảng database.

## Các vấn đề và giải pháp đã thực hiện/thử nghiệm

| Mã | Vấn đề / mẫu | Giải pháp | Kết quả và giới hạn |
|---|---|---|---|
| OCR-01 | Đơn Tâm Anh dùng số thứ tự trần thay vì `1.`/`1)` | Nhận dãy số liên tiếp, kiểm tra vị trí cột và khoảng cách | Bớt phụ thuộc dấu sau số; không coi mọi số là số thứ tự |
| OCR-02 | Đơn Nhi: `2 /` thành `(27`, `5 /` thành `57` | Nhánh bảng tên/hoạt chất và số lượng, tách hàng theo hình học | Tách được 5 mục; thứ tự trong JSON không chứng minh chữ số gốc được đọc chính xác |
| OCR-03 | Tên, hoạt chất, hàm lượng và quy cách lẫn nhau; mô tả xuống dòng | Tách trường có quy tắc, giữ product/evidence gốc và cảnh báo | Phân biệt nồng độ mg/ml với dung tích chai; chưa xác minh bằng danh mục thuốc |
| OCR-04 | Ảnh Nhi bị mờ, lỗi dấu và liều như `uốngẬml liần` | Đã thử tiền xử lý CV/chuẩn hóa chiếu sáng và đối chiếu OCR | Có dữ liệu thử cục bộ; không có bằng chứng rằng mọi lỗi liều đã được khắc phục |
| OCR-05 | Đơn 175 có tiêu đề `Chỉ định dùng thuốc`, không khớp mẫu bảng cũ | Nhánh numbered_parser dựa vào dãy mục và cột thời gian/số lượng | Tách được 6 thuốc, mô tả nhiều dòng và hàm lượng phối hợp; chưa bao phủ mọi bố cục |
| OCR-06 | `Sáng: ]` bị bỏ khỏi lịch, phép đếm nhãn/liều bỏ lọt lỗi | Nhận từng nhãn trước, giữ liều null, source_text và unreadable_dose | Atilude giữ mục sáng chưa rõ; không yêu cầu đủ sáng/chiều/tối với thuốc chỉ ghi sáng |
| OCR-07 | OCR toàn trang mất dòng sáng/chiều của DexlanzoMR | Thử vùng thủ công PSM 6/7, sau đó tích hợp tự chọn vùng trước `Cách dùng` | Khôi phục ứng viên sáng 1/chiều 1. Atilude vẫn bất ổn, đọc lại có thể tệ hơn |
| OCR-08 | Cần đối chiếu kết quả đọc lại mà không mất bằng chứng | schedule_region, schedule_rechecks, differences; giới hạn lượt/thời gian, lỗi retry không phá kết quả gốc | Kết quả mới là ứng viên; không ghi đè administrations hay medication_entries. Hai PSM không phải hai nguồn độc lập |
| API-01 | Chạy Uvicorn báo không tìm được api do thư mục import | Launcher apps/backend/app.py thêm đường dẫn src | Chạy python app.py từ backend; vẫn dùng Uvicorn bên dưới |
| API-02 | Postman 422 thiếu file | Multipart form-data phải có key file, kiểu File | Đây là lỗi request, không phải lỗi nhận dạng ảnh |

## Mở rộng ngày 2026-11-09: bảng kê nhà thuốc

**Nguồn thử:** ảnh BẢNG KÊ THU do người dùng cung cấp. Dữ liệu kiểm thử và ảnh chứa thông tin riêng tư được giữ cục bộ, không đưa vào log.

**Vấn đề:** parser đơn thuốc báo không tìm thấy dãy số thứ tự liên tiếp. Bảng kê không đánh số từng sản phẩm và không có lịch uống.

**Thực hiện:** thêm receipt_parser trước các nhánh đơn thuốc. Nhận diện tiêu đề, cột tên hàng, đơn vị và nhóm; gom dòng số lô/HSD với sản phẩm. JSON mở rộng có document_type, receipt_items, receipt_total_raw. Chỉ nhóm I. Thuốc tạo medication_entries bản nháp. Không đổi schemas.py/ERD, không kết nối DB.

**Kết quả OCR thực tế:**

| Mặt hàng | Kết quả |
|---|---|
| Saferon | Đọc tên, 30 Viên, đơn giá 4620, thành tiền 138.600 và HSD. Nhãn số lô thành `16`, nên chưa trích số lô |
| Gyfor 100ml | Đọc tên, quy cách 100ml và số lô 010622. OCR bỏ sót đơn vị, số lượng, giá, thành tiền và HSD; giữ null |
| Clogin elle | Giữ nhóm Hàng hóa khác, giá và thành tiền, số lô/HSD. Đơn vị và số lượng bị đọc lỗi; giữ null; không tạo mục thuốc |

Đọc tổng cộng 494.482. Tách 3 mặt hàng, 2 bản nháp thuốc. Liều, đường dùng, thời gian điều trị không có trên phiếu nên để trống; không cảnh báo thiếu lịch uống. Chưa dùng tổng tiền để suy ra ô giá bị mất. Ngày trên phiếu vẫn được giữ trong OCR gốc, chưa tách thành trường riêng.

**Giới hạn:** nhánh đầu tiên dành cho bảng kê dạng này, chưa phải parser hóa đơn tổng quát. Phụ thuộc nhận được tiêu đề/cột đơn vị; chưa hỗ trợ nhiều trang, mặt hàng nhiều dòng phức tạp, giảm giá/thuế, không có phân nhóm hoặc mọi dạng hóa đơn. OCR riêng vùng lịch uống không áp dụng cho bảng kê.

## Kiểm chứng và tái hiện

- Sau mở rộng bảng kê: 28 test đạt, không skip trong môi trường thử này. TestClient gọi endpoint với ảnh thực tế trả HTTP 200, 3 receipt_items và 2 medication_entries; kết quả tại `data/local/module1/test-output/receipt-api-result.json`.

- Test hồi quy trước mở rộng bảng kê: 26 test đạt (lịch nhãn thiếu liều, đơn chỉ ghi sáng, retry thất bại, khác biệt liều và các nhánh cũ).
- Test bảng kê: kiểm tra phân nhóm, giữ null, quy cách không thành hàm lượng, không sinh lịch uống. Test ảnh dùng evidence cục bộ và skip nếu không có.
- Lệnh từ gốc repository: `$env:PYTHONPATH='apps/backend/src'; python -m unittest discover -s apps/backend/tests -q`.
- API: POST `/api/v1/ocr/extractions`, Body form-data, key `file` kiểu File.
- Evidence cục bộ: `data/local/module1/test-output/receipt-evidence.json`; các thử vùng ở `data/local/module1/region-retry/`.

## Việc chưa thực hiện / hướng mở rộng

1. Test nhiều mẫu độc lập, lập dữ liệu đối chiếu thủ công từng trường và đo lỗi OCR/tách trường riêng.
2. Đọc lại vùng ô hóa đơn bị mất; bảo toàn các ứng viên và không tự điền giá/liều từ suy đoán.
3. Giao diện xác nhận và liên kết sản phẩm đã mua với đơn thuốc. Mua hàng không đồng nghĩa đang dùng thuốc.
4. Đánh giá VietOCR hoặc engine khác bằng cùng tập test; chưa có kết luận so sánh định lượng.
5. Khi nối DB, chỉ ánh xạ dữ liệu đã xác nhận; giữ truy xuất nguồn và phiên bản parser.

## Quy ước ghi thêm

Mỗi lần cập nhật ghi: mã vấn đề, ngày, loại mẫu (không có định danh bệnh nhân), hiện tượng, nguyên nhân đã xác minh/giả thuyết, thay đổi, lệnh test, kết quả, giới hạn và hướng tiếp theo. Phân biệt rõ “đã thử”, “đã tích hợp”, “đề xuất”.

## OCR-28 — 2026-11-15: gợi ý chỉnh cách dùng sau OCR

- Đã tích hợp `InstructionReview.tsx` ngay dưới ô “Cách dùng trên toa” cho dòng có nguồn OCR; tái sử dụng giao diện gợi ý hiện có. Không gọi AI hay dịch vụ ngoài.
- Quy tắc `instruction-format-v1` trong `instructionFormatting.ts`: chuẩn hóa Unicode NFC, khoảng trắng, phân cách các nhãn Sáng/Trưa/Chiều/Tối/Cách dùng và cụm “Uống; sau ăn” / “Uống; trước ăn”. Không sửa từ tùy ý, suy diễn chữ thiếu hoặc thêm đơn vị. Dấu hai chấm chỉ chuẩn hóa sau nhãn, giữ cách viết giờ như `08:30`.
- Ví dụ do người dùng cung cấp: `Sáng: 1 Chiều: 1Cách dùng: Uống; sau ăn` → gợi ý `Sáng: 1; Chiều: 1; Cách dùng: Uống sau ăn`. Giữ nguyên toàn bộ chữ/số và thứ tự biểu thức số (kể cả thập phân, phân số) bằng kiểm tra bảo toàn trước khi hiển thị.
- Nhắc riêng khi gặp số liều trần sau nhãn buổi, ví dụ `Sáng: 1`, `Tối: 1/2`; không tự thêm viên/gói/ml. Cảnh báo vẫn hiện sau áp dụng cách trình bày và tự mất khi người dùng bổ sung đơn vị. Đây là nhận diện mẫu giới hạn, không phải bộ xác thực đầy đủ cách dùng hay liều.
- Người dùng chọn “Áp dụng cách trình bày” hoặc “Giữ nguyên cách dùng”; hỗ trợ “Hoàn tác chỉnh cách dùng”. Không ghi đè thao tác gõ tay bằng hoàn tác cũ: nút chỉ hiện khi giá trị hiện tại còn trùng giá trị đã áp dụng. Không tự xác nhận thuốc; không thay tên, hàm lượng, hoạt chất.
- Log thao tác: `ocrOriginalInstruction` giữ nội dung ban đầu; `instructionCorrections` ghi from/to, action apply/undo, thời gian ISO và ruleVersion. Lưu theo bản nháp trong sessionStorage hiện có, tồn tại qua reload cùng phiên; chưa phải audit server bền vững và chưa ghi mỗi lần gõ tay. File này là log phát triển phục vụ báo cáo.
- Kiểm thử: `npm.cmd run build` đạt. `npx.cmd playwright test tests/instruction-review.spec.ts tests/medicine-spelling.spec.ts tests/ocr-review.spec.ts --workers=1`: 4/4 đạt, gồm quy tắc bảo toàn phủ định/đơn vị/giờ/thập phân/phân số, tính ổn định khi áp dụng lại, thiếu đơn vị, giữ nguyên, áp dụng, reload, hoàn tác, lịch sử và hai luồng OCR cũ. Viewport 375px không tràn ngang, ảnh `apps/frontend/test-results/instruction-review-instruc-2af01-o-and-retain-source-history/instruction-review-mobile.png`.
- Vấn đề trong quá trình kiểm tra: đổi tên module quy tắc thành `instructionFormatting.ts` để tránh xung đột hoa/thường với `InstructionReview.tsx` trên Windows. Lượt chạy 3 worker gặp Chromium `ERR_INSUFFICIENT_RESOURCES`; chạy tuần tự 1 worker đạt. Không thay cấu hình kiểm thử chung.
- Giới hạn: chỉ sửa cách trình bày theo quy tắc; chưa sửa chính tả tiếng Việt tự do. Không coi câu đã chỉnh là hướng dẫn dùng thuốc được xác minh; vẫn cần đối chiếu toa gốc.

## OCR-27 — 2026-11-15: gợi ý sửa tên sau OCR và đánh dấu thông tin thiếu

- Trạng thái: đã tích hợp vào form nhập toa. Thay đổi này không thay model OCR; xử lý bản nháp sau trích xuất.
- Yêu cầu: hỗ trợ sửa lỗi tên thuốc có sự lựa chọn của người dùng; làm nổi bật thuốc thiếu thông tin; ghi lại quá trình phục vụ báo cáo.
- Backend: endpoint có xác thực `GET /api/reference/medication-spelling?q=...&strength=...`. Đọc snapshot `data/medications.csv`, chỉ lấy `identity_state=SOURCE_REGISTERED_PRODUCT_ESTABLISHED` và `level2_qualified=true`: 8.741 bản ghi trong snapshot hiện tại. Đây là điều kiện xác minh nguồn của pipeline, không phải phê duyệt lâm sàng/production. Không gửi dữ liệu sang model hoặc dịch vụ bên ngoài.
- Thuật toán: chuẩn hóa NFKC, chữ thường, khoảng trắng; khoảng cách Levenshtein tối đa 1 với tên dài 5–7 ký tự, tối đa 2 từ 8 ký tự; tên ngắn hơn 5 không đoán. Tên đã khớp chính xác không coi là lỗi. Giữ các token số độc lập trong tên; không sửa số hậu tố. Nếu có hàm lượng, yêu cầu khớp sau chuẩn hóa khoảng trắng và dấu phẩy thập phân; không quy đổi đơn vị. Gộp trùng theo tên/hàm lượng/dạng thuốc, tối đa 3 ứng viên. Đây là ngưỡng heuristic, chưa phải điểm xác suất hay kết quả benchmark độ chính xác.
- UI: chỉ bật gợi ý cho dòng có nguồn OCR, đợi 350 ms sau nhập; hủy request cũ và chặn phản hồi lỗi thời. Có “Dùng tên này”, “Giữ nguyên tên”, “Hoàn tác đổi tên”. Hiển thị hàm lượng/dạng thuốc của ứng viên để người dùng đối chiếu. Form hiện chưa có trường dạng thuốc riêng để tự lọc theo dạng.
- Bảo toàn: chỉ đổi tên sau click; không đổi hàm lượng, cách dùng, hoạt chất; `verified=false`. `ocrOriginalName` giữ nguyên tên OCR. `nameCorrections` lưu from/to, thời gian ISO, apply/undo, catalogId và sourceRecordId trong bản nháp/sessionStorage hiện có. Đây là lịch sử thao tác gợi ý trong phiên, không phải audit log server bền vững; chỉnh tay vẫn giữ tên OCR gốc nhưng chưa ghi từng lần gõ.
- Thiếu thông tin: viền đỏ ở dòng thuốc và trường thiếu, icon và câu “Cần bổ sung…” chỉ rõ tên/hàm lượng/cách dùng; `aria-invalid` và `aria-describedby` hỗ trợ trình đọc màn hình. Chuỗi placeholder như “Tên chưa rõ” cũng được xem là thiếu. Tự bỏ đánh dấu khi đủ; hoạt chất là tùy chọn nên không tô đỏ. Bước xác nhận dùng chung quy tắc để không coi placeholder là dữ liệu đầy đủ. Cảnh báo vàng dò lại toa vẫn giữ.
- Kiểm chứng: unit/API test gồm lỗi ký tự, tên đúng/không biết/quá ngắn, khác 5mg–50mg–5mcg, hậu tố số, gộp trùng, giới hạn độ dài, xác thực và đọc danh mục thật. Mẫu tổng hợp `Rechopld 30` + `30mg` tìm được `Rechopid 30` từ snapshot thực. `Desloratad1ne` + `5mg` trả rỗng vì không có ứng viên vượt qua đầy đủ điều kiện; không ép chọn sản phẩm khác. Ví dụ Desloratadine trong E2E dùng fixture giả, không phải kết quả đo trên toa bệnh nhân.
- Lệnh backend: `$env:PYTHONPATH='apps/backend/src'; venv/Scripts/python.exe -m pytest apps/backend/tests/test_medication_spelling.py apps/backend/tests/test_ocr_regions.py -q` — 11 passed, 7 subtests passed.
- Frontend: `npm.cmd run build` đạt; Playwright `tests/medicine-spelling.spec.ts` và `tests/ocr-review.spec.ts` đạt trong lượt kiểm thử chung (2/2). Bao phủ giữ nguyên, áp dụng, hoàn tác, bảo toàn trường, nguồn/lịch sử, highlight thiếu và tự hết khi điền đủ. Kiểm tra viewport 375px không tràn ngang; ảnh tại `apps/frontend/test-results/`.
- Giới hạn: ưu tiên tránh sửa sai nên có thể bỏ lỡ tên thương mại có hậu tố, tên thiếu nhiều ký tự hoặc khác cách biểu diễn hàm lượng. Không khôi phục thuốc OCR bỏ sót, không đoán liều, không coi không tìm thấy là tên sai. Snapshot cache trong tiến trình; thay CSV cần khởi động lại backend. Cần bộ dữ liệu gán nhãn độc lập để đo precision/recall trước khi nới ngưỡng hoặc dùng production.

### Ghi chú UI thay thế phần bằng chứng

Theo yêu cầu người dùng, panel “Đối chiếu với toa gốc” và các accordion bằng chứng kỹ thuật đã được bỏ khỏi màn nhập toa. Các mô tả panel ở mục lịch sử trước đây không còn phản ánh UI hiện tại; dữ liệu OCR gốc vẫn được backend giữ lại.

## OCR-09 — 2026-11-09: đọc lại vùng mặt hàng bảng kê (đã tích hợp)

- Vấn đề xác minh: OCR toàn trang bỏ các ô của Gyfor, đọc đơn vị/số lượng Clogin elle thành nhiễu; HSD Gyfor chưa được liệt kê trong uncertain_fields.
- Thay đổi: tự chọn vùng từ dòng sản phẩm tới dòng số lô/HSD, đọc lại PSM 6/11 khi một trong sáu trường thương mại/số lô/HSD chưa trích xuất. Lưu `item_region`, `item_rechecks`, ứng viên và khác biệt; giữ nguyên OCR và trường gốc. Các trường này nằm trong JSON mở rộng, không đổi ERD.
- Trạng thái: `not_extracted` không đồng nghĩa tài liệu không có trường đó. `extracted_unconfirmed` không khẳng định OCR đúng. Các trường còn null, gồm HSD, được đưa vào uncertain_fields.
- Thử thực tế backend: Gyfor có ứng viên Chai, số lượng 1, HSD 17/06/2025; nhưng giá đọc thành 400232 và 40.2237. Clogin elle có ứng viên vien/10 nhưng giá đọc sai thành 31.563/315.630. Saferon vẫn đọc nhãn số lô thành “Số là”, không tự sửa để lấy số lô.
- Các giá trị ứng viên trên CHƯA được xác nhận. So sánh raw phát hiện khác biệt so với giá gốc; không suy số lượng bằng phép chia tiền, không đưa ứng viên vào medication_entries.
- Giới hạn: PSM 11 có thể làm chất lượng kém hơn; vùng chọn bằng hình học có thể chứa nhiễu hoặc bỏ sót chữ với mẫu khác. So sánh giá chưa chuẩn hóa dấu phân cách nên có thể cảnh báo khác biệt định dạng. Lỗi/timeout retry giữ kết quả gốc; tối đa 8 lượt, 20 giây/lượt, ngân sách thời gian chung.
- Evidence thử thực tế: `data/local/module1/test-output/receipt-retry-result.json`. Test mới kiểm tra trích ô đầy đủ, không suy giá trị thiếu, bảo toàn dữ liệu gốc, cảnh báo xung đột và timeout. Các ghi chú ở phần trước về “chưa đọc lại vùng bảng kê” mô tả trạng thái trước OCR-09.
