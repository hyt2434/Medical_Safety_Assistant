# PA5 V&V — 02. Công cụ đo coverage và số liệu ban đầu (#96)

- Ngày đo: 2026-12-17, nhánh `96-coverage-tooling` tách từ `dev` @ `32b9b5d6`.
- Máy đo: Windows 11, Python 3.14, Node 24, Chrome. Không có PostgreSQL, không có `data/DDInter` và `data/reference` (dữ liệu nghiên cứu không nằm trong git).
- Đây là số **trước khi viết test mới** cho PA5. Các issue #114–#121 so sánh với số này.

## 1. Số liệu ban đầu

| Báo cáo | Statement | Function (method) | Branch |
|---|---|---|---|
| Backend, unit + backend test (pytest) | 69,0% (6767/9802) | 68,3% (441/646) | 56,4% (2160/3832) |
| Backend khi chạy system test | chưa đo (#97) | chưa đo (#97) | chưa đo (#97) |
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

Cài đặt (một lần): `pip install -r requirements.txt` trong `venv`, `npm install` trong `apps/frontend`.

```powershell
# Backend: unit + backend test có coverage
venv\Scripts\python.exe -m pytest tests/unit tests/backend --cov --cov-report=html --cov-report=json

# Frontend: unit test có coverage
cd apps/frontend; npm run test:unit

# Frontend: system test có coverage
cd apps/frontend; Remove-Item -Recurse -Force .nyc_output -ErrorAction SilentlyContinue
$env:VITE_COVERAGE='true'; npx playwright test; Remove-Item Env:VITE_COVERAGE
npm run coverage:system:report

# Bảng tổng hợp ba loại coverage (artifacts/coverage/summary.md)
cd ../..; python scripts/coverage_summary.py
```

Báo cáo:

| Báo cáo | HTML | JSON |
|---|---|---|
| Backend | `artifacts/coverage/backend/html/index.html` | `artifacts/coverage/backend/coverage.json` |
| Frontend unit | `artifacts/coverage/frontend-unit/index.html` | `artifacts/coverage/frontend-unit/coverage-final.json`, `coverage-summary.json` |
| Frontend system | `artifacts/coverage/frontend-system/index.html` | `artifacts/coverage/frontend-system/coverage-final.json`, `coverage-summary.json` |

#97 gói các lệnh trên thành `scripts/test-unit.ps1` và `scripts/test-system.ps1`, và đo thêm backend trong lúc chạy system test.

## 4. Ghi chú về công cụ

- Khi bật `VITE_COVERAGE`, Playwright cho mỗi test tối đa 60 giây thay vì 30, vì code đã gắn istanbul chạy chậm hơn, nhất là lần tải trang đầu tiên (đã gặp một test vượt 30 giây ở lần chạy đầu).
- Không dùng `nyc`: các gói phụ thuộc cũ của nó có cảnh báo bảo mật (`uuid`, `glob`) không có bản sửa tương thích. Báo cáo được tạo trực tiếp bằng `istanbul-lib-coverage`/`istanbul-lib-report`/`istanbul-reports`, cùng định dạng với nyc.
- vitest dùng bản 4.1.12: các bản 3.x có cảnh báo bảo mật (`tinypool`, `@vitest/mocker`) chỉ được sửa từ 4.1.12. vitest 4 vẫn hỗ trợ vite 6 của dự án.
- `vite-plugin-istanbul` giữ bản 7.2.1 vì bản 9 cần vite 7. Hai cảnh báo mức moderate của `glob`/`minimatch` nằm trong thư viện lọc file của plugin, chỉ dùng khi chạy test trên máy.
- Cảnh báo có từ trước (không do #96 thêm vào): `vite` 6.4.4 (critical, dev server), `react-router` (high), `semver` (moderate); `npm audit fix` sửa được mà không đổi phiên bản chính. Nên xử lý trong một issue riêng.
- Đã sửa `tests/unit/module3/test_official.py`: khi thiếu dữ liệu DDInter, `setUpClass` lỗi sau khi đã chặn mạng và unittest không gọi `tearDownClass`, nên mọi test chạy sau (kể cả `tests/backend`) bị lỗi "Offline tests forbid network". Nay bỏ chặn bằng `addClassCleanup`, giống các test khác cùng thư mục.
