from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from apps.backend.api.deps import require_permission
from apps.backend.api.routes.domains import domain_repository
from patient_record.profile import ProfileService

router = APIRouter(prefix='/api/v1/profile', tags=['Patient health profile'],
                   dependencies=[Depends(require_permission('patient.workspace'))])
Category = Literal['conditions', 'allergies', 'medication_use', 'adverse_reactions', 'lifestyle', 'measurements']


class Item(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=300)
    source: Literal['SELF', 'CLINICIAN', 'DOCUMENT'] = 'SELF'
    uncertain: StrictBool = False


class MedicationUse(Item):
    use_status: Literal['CURRENT', 'DISCONTINUED', 'UNKNOWN']
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode='after')
    def period(self):
        if self.use_status == 'CURRENT' and self.end_date:
            raise ValueError('A medicine in use has no end date')
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError('End date is before start date')
        return self


class CategoryRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    state: Literal['KNOWN', 'NONE_REPORTED', 'UNKNOWN']
    items: list[Item] = Field(default=[], max_length=50)
    version: UUID | None = None
    confirm: Literal[True]

    @model_validator(mode='after')
    def content(self):
        if (self.state == 'KNOWN') != bool(self.items):
            raise ValueError('Items are required exactly when the state is KNOWN')
        return self


class MedicationUseRequest(CategoryRequest):
    items: list[MedicationUse] = Field(default=[], max_length=50)


@router.get('')
def profile(repo=Depends(domain_repository)):
    return ProfileService(repo).get()


@router.put('/medication_use')
def save_medication_use(body: MedicationUseRequest, repo=Depends(domain_repository)):
    return save('medication_use', body, repo)


@router.put('/{category}')
def save_category(category: Category, body: CategoryRequest, repo=Depends(domain_repository)):
    return save(category, body, repo)


def save(category, body, repo):
    items = [item.model_dump(mode='json') for item in body.items]
    return ProfileService(repo).save(category, body.state, items, body.version, body.confirm)
