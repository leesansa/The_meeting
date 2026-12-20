"""테스트용 가짜 LLM과 가짜 Notion."""
from meeting.llm import LLMUnavailable


class FakeLLM:
    def __init__(self, responses, model="fake", unavailable=False):
        self.responses = list(responses)
        self.model = model
        self.unavailable = unavailable
        self.calls: list[tuple[str, str]] = []

    def check(self) -> None:
        if self.unavailable:
            raise LLMUnavailable("fake llm is down")

    def complete(self, system: str, user: str) -> str:
        if self.unavailable:
            raise LLMUnavailable("fake llm is down")
        self.calls.append((system, user))
        if not self.responses:
            raise AssertionError("FakeLLM: no more scripted responses")
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def notion_error(code: str, status: int = 400):
    import httpx
    from notion_client import APIResponseError
    return APIResponseError(code, status, code, httpx.Headers(), "")


class _NS:
    pass


class FakeNotion:
    """notion_client.Client의 pages/blocks 일부를 메모리로 흉내 낸다."""

    def __init__(self, fail_first_create_with: str | None = None, always_fail: str | None = None,
                 fail_next_append_with: str | None = None):
        self.store: dict[str, dict] = {}
        self._children: dict[str, list[dict]] = {}
        self._batches: dict[str, list[int]] = {}
        self._fail_first = fail_first_create_with
        self._always_fail = always_fail
        self._fail_append = fail_next_append_with
        self._n = 0
        self.pages_api = _NS()
        self.pages_api.create = self._create
        self.pages_api.retrieve = self._retrieve
        self.pages_api.update = self._update
        self.blocks = _NS()
        self.blocks.delete = self._delete
        self.blocks.children = _NS()
        self.blocks.children.list = self._list
        self.blocks.children.append = self._append

    @property
    def pages(self):
        """API 호출(create/retrieve/update)과 테스트용 dict 조회를 함께 지원한다."""
        return _PagesView(self)

    def _check(self):
        if self._always_fail:
            raise notion_error(self._always_fail, 500)

    def _new_id(self, prefix):
        self._n += 1
        return f"{prefix}{self._n}"

    def _create(self, parent, properties, children=()):
        self._check()
        if self._fail_first:
            code, self._fail_first = self._fail_first, None
            raise notion_error(code, 429)
        pid = self._new_id("page-")
        self.store[pid] = {"id": pid, "parent": parent, "properties": properties, "archived": False}
        self._children[pid] = []
        self._batches[pid] = []
        self._add(pid, list(children))
        return {"id": pid}

    def _add(self, pid, children):
        for c in children:
            self._children[pid].append({**c, "id": self._new_id("blk-")})
        if children:
            self._batches[pid].append(len(children))

    def _retrieve(self, page_id):
        self._check()
        if page_id not in self.store:
            raise notion_error("object_not_found", 404)
        return dict(self.store[page_id])

    def _update(self, page_id, properties):
        self._check()
        self.store[page_id]["properties"] = properties
        return {"id": page_id}

    def _list(self, block_id, start_cursor=None, page_size=100):
        self._check()
        items = self._children[block_id]
        start = int(start_cursor or 0)
        page = items[start:start + page_size]
        more = start + page_size < len(items)
        return {"results": page, "has_more": more, "next_cursor": str(start + page_size) if more else None}

    def _append(self, block_id, children):
        self._check()
        if self._fail_append:
            code, self._fail_append = self._fail_append, None
            raise notion_error(code, 400)
        if len(children) > 100:
            raise notion_error("validation_error")
        self._add(block_id, list(children))
        return {}

    def _delete(self, block_id):
        self._check()
        for pid, items in self._children.items():
            self._children[pid] = [b for b in items if b["id"] != block_id]
        return {}

    # 테스트 도우미
    def children(self, page_id):
        return self._children[page_id]

    def append_batches(self, page_id):
        return self._batches[page_id]


class _PagesView(dict):
    def __init__(self, fake):
        super().__init__(fake.store)
        self._fake = fake
        self.create = fake.pages_api.create
        self.retrieve = fake.pages_api.retrieve
        self.update = fake.pages_api.update

    def __getitem__(self, key):
        return self._fake.store[key]
