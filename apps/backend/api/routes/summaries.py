from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from apps.backend.api.deps import require_permission
from apps.backend.api.routes.domains import domain_repository
from patient_record.summary import NoSummaryData, SummaryService

router = APIRouter(prefix='/api/v1/summaries', tags=['Patient health summary'],
                   dependencies=[Depends(require_permission('patient.workspace'))])


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    workflow_id: UUID
    draft_revision: int = Field(ge=1)
    digest: str = Field(pattern='^[0-9a-f]{64}$')
    request_key: UUID
    confirm: Literal[True]


@router.get('')
def overview(repo=Depends(domain_repository)):
    return SummaryService(repo).overview()


@router.post('/draft')
def draft(repo=Depends(domain_repository)):
    try:
        return SummaryService(repo).draft()
    except NoSummaryData as error:
        raise HTTPException(409, {'code': 'NO_SUMMARY_DATA', 'message': str(error)}) from None


@router.post('/confirm', status_code=201)
def confirm(body: ConfirmRequest, repo=Depends(domain_repository)):
    return SummaryService(repo).confirm(**body.model_dump())


@router.get('/{summary_id}')
def summary(summary_id: UUID, repo=Depends(domain_repository)):
    return SummaryService(repo).get(summary_id)
