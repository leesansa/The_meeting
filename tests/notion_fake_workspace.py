"""테스트용 가짜 Notion 워크스페이스 (읽기 API, 2025-09-03 형식)."""
from datetime import datetime

from tests.fakes import notion_error


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")  # 실제 API처럼 밀리초 포함


class _NS:
    pass


class FakeWorkspace:
    def __init__(self):
        self.pages: dict[str, dict] = {}
        self.databases: dict[str, dict] = {}
        self.data_sources: dict[str, dict] = {}
        self.blocks_: dict[str, dict] = {}
        self.users_: dict[str, dict] = {}
        self.comments_: dict[str, list[dict]] = {}
        self.hidden: set[str] = set()
        self.comment_errors: dict[str, str] = {}
        self.users_restricted = False  # 연동에 "사용자 정보 읽기"가 꺼진 경우  # 페이지 ID → 댓글 목록 요청 시 낼 오류 코드
        self.calls: list[tuple[str, dict]] = []
        c = self.client = _NS()
        c.search = self._search
        c.pages = _NS(); c.pages.retrieve = self._page
        c.databases = _NS(); c.databases.retrieve = self._database
        c.data_sources = _NS(); c.data_sources.retrieve = self._data_source
        c.blocks = _NS(); c.blocks.retrieve = self._block
        c.comments = _NS(); c.comments.list = self._comments
        c.users = _NS(); c.users.retrieve = self._user

    # --- 데이터 준비 ---
    def _parent(self, parent: tuple[str, str]) -> dict:
        kind, pid = parent
        if kind == "workspace":
            return {"type": "workspace", "workspace": True}
        if kind == "data_source_id":
            return {"type": "data_source_id", "data_source_id": pid,
                    "database_id": self.data_sources[pid]["parent"]["database_id"]}
        return {"type": kind, kind: pid}

    def add_user(self, uid: str, name: str, *, email: str | None = None, bot: bool = False) -> None:
        u = {"object": "user", "id": uid, "name": name, "type": "bot" if bot else "person"}
        if bot:
            u["bot"] = {}
        else:
            u["person"] = {"email": email} if email else {}
        self.users_[uid] = u

    def add_page(self, pid: str, title: str, *, parent: tuple[str, str], created_by: str,
                 last_edited_by: str | None = None, created_at: datetime,
                 edited_at: datetime | None = None, in_trash: bool = False) -> None:
        self.pages[pid] = {
            "object": "page", "id": pid, "url": f"https://www.notion.so/{pid.replace('-', '')}",
            "created_time": _iso(created_at), "last_edited_time": _iso(edited_at or created_at),
            "created_by": {"object": "user", "id": created_by},
            "last_edited_by": {"object": "user", "id": last_edited_by or created_by},
            "parent": self._parent(parent), "in_trash": in_trash, "archived": in_trash,
            "properties": {"이름": {"id": "title", "type": "title",
                                   "title": [{"type": "text", "plain_text": title}]}},
        }

    def add_database(self, dbid: str, title: str, *, parent: tuple[str, str], data_source_id: str) -> None:
        self.databases[dbid] = {"object": "database", "id": dbid, "title": [{"plain_text": title}],
                                "parent": self._parent(parent), "in_trash": False, "archived": False,
                                "data_sources": [{"id": data_source_id, "name": title}]}
        self.data_sources[data_source_id] = {
            "object": "data_source", "id": data_source_id, "title": [{"plain_text": title}],
            "parent": {"type": "database_id", "database_id": dbid},
            "database_parent": self._parent(parent), "last_edited_time": "2026-01-01T00:00:00.000Z"}

    def add_block(self, bid: str, parent: tuple[str, str]) -> None:
        self.blocks_[bid] = {"object": "block", "id": bid, "parent": self._parent(parent)}

    def add_comment(self, page_id: str, cid: str, author: str, text: str, *, at: datetime,
                    discussion_id: str, edited_at: datetime | None = None, attachments: int = 0) -> None:
        self.comments_.setdefault(page_id, []).append({
            "object": "comment", "id": cid, "discussion_id": discussion_id, "created_time": _iso(at),
            "last_edited_time": _iso(edited_at or at),
            "created_by": {"object": "user", "id": author}, "parent": {"type": "page_id", "page_id": page_id},
            "rich_text": [{"plain_text": part} for part in text.split("|") if part],
            "attachments": [{"category": "productivity", "file": {"url": f"https://files.example/{cid}/{i}"}}
                            for i in range(attachments)]})

    def resolve_comment(self, cid: str) -> None:
        for page_id, items in self.comments_.items():
            self.comments_[page_id] = [c for c in items if c["id"] != cid]

    def hide(self, oid: str) -> None:
        self.hidden.add(oid)

    def count(self, name: str) -> int:
        return sum(1 for n, _ in self.calls if n == name)

    # --- API ---
    def _get(self, store: dict, oid: str, name: str) -> dict:
        self.calls.append((name, {"id": oid}))
        key = next((k for k in store if k.replace("-", "") == oid.replace("-", "")), None)
        if key is None or key in self.hidden:
            raise notion_error("object_not_found", 404)  # 실제 Notion처럼 하이픈 유무와 상관없이 찾는다
        return dict(store[key])

    def _page(self, page_id):
        return self._get(self.pages, page_id, "pages.retrieve")

    def _database(self, database_id):
        return self._get(self.databases, database_id, "databases.retrieve")

    def _data_source(self, data_source_id):
        return self._get(self.data_sources, data_source_id, "data_sources.retrieve")

    def _block(self, block_id):
        return self._get(self.blocks_, block_id, "blocks.retrieve")

    def _user(self, user_id):
        if self.users_restricted:
            self.calls.append(("users.retrieve", {"id": user_id}))
            raise notion_error("restricted_resource", 403)
        return self._get(self.users_, user_id, "users.retrieve")

    def _visible_ds(self, ds):
        return ds["id"] not in self.hidden and ds["parent"]["database_id"] not in self.hidden

    def _search(self, filter=None, sort=None, start_cursor=None, page_size=100, query=None):
        self.calls.append(("search", {"filter": filter, "start_cursor": start_cursor}))
        kind = (filter or {}).get("value")  # 필터가 없으면 실제 API처럼 페이지와 데이터 소스를 함께 준다
        items = []
        if kind in (None, "page"):
            items += [p for p in self.pages.values() if p["id"] not in self.hidden]
        if kind in (None, "data_source"):
            items += [d for d in self.data_sources.values() if self._visible_ds(d)]
        items.sort(key=lambda x: x["last_edited_time"],
                   reverse=(sort or {}).get("direction") == "descending")
        start = int(start_cursor or 0)
        page = items[start:start + page_size]
        more = start + page_size < len(items)
        return {"object": "list", "results": page, "has_more": more,
                "next_cursor": str(start + page_size) if more else None}

    def _comments(self, block_id, start_cursor=None, page_size=100):
        self.calls.append(("comments.list", {"block_id": block_id}))
        code = next((v for k, v in self.comment_errors.items()
                     if k.replace("-", "") == block_id.replace("-", "")), None)
        if code:
            raise notion_error(code, 404 if code == "object_not_found" else 403)
        if any(h.replace("-", "") == block_id.replace("-", "") for h in self.hidden):
            raise notion_error("object_not_found", 404)  # 실제 API: 볼 수 없는 페이지의 댓글은 404
        key = next((k for k in self.comments_ if k.replace("-", "") == block_id.replace("-", "")), None)
        items = self.comments_.get(key, [])
        start = int(start_cursor or 0)
        page = items[start:start + page_size]
        more = start + page_size < len(items)
        return {"results": page, "has_more": more, "next_cursor": str(start + page_size) if more else None}
