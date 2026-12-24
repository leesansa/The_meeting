from datetime import date
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from meeting.auth import log_access
from meeting.db.tables import channels, people
from meeting.messages import search_messages
from meeting.webapp import deps
from meeting.webapp.csv_export import rows_to_csv
from meeting.webapp.digest_list import list_digests

router = APIRouter()
Viewer = Annotated[deps.User, Depends(deps.require_viewer)]
LIMIT = 500


class SearchRequest(BaseModel):
    person_id: int | None
    start: date = Field(gt=date.min)
    end: date = Field(lt=date.max)
    platforms: list[Literal["slack", "discord", "notion"]]
    channel_ids: list[int]
    keyword: str = Field(max_length=200)

    @model_validator(mode="after")
    def check_period(self) -> Self:
        if self.start > self.end:
            raise ValueError("시작일이 종료일보다 늦습니다.")
        return self


@router.get("/search-options")
def search_options(session: deps.DbSession, viewer: Viewer):
    person_rows = session.execute(
        select(people.c.id, people.c.name, people.c.email).order_by(people.c.name))
    channel_rows = session.execute(
        select(channels.c.id, channels.c.platform, channels.c.name).order_by(channels.c.name))
    return {"people": person_rows.mappings().all(), "channels": channel_rows.mappings().all()}


@router.post("/messages/search")
def search(body: SearchRequest, session: deps.DbSession, viewer: Viewer):
    rows = search_messages(session, **body.model_dump(), limit=LIMIT)
    log_access(session, viewer.person_id, "search", body.model_dump(mode="json"))
    return {"rows": [
        {"id": r.id, "created_at": r.created_at_kst, "platform": r.platform,
         "channel_name": r.channel_name, "author_name": r.author_name,
         "body": r.body, "permalink": r.permalink}
        for r in rows
    ], "limit": LIMIT}


@router.post("/messages/export")
def export(body: SearchRequest, session: deps.DbSession, viewer: Viewer):
    rows = search_messages(session, **body.model_dump(), limit=LIMIT)
    log_access(session, viewer.person_id, "export_csv", body.model_dump(mode="json"))
    return Response(rows_to_csv(rows), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="messages.csv"'})


@router.get("/digests")
def digests(session: deps.DbSession, viewer: Viewer):
    rows = list_digests(session)
    log_access(session, viewer.person_id, "view_digests", {})
    return [
        {"id": r.id, "week_start": r.week_start, "period_end": r.period_end_kst,
         "model": r.model, "notion_url": r.notion_url, "content_md": r.content_md}
        for r in rows
    ]
