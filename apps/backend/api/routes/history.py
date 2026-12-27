from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import StringConstraints

from apps.backend.api.deps import require_permission
from apps.backend.api.routes.domains import domain_repository
from patient_record.history import HistoryService

router = APIRouter(prefix='/api/v1/history', tags=['Medication and safety history'],
                   dependencies=[Depends(require_permission('patient.workspace'))])
Day = Annotated[date | None, Query(ge=date(2000, 1, 1), le=date(2100, 12, 31))]


@router.get('')
def history(kind: Literal['MEDICATION', 'ASSESSMENT', 'REVIEW'] | None = None,
            q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = '',
            start: Day = None, end: Day = None,
            page: Annotated[int, Query(ge=1, le=10000)] = 1, page_size: Annotated[int, Query(ge=1, le=100)] = 20,
            repo=Depends(domain_repository)):
    if start and end and end < start:
        raise HTTPException(422, 'End date is before start date')
    return HistoryService(repo).list(kind, q, start, end, page, page_size)


@router.get('/medications/{entry_id}')
def medication(entry_id: UUID, repo=Depends(domain_repository)):
    return HistoryService(repo).medication(entry_id)


@router.get('/assessments/{assessment_id}')
def assessment(assessment_id: UUID, repo=Depends(domain_repository)):
    return HistoryService(repo).assessment(assessment_id)
