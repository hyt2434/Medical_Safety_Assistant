from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints

from apps.backend.api.deps import require_permission
from apps.backend.api.routes.domains import account_repository
from support.service import SupportService

# Reporting is open to every signed-in role; account_repository requires the session.
router = APIRouter(prefix='/api/v1/support', tags=['Technical support'])
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    description: Message


class ReplyRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: Message
    status: Literal['IN_PROGRESS', 'AWAITING_USER', 'RESOLVED'] | None = None


class AssignRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    staff_id: UUID


@router.get('/tickets')
def mine(repo=Depends(account_repository)):
    return SupportService(repo).mine()


@router.post('/tickets', status_code=201)
def report(body: ReportRequest, repo=Depends(account_repository)):
    return SupportService(repo).report(**body.model_dump())


@router.get('/tickets/{ticket_id}')
def detail(ticket_id: UUID, repo=Depends(account_repository)):
    return SupportService(repo).detail(ticket_id)


@router.post('/tickets/{ticket_id}/messages', status_code=201)
def reply(ticket_id: UUID, body: ReplyRequest, repo=Depends(account_repository)):
    return SupportService(repo).reply(ticket_id, **body.model_dump())


@router.post('/tickets/{ticket_id}/close')
def close(ticket_id: UUID, repo=Depends(account_repository)):
    return SupportService(repo).close(ticket_id)


@router.get('/queue', dependencies=[Depends(require_permission('operations.queue'))])
def queue(repo=Depends(account_repository)):
    return SupportService(repo).queue()


@router.get('/assignments', dependencies=[Depends(require_permission('operations.assign'))])
def assignments(repo=Depends(account_repository)):
    return SupportService(repo).all()


@router.put('/tickets/{ticket_id}/assignee', dependencies=[Depends(require_permission('operations.assign'))])
def assign(ticket_id: UUID, body: AssignRequest, repo=Depends(account_repository)):
    return SupportService(repo).assign(ticket_id, body.staff_id)
