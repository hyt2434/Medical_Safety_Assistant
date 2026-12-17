# PA5 V&V — 02. Công cụ đo coverage và số liệu ban đầu (#96)

- Ngày đo: 2026-12-17, nhánh `96-coverage-tooling` tách từ `dev` @ `32b9b5d6`.
- Máy đo: Windows 11, Python 3.14, Node 24, Chrome. Không có PostgreSQL, không có `data/DDInter` và `data/reference` (dữ liệu nghiên cứu không nằm trong git).
- Đây là số **trước khi viết test mới** cho PA5. Các issue #114–#121 so sánh với số này.

## 1. Số liệu ban đầu

| Báo cáo | Statement | Function (method) | Branch |
|---|---|---|---|
| Backend, unit + backend test (pytest) | 69,0% (6767/9802) | 68,3% (441/646) | 56,4% (2160/3832) |
| Backend khi chạy system test (bổ sung #97) | 19,8% (1943/9802) | 12,7% (82/646) | 3,9% (151/3832) |
| Frontend, unit test (vitest) | 0,0% (0/2214) | 0,0% (0/825) | 0,0% (0/2327) |
| Frontend, system test (Playwright) | 78,9% (2596/3289) | 73,3% (686/936) | 68,9% (1982/2877) |

Kết quả chạy test:

- Pytest `tests/unit` + `tests/backend` (774 test): 668 passed, 9 failed, 85 errors, 12 skipped.
  - 92 failed/errors là test cần bộ dữ liệu nghiên cứu không có trên máy: `data/DDInter/official.manifest.json` (55) và `data/reference/provenance/...` của module 2 (37). Code của Module 3 (đánh giá tương tác) vì vậy gần như không được chạy, nên số backend thấp hơn khi có dữ liệu.
  - `tests/unit/test_nlp_interactive.py::test_cli_extraction_path_needs_no_postgres_import_owner_or_dsn`: tiến trình con không có `PYTHONPATH=src` khi chạy `pytest` trực tiếp; pass khi môi trường đặt `PYTHONPATH` (scripts/local-env.ps1). Có từ trước.
  - `tests/unit/module1_intake/test_performance.py::test_latency_and_hit_rate`: ngưỡng thời gian p95 20 ms, dao động theo tải máy. Có từ trước.
- Frontend: chưa có unit test nào (`src/**/*.test.ts(x)`), nên 0%.
- Playwright (47 test): 46 passed, 1 skipped (`intake-real.spec.ts`, cần API/PostgreSQL/AI thật).

Log và báo cáo của lần đo nằm trong `artifacts/coverage/` (gitignored); chạy lại theo mục 3 sẽ tạo lại.

### Bổ sung khi hoàn thiện #97 (2026-12-17)

- Log full unit suite bàn giao: **669 passed, 104 skipped, 1 failed**, 20 subtests passed. Lỗi còn lại là performance p95 nhóm A **20,2 ms**, vượt ngưỡng 20 ms; không thay đổi ngưỡng. Backend unit: statement **69,0% (6764/9802)**, function **68,1% (440/646)**, branch **56,4% (2161/3832)**. Không chạy lại full suite trong lượt này vì một số test OCR đọc fixture riêng tư trong `data/local/`.
- Kiểm tra riêng nhóm research-data: **22 passed, 92 skipped**; bật yêu cầu dữ liệu thì test thiếu dữ liệu trả lỗi đúng. Frontend-only runner trả exit 0 nhưng vẫn chưa có unit test, coverage 0%.
- Full system suite: **46 passed, 1 skipped**; frontend statement **79,1% (2601/3289)**, function **73,6% (689/936)**, branch **69,0% (1986/2877)**. Backend system như dòng bổ sung trong bảng trên. Có 282 coverage snapshots.
- API dừng bình thường và ghi `stop.saved`. Lượt full suite trong môi trường hạn chế quyền cần dừng cây tiến trình Vite của chính lượt test để Playwright hoàn tất teardown; không coi đây là lần kiểm chứng tự kết thúc hoàn toàn.
- Kiểm tra lại script cuối cùng ngoài sandbox bằng `-Grep 'server context persists'`: **1 passed**, tự dọn server, tạo đủ báo cáo và trả **exit 0**, không cần can thiệp. Log: `artifacts/test-system-smoke-97.log`. Các báo cáo coverage của lượt full được khôi phục sau smoke để bảng tổng hợp tiếp tục phản ánh lượt full.
- Báo cáo đầy đủ được giữ tại `artifacts/issue-97-full/`; log `artifacts/test-system-97.log` và `artifacts/test-unit-run.log`. System suite mặc định dùng Auth SQLite và nhiều HTTP fixture, không thay thế kiểm thử Core PostgreSQL/AI thật.

## 2. Cách tính

- **Statement, branch (backend):** coverage.py với `branch = True` (`.coveragerc`).
- **Function (backend):** coverage.py không có tỷ lệ hàm. Báo cáo JSON của nó (7.18) liệt kê từng hàm và câu lệnh của hàm. `scripts/coverage_summary.py` tính một hàm là đã chạy khi ít nhất một câu lệnh của nó chạy, giống cách istanbul tính hàm ở frontend. Code cấp module không tính là hàm; 18 hàm không có câu lệnh (chỉ khai báo) không được tính. Tổng số hàm trong báo cáo khớp với số lệnh `def` đếm bằng AST (664).
- **Frontend unit:** vitest 4 + V8, liệt kê mọi file `src/**/*.ts(x)` kể cả file chưa có test nào import.
- **Frontend system:** dev server phục vụ code đã gắn istanbul khi `VITE_COVERAGE=true` (`vite.config.ts`). `tests/coverage.ts` lấy bộ đếm `window.__coverage__` trước mỗi lần `goto`/`reload`/`goBack`/`goForward`/`close` và khi test kết thúc, vì mỗi lần tải trang bộ đếm bắt đầu lại từ 0. Ứng dụng không tự tải lại trang, chỉ test làm việc này. `scripts/system-coverage-report.mjs` gộp các lần lấy (282 lần ở lần đo này) thành báo cáo.
- Hai công cụ frontend đếm câu lệnh khác nhau (V8 so với istanbul), nên tổng câu lệnh của hai dòng frontend không bằng nhau.

### Phạm vi và loại trừ

- Backend đo `apps/backend/api` và `src`. Loại trừ (`.coveragerc`), vì là công cụ chạy tay trong terminal, API và web app không bao giờ gọi tới:
  - `*/__main__.py`: điểm vào `python -m ...`, chỉ đọc tham số rồi gọi code đã được đo;
  - `src/try_manual_realtime.py`, `src/module1_intake/voice/try_voice.py`, `src/module1_intake/nlp/interfaces/cli.py`: demo dòng lệnh để thử tay;
  - `src/shared/cli.py`: CLI chuẩn bị dữ liệu cho developer;
  - `src/module2_medications/evaluate.py`, `src/module3_interactions/official_ddinter/evaluate.py`: script đánh giá offline cần bộ dữ liệu nghiên cứu.
- Frontend đo `apps/frontend/src`. `src/StrengthReview.tsx` không được file nào import nên trình duyệt không tải và không có trong báo cáo system test (vẫn có trong báo cáo unit với 0%). Đây là code không dùng tới.

## 3. Cách chạy

Cài đặt (một lần): làm bước 3 và 4 trong README; cần môi trường Python `.venv` hoặc `venv`, các gói trong `requirements.txt`, các gói frontend và Chrome hoặc Edge. Chạy từ thư mục gốc repo; không cần PostgreSQL hay mô hình AI cho hai lệnh dưới.

```powershell
# Backend + frontend unit test và coverage
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test-unit.ps1

# System test và coverage của cả API lẫn trình duyệt
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test-system.ps1
```

Báo cáo:

| Báo cáo | HTML | JSON |
|---|---|---|
| Backend | `artifacts/coverage/backend/html/index.html` | `artifacts/coverage/backend/coverage.json` |
| Backend system | `artifacts/coverage/backend-system/html/index.html` | `artifacts/coverage/backend-system/coverage.json` |
| Frontend unit | `artifacts/coverage/frontend-unit/index.html` | `artifacts/coverage/frontend-unit/coverage-final.json`, `coverage-summary.json` |
| Frontend system | `artifacts/coverage/frontend-system/index.html` | `artifacts/coverage/frontend-system/coverage-final.json`, `coverage-summary.json` |

#97 gói các lệnh trên thành hai script. Mỗi script tạo bảng tổng hợp `artifacts/coverage/summary.md` từ những báo cáo hiện có (có thể thuộc các lần chạy khác nhau). Kết quả test HTML/JUnit nằm trong `artifacts/test-results/`. Test hoặc bước tạo báo cáo thất bại đều trả exit code khác 0.

Test thiếu dữ liệu nghiên cứu được skip kèm lý do; dùng `test-unit.ps1 -ResearchData` để yêu cầu dữ liệu phải có. Không coi các test bị skip là đã kiểm chứng. Các tùy chọn chạy riêng và giới hạn fixture cục bộ được ghi trong mục **Run the tests** của README.

## 4. Ghi chú về công cụ

- Khi bật `VITE_COVERAGE`, Playwright cho mỗi test tối đa 60 giây thay vì 30, vì code đã gắn istanbul chạy chậm hơn, nhất là lần tải trang đầu tiên (đã gặp một test vượt 30 giây ở lần chạy đầu).
- Không dùng `nyc`: các gói phụ thuộc cũ của nó có cảnh báo bảo mật (`uuid`, `glob`) không có bản sửa tương thích. Báo cáo được tạo trực tiếp bằng `istanbul-lib-coverage`/`istanbul-lib-report`/`istanbul-reports`, cùng định dạng với nyc.
- vitest dùng bản 4.1.12: các bản 3.x có cảnh báo bảo mật (`tinypool`, `@vitest/mocker`) chỉ được sửa từ 4.1.12. vitest 4 vẫn hỗ trợ vite 6 của dự án.
- `vite-plugin-istanbul` giữ bản 7.2.1 vì bản 9 cần vite 7. Hai cảnh báo mức moderate của `glob`/`minimatch` nằm trong thư viện lọc file của plugin, chỉ dùng khi chạy test trên máy.
- Cảnh báo có từ trước (không do #96 thêm vào): `vite` 6.4.4 (critical, dev server), `react-router` (high), `semver` (moderate); `npm audit fix` sửa được mà không đổi phiên bản chính. Nên xử lý trong một issue riêng.
- Đã sửa `tests/unit/module3/test_official.py`: khi thiếu dữ liệu DDInter, `setUpClass` lỗi sau khi đã chặn mạng và unittest không gọi `tearDownClass`, nên mọi test chạy sau (kể cả `tests/backend`) bị lỗi "Offline tests forbid network". Nay bỏ chặn bằng `addClassCleanup`, giống các test khác cùng thư mục.
