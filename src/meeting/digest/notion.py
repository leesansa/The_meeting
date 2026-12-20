"""주간 회의 자료를 Notion 데이터베이스에 게시한다. 같은 주는 같은 페이지를 갱신한다."""
import time
from datetime import date

from notion_client import APIResponseError

from meeting.notion_api import NotionCaller

TITLE_PROPERTY = "이름"
WEEK_PROPERTY = "주 시작"
BATCH = 100

class NotionPublisher:
    def __init__(self, client, database_id: str, sleep=time.sleep, min_interval_s: float = 0.35):
        self._client = client
        self._db = database_id
        self._caller = NotionCaller(sleep=sleep, min_interval_s=min_interval_s)

    @classmethod
    def from_settings(cls, s) -> "NotionPublisher":
        from meeting.notion_api import make_client
        return cls(make_client(s.notion_token), s.notion_digest_database_id)

    def _call(self, fn, *, idempotent: bool = True, **kwargs):
        return self._caller.call(fn, idempotent=idempotent, **kwargs)

    @staticmethod
    def _properties(title: str, week_start: date) -> dict:
        return {
            TITLE_PROPERTY: {"title": [{"type": "text", "text": {"content": title}}]},
            WEEK_PROPERTY: {"date": {"start": week_start.isoformat()}},
        }

    def _live_page(self, page_id: str | None) -> bool:
        if not page_id:
            return False
        try:
            page = self._call(self._client.pages.retrieve, page_id=page_id)
        except APIResponseError as e:
            if str(e.code) == "object_not_found":
                return False
            raise
        return not (page.get("archived") or page.get("in_trash"))

    def _clear(self, page_id: str) -> None:
        ids, cursor = [], None
        while True:
            kw = {"block_id": page_id, "page_size": BATCH}
            if cursor:
                kw["start_cursor"] = cursor
            resp = self._call(self._client.blocks.children.list, **kw)
            ids += [b["id"] for b in resp.get("results", [])]
            if not resp.get("has_more"):
                break
            cursor = resp.get("next_cursor")
        for block_id in ids:
            self._call(self._client.blocks.delete, block_id=block_id)

    def _append(self, page_id: str, blocks: list[dict]) -> None:
        for i in range(0, len(blocks), BATCH):
            self._call(self._client.blocks.children.append, idempotent=False,
                       block_id=page_id, children=blocks[i:i + BATCH])

    def publish(self, title: str, week_start: date, blocks: list[dict], page_id: str | None,
                on_created=None) -> str:
        """on_created(page_id)는 새 페이지를 만든 직후, 나머지 블록을 붙이기 전에 불린다.
        그래야 중간에 실패해도 다음 실행이 같은 페이지를 갱신한다(중복 페이지 없음)."""
        props = self._properties(title, week_start)
        if self._live_page(page_id):
            self._call(self._client.pages.update, page_id=page_id, properties=props)
            self._clear(page_id)
            self._append(page_id, blocks)
            return page_id
        created = self._call(self._client.pages.create, idempotent=False, parent={"database_id": self._db},
                             properties=props, children=blocks[:BATCH])
        new_id = created["id"]
        if on_created is not None:
            on_created(new_id)
        self._append(new_id, blocks[BATCH:])
        return new_id
