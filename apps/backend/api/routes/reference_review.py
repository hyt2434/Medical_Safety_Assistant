import os
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, StringConstraints

from apps.backend.api.deps import require_permission
from apps.backend.api.routes.domains import account_repository
from reference_review.service import ReferenceReviewService

router = APIRouter(prefix='/api/v1/reference-review', tags=['Reference data review'],
                   dependencies=[Depends(require_permission('catalog.review'))])
Decision = Literal['ACCEPT', 'REJECT', 'PROPOSE_CORRECTION']
Page = Annotated[int, Query(ge=1, le=10000)]


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    subject_type: Literal['MEDICATION', 'COMPONENT', 'DDINTER_MAPPING']
    subject_id: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    decision: Decision
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    dataset_build: Annotated[str, StringConstraints(pattern='^[0-9a-f]{64}$')]
    seen_decision_id: UUID | None = None


def review_service(repo=Depends(account_repository)):
    build = os.environ.get('CORE_REFERENCE_BUILD')
    if not build:
        raise HTTPException(503, 'Reference data is not configured')
    return ReferenceReviewService(repo, build)


def found(record):
    if record is None:
        raise HTTPException(404, 'Reference record not found')
    return record


@router.get('/summary')
def summary(service=Depends(review_service)):
    return service.summary()


@router.get('/records')
def records(q: Annotated[str, Query(max_length=120)] = '', status: Decision | Literal['UNREVIEWED'] | None = None,
            unmapped: bool = False, page: Page = 1, service=Depends(review_service)):
    return service.records(q.strip(), status, unmapped, page)


@router.get('/records/{medication_id}')
def record(medication_id: str, service=Depends(review_service)):
    return found(service.record(medication_id))


@router.post('/records/{medication_id}/decisions', status_code=201, dependencies=[Depends(require_permission('catalog.edit'))])
def decide(medication_id: str, body: DecisionRequest, service=Depends(review_service)):
    return found(service.decide(medication_id, **body.model_dump()))


@router.get('/history')
def history(page: Page = 1, service=Depends(review_service)):
    return service.history(page)
