from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from apps.backend.api.deps import require_permission
from apps.backend.api.routes.domains import domain_repository
from patient_record.sharing import SharingService

router = APIRouter(prefix='/api/v1', tags=['Summary sharing'])
patient = Depends(require_permission('patient.workspace'))
clinician = Depends(require_permission('clinical.case_review'))


class ShareRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary_id: UUID
    hcp_id: UUID
    sections: list[Annotated[str, Field(min_length=1, max_length=60)]] = Field(min_length=1, max_length=20)
    expires_in_days: int | None = Field(ge=1, le=365)
    consent: Literal[True]


@router.get('/summary-shares', dependencies=[patient])
def shares(repo=Depends(domain_repository)):
    return SharingService(repo).list()


@router.post('/summary-shares', dependencies=[patient], status_code=201)
def share(body: ShareRequest, repo=Depends(domain_repository)):
    return SharingService(repo).share(**body.model_dump())


@router.post('/summary-shares/{share_id}/revoke', dependencies=[patient])
def revoke(share_id: UUID, repo=Depends(domain_repository)):
    return SharingService(repo).revoke(share_id)


@router.get('/hcp/patients', dependencies=[clinician])
def patients(repo=Depends(domain_repository)):
    return SharingService(repo).patients()


@router.get('/hcp/patients/{patient_id}/summary', dependencies=[clinician])
def patient_summary(patient_id: UUID, repo=Depends(domain_repository)):
    return SharingService(repo).patient_summary(patient_id)
