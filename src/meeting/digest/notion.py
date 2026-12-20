"""주간 회의 자료를 Notion 데이터베이스에 게시한다. 같은 주는 같은 페이지를 갱신한다."""
import time
from datetime import date

from notion_client import APIResponseError

TITLE_PROPERTY = "이름"
WEEK_PROPERTY = "주 시작"
BATCH = 100
RETRY_CODES = {"rate_limited", "internal_server_error", "service_unavailable", "gateway_timeout"}
RETRY_WAITS = (1, 2, 4)


class NotionPublisher:
    def __init__(self, client, database_id: str, sleep=time.sleep, min_interval_s: float = 0.35):
        self._client = client
        self._db = database_id
        self._sleep = sleep
        self._min_interval = min_interval_s
        self._last_call = 0.0

    @classmethod
    def from_settings(cls, s) -> "NotionPublisher":
        from notion_client import Client
        return cls(Client(auth=s.notion_token), s.notion_digest_database_id)

    def _call(self, fn, **kwargs):
        """초당 약 3건 제한을 지키고, 일시 오류는 1·2·4초 기다리며 최대 3번 다시 시도한다."""
        for attempt in range(len(RETRY_WAITS) + 1):
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                self._sleep(wait)
            self._last_call = time.monotonic()
            try:
                return fn(**kwargs)
            except APIResponseError as e:
                retryable = str(e.code) in RETRY_CODES or (e.status or 0) >= 500
                if not retryable or attempt == len(RETRY_WAITS):
                    raise
                self._sleep(RETRY_WAITS[attempt])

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
            self._call(self._client.blocks.children.append, block_id=page_id, children=blocks[i:i + BATCH])

    def publish(self, title: str, week_start: date, blocks: list[dict], page_id: str | None) -> str:
        props = self._properties(title, week_start)
        if self._live_page(page_id):
            self._call(self._client.pages.update, page_id=page_id, properties=props)
            self._clear(page_id)
            self._append(page_id, blocks)
            return page_id
        created = self._call(self._client.pages.create, parent={"database_id": self._db},
                             properties=props, children=blocks[:BATCH])
        new_id = created["id"]
        self._append(new_id, blocks[BATCH:])
        return new_id
