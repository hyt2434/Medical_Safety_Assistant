from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from apps.backend.api.deps import require_permission
from apps.backend.api.routes.domains import domain_repository
from patient_record.cabinet import CabinetService

router = APIRouter(prefix='/api/v1/cabinet', tags=['Medicine cabinet'],
                   dependencies=[Depends(require_permission('patient.workspace'))])


class CabinetItem(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    product_id: UUID | None = None
    expires_on: date | None = Field(default=None, ge=date(2000, 1, 1), le=date(2100, 12, 31))
    use_status: Literal['CURRENT', 'DISCONTINUED', 'UNKNOWN'] = 'UNKNOWN'


@router.get('')
def items(repo=Depends(domain_repository)):
    return CabinetService(repo).list()


@router.post('', status_code=201)
def add(body: CabinetItem, repo=Depends(domain_repository)):
    return CabinetService(repo).add(**body.model_dump())


@router.put('/{item_id}')
def update(item_id: UUID, body: CabinetItem, repo=Depends(domain_repository)):
    return CabinetService(repo).update(item_id, **body.model_dump())


@router.delete('/{item_id}', status_code=204)
def remove(item_id: UUID, repo=Depends(domain_repository)):
    CabinetService(repo).remove(item_id)
