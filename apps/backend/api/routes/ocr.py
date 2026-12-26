"""Module 1 OCR endpoints."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import ValidationError

from apps.backend.api.deps import require_permission
from module1_intake.ocr.models.api import OcrResponse
from module1_intake.ocr.application import retention
from module1_intake.ocr.application.service import LocalOcrService, OcrError
from module1_intake.ocr.imaging.input import CONTENT_TYPES, DESCRIPTION
from module1_intake.ocr.imaging.regions import ImageRegion

router = APIRouter(prefix="/api/v1/ocr", tags=["Module 1 - OCR"])
service = LocalOcrService()
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_CONTENT_TYPES = CONTENT_TYPES


@router.post("/extractions", response_model=OcrResponse)
def create_extraction(
    file: UploadFile = File(...),
    region: str | None = Form(default=None, max_length=512),
    session: dict = Depends(require_permission("intake.ocr")),
) -> OcrResponse:
    try:
        selected_region = ImageRegion.model_validate_json(region) if region is not None else None
    except ValidationError:
        raise HTTPException(422, 'Vùng ảnh không hợp lệ. Hãy chọn lại vùng cần đọc.') from None
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"Chỉ hỗ trợ {DESCRIPTION}")

    suffix = Path(file.filename or "upload.jpg").suffix.casefold() or ".jpg"
    with tempfile.TemporaryDirectory(prefix="msa-upload-") as temporary_directory:
        image_path = Path(temporary_directory) / f"prescription{suffix}"
        with image_path.open("wb") as destination:
            shutil.copyfileobj(file.file, destination)
        if image_path.stat().st_size > MAX_UPLOAD_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Ảnh vượt quá giới hạn 10 MB")
        try:
            options = {"region": selected_region} if selected_region else {}
            return service.extract(image_path, owner=str(session["account"]["id"]), **options)
        except OcrError as error:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
        finally:
            file.file.close()


@router.delete("/extractions/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_extraction(run_id: UUID, session: dict = Depends(require_permission("intake.ocr"))) -> None:
    """Delete the retained images of the caller's own run. Saved medication records are kept."""
    if not retention.delete_run(service.artifact_root, run_id, owner=str(session["account"]["id"])):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy ảnh của tài khoản")
