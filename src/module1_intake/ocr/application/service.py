"""Application service for local Tesseract OCR."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import uuid
import time
from datetime import datetime, timezone
from pathlib import Path

from module1_intake.ocr.parsing.dispatcher import extract_printed_prescription
from module1_intake.ocr.models.extraction import Extraction
from module1_intake.ocr.models.api import OcrResponse
from module1_intake.ocr.application.mapping import build_response
from module1_intake.ocr.rechecks.schedules import retry_schedules
from module1_intake.ocr.rechecks.receipts import retry_receipt
from module1_intake.ocr.rechecks.products import retry_products
from module1_intake.ocr.imaging.input import SUFFIXES, DESCRIPTION, prepare_image
from module1_intake.ocr.imaging.preprocessing import preprocess_document
from module1_intake.ocr.imaging.regions import ImageRegion, crop_region
from module1_intake.ocr.application.evidence import attach_field_evidence
import numpy as np

from module1_intake.ocr.application import retention
from module1_intake.ocr.application.selection import choose_variant, extraction_quality, item_count
from module1_intake.ocr.application.tesseract import TesseractSession


class OcrError(RuntimeError):
    """A safe, user-presentable OCR failure."""


class LocalOcrService:
    allowed_suffixes = SUFFIXES

    def __init__(self, timeout_seconds: int = 180) -> None:
        self.timeout_seconds = timeout_seconds
        self.script = Path(__file__).parent.parent / "node" / "local_ocr.cjs"
        self.artifact_root = Path(__file__).resolve().parents[4] / 'data/local/module1/runs'

    def extract(self, image_path: str | Path, *, region: ImageRegion | None = None,
                owner: str | None = None) -> OcrResponse:
        started_at = datetime.now(timezone.utc)
        deadline = time.monotonic() + self.timeout_seconds
        run_id = uuid.uuid4()
        image = Path(image_path)
        if image.suffix.casefold() not in self.allowed_suffixes:
            raise OcrError(f"Chỉ hỗ trợ {DESCRIPTION}")
        if not image.is_file():
            raise OcrError("Không tìm thấy tệp ảnh")
        if shutil.which("node") is None:
            raise OcrError("Backend chưa cài Node.js để chạy Tesseract")
        dependencies = self.script.parent / "ocr" / "node_modules" / "tesseract.js"
        if not dependencies.exists():
            raise OcrError("Chưa cài thư viện OCR; chạy npm install trong thư mục node/ocr")

        # One Node process serves every read of this request (see application/tesseract.py).
        with tempfile.TemporaryDirectory(prefix="msa-ocr-") as temporary_directory, \
                TesseractSession(self.script) as engine:
            normalized = Path(temporary_directory) / 'normalized.png'
            try:
                input_metadata = prepare_image(image, normalized)
                if region is not None:
                    cropped = Path(temporary_directory) / 'region.png'
                    input_metadata.update(crop_region(normalized, cropped, region))
                    normalized = cropped
            except ValueError as error:
                raise OcrError(str(error)) from error
            processed = Path(temporary_directory) / 'preprocessed.png'
            cv_metadata = preprocess_document(normalized, processed)
            artifact_dir = self.artifact_root / str(run_id)
            retention.create_run(artifact_dir, owner=owner)
            shutil.copyfile(image, artifact_dir / ('original' + image.suffix.lower()))
            shutil.copyfile(normalized, artifact_dir / 'normalized.png')
            shutil.copyfile(processed, artifact_dir / 'preprocessed.png')
            image = normalized
            evidence_path = Path(temporary_directory) / "evidence.json"
            cv_path = Path(temporary_directory) / 'cv-evidence.json'
            # Both full-page reads run in parallel when the session is available.
            baseline_error, cv_error = engine.recognize_many(
                [(normalized, evidence_path, None), (processed, cv_path, None)],
                timeout=max(0.01, deadline - time.monotonic()))
            if isinstance(baseline_error, subprocess.TimeoutExpired):
                raise OcrError("OCR quá thời gian xử lý cho phép") from baseline_error
            if baseline_error is not None:
                raise OcrError("Tesseract không xử lý được ảnh. Hãy thử ảnh rõ hơn hoặc nhập thủ công.")
            baseline = json.loads(evidence_path.read_text(encoding='utf-8'))
            results = []
            errors = []
            ocr_variants = []
            for label, candidate_image, candidate_raw in [('normalized', normalized, baseline), ('preprocessed', processed, None)]:
                try:
                    if candidate_raw is None:
                        if cv_error is not None:
                            raise ValueError('CV OCR failed') from cv_error
                        candidate_raw = json.loads(cv_path.read_text(encoding='utf-8'))
                    (artifact_dir / f'{label}-ocr.json').write_text(json.dumps(candidate_raw, ensure_ascii=False), encoding='utf-8')
                    ocr_variants.append({'variant': label, 'text': candidate_raw.get('text', ''),
                                         'confidence': candidate_raw.get('confidence')})
                    parsed = Extraction.model_validate(extract_printed_prescription(candidate_raw))
                    results.append((label, candidate_image, candidate_raw, parsed))
                except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                    errors.append({'variant': label, 'error': str(error)})
            if not results:
                # OCR succeeded, but structure is unsupported or unreadable. Preserve evidence.
                text_detected = any(v['text'].strip() for v in ocr_variants)
                results.append(('normalized', normalized, baseline, Extraction(
                    review_guidance={'action': 'REUPLOAD_OR_MANUAL_REVIEW',
                        'reason': 'STRUCTURE_NOT_RECOGNIZED' if text_detected else 'NO_TEXT_DETECTED',
                        'message': ('Đã đọc được chữ nhưng chưa tách được danh sách thuốc. Nếu ảnh có nhiều toa hoặc nhiều cột, hãy chọn riêng một vùng gồm tên thuốc, số lượng và cách dùng rồi đọc lại.'
                                    if text_detected else
                                    'Chưa đọc được chữ. Hãy chọn ảnh rõ hơn, đủ sáng và chụp gần toa thuốc.')},
                    warnings=list(dict.fromkeys(e['error'] for e in errors)))))
            # More separated items wins; on ties keep baseline unless the CV
            # variant only adds fields. Two non-empty but different counts still
            # require review, because either reading may have missed or split a row.
            chosen = results[0]
            selection_blockers = []
            if len(results) == 2:
                use_candidate, selection_blockers = choose_variant(results[0][3], results[1][3])
                if use_candidate:
                    chosen = results[1]
            label, image, raw, extraction = chosen
            counts = [item_count(result[3]) for result in results]
            if len(results) == 2 and counts[0] != counts[1] and min(counts) > 0:
                warning = (f'Hai phiên bản ảnh tách được số thuốc khác nhau ({counts[0]} và {counts[1]}); '
                           f'đang dùng bản có {item_count(extraction)} thuốc. Bản nháp có thể thiếu hoặc thừa thuốc; '
                           'hãy đối chiếu toàn bộ toa, bổ sung thuốc còn thiếu hoặc tải ảnh rõ hơn.')
                extraction.warnings.append(warning)
                extraction.review_guidance = {
                    'action': 'REUPLOAD_OR_MANUAL_REVIEW', 'reason': 'INCONSISTENT_ITEM_COUNT',
                    'message': warning}
            if len(results) == 2:
                original_parsed, cv_parsed = results[0][3], results[1][3]
                for original_item, cv_item in zip(original_parsed.medications, cv_parsed.medications):
                    if original_item.name_raw != cv_item.name_raw:
                        extraction.warnings.append('Tên thuốc khác giữa ảnh gốc và ảnh CV; cần đối chiếu hai phiên bản trước khi xác nhận.')
                        break
            raw['image_input'] = {**input_metadata, 'selected_variant': label,
                'coordinate_space': 'preprocessed_image' if label == 'preprocessed' else 'normalized_image',
                'ocr_size': cv_metadata['output_size'] if label == 'preprocessed' else input_metadata['ocr_size']}
            # OCR/retry coordinates stay local to the selected variant. Expose an
            # explicit inverse transform for drawing evidence on the full preview.
            crop = input_metadata.get('selected_region', {'left': 0, 'top': 0})
            to_ocr = np.array(cv_metadata['source_to_output'] if label == 'preprocessed' else np.eye(3), dtype=float)
            to_full = np.array([[1, 0, crop['left']], [0, 1, crop['top']], [0, 0, 1]], dtype=float) @ np.linalg.inv(to_ocr)
            raw['image_input']['ocr_to_full_normalized'] = [[round(float(v), 6) for v in row] for row in to_full]
            raw['image_input'].setdefault('full_normalized_size', input_metadata['ocr_size'])
            raw['preprocessing'] = {**cv_metadata, 'selected_variant': label,
                'selection_policy': 'more_items_then_preserve_existing_fields_and_schedules',
                'selection_blockers': selection_blockers,
                'ocr_variants': ocr_variants,
                'artifacts': f'data/local/module1/runs/{run_id}', 'errors': errors,
                'comparisons': [{'variant': r[0], 'quality': extraction_quality(r[3]),
                                 'parsed': r[3].model_dump()} for r in results]}
            (artifact_dir / 'preprocessing.json').write_text(json.dumps(raw['preprocessing'], ensure_ascii=False, indent=2), encoding='utf-8')
            if extraction.medications or extraction.receipt_items:
                selected_description = 'ảnh xử lý CV' if label == 'preprocessed' else 'ảnh chuẩn hóa'
                extraction.warnings.append(
                    f'Đang dùng kết quả từ {selected_description}; các trường trích xuất vẫn cần đối chiếu và xác nhận.')
            retry_schedules(image, engine, Path(temporary_directory), extraction, deadline)
            retry_products(image, engine, Path(temporary_directory), extraction, deadline)
            if extraction.medications and not extraction.review_guidance:
                unresolved = [i+1 for i, m in enumerate(extraction.medications)
                              if 'product_structure' in m.uncertain_fields or not m.name_raw]
                extraction.review_guidance = {
                    'action': 'REUPLOAD_OR_MANUAL_REVIEW' if len(unresolved) > len(extraction.medications)/2 else 'CONFIRM_FIELDS',
                    'unresolved_ordinals': unresolved,
                    'message': 'Đối chiếu tên, hàm lượng và liều với ảnh. Nếu chữ không rõ, tải ảnh rõ hơn; không tự chọn ứng viên OCR.'}
            if extraction.document_type == 'PHARMACY_RECEIPT':
                retry_receipt(image, engine, Path(temporary_directory), extraction, deadline)
            attach_field_evidence(extraction, raw.get('words'), to_full)
            if region is not None:
                extraction.warnings.append('Chỉ đọc vùng đã chọn; phần còn lại của ảnh chưa được xử lý. Kiểm tra đủ thuốc trước khi xác nhận.')
            raw['diagnostics'] = {'text_detected': any(v['text'].strip() for v in ocr_variants),
                                  'structure_recognized': bool(extraction.medications or extraction.receipt_items),
                                  'region_selected': region is not None}

        response = build_response(raw, extraction, run_id, started_at, datetime.now(timezone.utc))
        (artifact_dir / 'result.json').write_text(response.model_dump_json(indent=2), encoding='utf-8')
        return response
