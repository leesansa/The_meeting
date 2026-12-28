"""Notion 수집기: 연동에 공유된 페이지·데이터베이스의 댓글과 페이지 생성·수정 기록 (설계 5.1).

"채널"은 공유된 개체 중 가장 위의 것(부모가 워크스페이스이거나 연동이 볼 수 없는 것)이고,
그 아래 페이지는 모두 그 채널 범위다.
"""
from collections.abc import Iterable, Sequence
from datetime import datetime

from notion_client import APIResponseError

from meeting.domain import ChannelInfo, CollectResult, Message, UserProfile
from meeting.notion_api import NotionCaller, is_not_found

PAGE = 100
Node = tuple[str, str]  # ("page" | "database", 정규화한 id)


def norm_id(s: str) -> str:
    return (s or "").replace("-", "").lower()


def _plain(parts) -> str:
    return "".join(p.get("plain_text", "") for p in parts or [])


def _title(obj: dict) -> str:
    if obj.get("object") == "database":
        return _plain(obj.get("title")) or "(제목 없음)"
    for prop in (obj.get("properties") or {}).values():
        if prop.get("type") == "title":
            return _plain(prop.get("title")) or "(제목 없음)"
    return "(제목 없음)"


def _comment_body(c: dict) -> str:
    text = _plain(c.get("rich_text"))
    n = len(c.get("attachments") or [])
    note = f"[첨부 {n}개]" if n else ""
    return " ".join(x for x in (text, note) if x)


def _edited_at(c: dict) -> datetime | None:
    edited = c.get("last_edited_time")
    return datetime.fromisoformat(edited) if edited and edited != c["created_time"] else None


def _trashed(obj: dict) -> bool:
    return bool(obj.get("in_trash") or obj.get("archived"))


class NotionCollector:
    platform = "notion"

    def __init__(self, client, caller: NotionCaller, *, exclude_ids: Iterable[str] = ()):
        self._client = client
        self._call = caller.call
        self._exclude = {norm_id(i) for i in exclude_ids if i}
        self._objects: dict[Node, dict | None] = {}
        self._roots: dict[Node, Node | None] = {}
        self._profiles: dict[str, UserProfile] = {}
        self._bots: set[str] = set()
        self._recent: list[dict] = []
        self._recent_cursor: str | None = None
        self._recent_done = False

    @classmethod
    def from_settings(cls, s) -> "NotionCollector":
        if not s.notion_reader_token:
            raise ValueError("MEETING_NOTION_READER_TOKEN을 설정하세요")
        from meeting.notion_api import make_client
        return cls(make_client(s.notion_reader_token), NotionCaller(),
                   exclude_ids=[s.notion_digest_database_id])

    # --- 개체와 조상 ---
    def _fetch(self, node: Node) -> dict | None:
        if node not in self._objects:
            kind, oid = node
            fn, key = ((self._client.pages.retrieve, "page_id") if kind == "page"
                       else (self._client.databases.retrieve, "database_id"))
            try:
                self._objects[node] = self._call(fn, **{key: oid})
            except Exception as e:
                if not is_not_found(e):
                    raise
                self._objects[node] = None
        return self._objects[node]

    def _remember(self, node: Node, obj: dict) -> None:
        self._objects.setdefault(node, obj)

    def _parent_node(self, parent: dict) -> Node | None:
        """부모 개체. 워크스페이스이거나 볼 수 없으면 None."""
        kind = (parent or {}).get("type")
        if kind == "page_id":
            return ("page", norm_id(parent["page_id"]))
        if kind == "database_id":
            return ("database", norm_id(parent["database_id"]))
        if kind == "data_source_id":
            db = parent.get("database_id")
            if not db:
                try:
                    ds = self._call(self._client.data_sources.retrieve, data_source_id=parent["data_source_id"])
                except Exception as e:
                    if not is_not_found(e):
                        raise
                    return None
                db = ds["parent"]["database_id"]
            return ("database", norm_id(db))
        if kind == "block_id":
            try:
                block = self._call(self._client.blocks.retrieve, block_id=parent["block_id"])
            except Exception as e:
                if not is_not_found(e):
                    raise
                return None
            return self._parent_node(block.get("parent"))
        return None

    def _root(self, node: Node) -> Node | None:
        """이 개체가 속한 채널(가장 위 개체). 제외 대상이나 볼 수 없는 개체면 None."""
        if node in self._roots:
            return self._roots[node]
        chain, current, root = [], node, None
        while True:
            if current[1] in self._exclude:
                break
            obj = self._fetch(current)
            if obj is None:
                root = None if current == node else chain[-1]
                break
            chain.append(current)
            if current in self._roots:
                root = self._roots[current]
                break
            parent = self._parent_node(obj.get("parent"))
            if parent is None:
                root = current
                break
            current = parent
        for n in chain:
            self._roots[n] = root
        if current[1] in self._exclude:
            self._roots[node] = None
        return self._roots.get(node, root)

    def _search_all(self, kind: str):
        cursor = None
        while True:
            kw = {"filter": {"property": "object", "value": kind}, "page_size": PAGE}
            if cursor:
                kw["start_cursor"] = cursor
            resp = self._call(self._client.search, **kw)
            yield from resp.get("results", [])
            if not resp.get("has_more"):
                return
            cursor = resp.get("next_cursor")

    @staticmethod
    def _name(node: Node, obj: dict) -> str:
        return _title(obj) if node[0] == "page" else "[DB] " + _title(obj)

    def _check_channel(self, channel: str) -> None:
        """켠 채널이 아직 가장 위 개체인지 확인한다. 아니면 조용히 0건이 되지 않도록 오류로 알린다."""
        for kind in ("page", "database"):
            node = (kind, channel)
            if channel in self._exclude or self._fetch(node) is None:
                continue
            root = self._root(node)
            if root == node:
                return
            if root is not None:
                top = self._fetch(root)
                raise RuntimeError(
                    f"더 위의 '{self._name(root, top)}'이(가) 공유되어 이 채널의 기록은 그쪽으로 모입니다. "
                    "관리 화면에서 그 채널을 켜고 이 채널은 끄세요.")
        raise RuntimeError("채널 페이지를 볼 수 없습니다(공유 해제, 삭제 또는 주간 자료 DB). 관리 화면에서 끄세요.")

    def list_channels(self) -> list[ChannelInfo]:
        roots: set[Node] = set()
        for page in self._search_all("page"):
            node = ("page", norm_id(page["id"]))
            self._remember(node, page)
            roots.add(self._root(node))
        for ds in self._search_all("data_source"):
            roots.add(self._root(("database", norm_id(ds["parent"]["database_id"]))))
        out = []
        for node in filter(None, roots):
            obj = self._fetch(node)
            if obj is None or _trashed(obj):
                continue
            out.append(ChannelInfo(obj["id"], self._name(node, obj)))
        return sorted(out, key=lambda c: c.name)

    # --- 작성자 ---
    def user_profile(self, external_id: str) -> UserProfile:
        if external_id not in self._profiles:
            try:
                u = self._call(self._client.users.retrieve, user_id=external_id)
            except APIResponseError as e:
                if e.code == "restricted_resource":
                    raise RuntimeError("Notion 수집용 연동에 '사용자 정보 읽기' 기능이 꺼져 있습니다 "
                                       "(docs/setup.md 13절).") from e
                if not is_not_found(e):
                    raise
                u = {"id": external_id}  # 탈퇴한 사용자 등: ID로 표시한다
            if u.get("type") == "bot":
                self._bots.add(external_id)
            email = (u.get("person") or {}).get("email")
            self._profiles[external_id] = UserProfile(external_id, u.get("name") or external_id, email)
        return self._profiles[external_id]

    def _is_bot(self, user_id: str) -> bool:
        self.user_profile(user_id)
        return user_id in self._bots

    # --- 최근 수정 페이지 (검색 결과는 채널끼리 함께 쓴다) ---
    def _recent_pages(self, oldest: datetime) -> list[dict]:
        while not self._recent_done and (
                not self._recent or datetime.fromisoformat(self._recent[-1]["last_edited_time"]) >= oldest):
            kw = {"filter": {"property": "object", "value": "page"},
                  "sort": {"timestamp": "last_edited_time", "direction": "descending"}, "page_size": PAGE}
            if self._recent_cursor:
                kw["start_cursor"] = self._recent_cursor
            resp = self._call(self._client.search, **kw)
            self._recent += resp.get("results", [])
            self._recent_cursor = resp.get("next_cursor")
            # 커서 없이 has_more만 참인 응답이 와도 처음부터 다시 받지 않는다
            self._recent_done = not resp.get("has_more") or not self._recent_cursor
        return [p for p in self._recent if datetime.fromisoformat(p["last_edited_time"]) >= oldest]

    def channel_of(self, page_id: str) -> str | None:
        root = self._root(("page", norm_id(page_id)))
        return root[1] if root else None

    def _edit_records(self, channel_id: str, page: dict, oldest: datetime) -> list[Message]:
        title = _title(page)
        out = []
        created, edited = page["created_time"], page["last_edited_time"]
        events = [("created", created, page["created_by"]["id"], "[생성] ")]
        if edited != created:
            events.append((f"edited:{edited}", edited, page["last_edited_by"]["id"], "[수정] "))
        for suffix, stamp, author, prefix in events:
            if datetime.fromisoformat(stamp) < oldest or self._is_bot(author):
                continue
            out.append(Message(
                platform="notion", source_id=f"{page['id']}:{suffix}", channel_external_id=channel_id,
                author_external_id=author, thread_key=page["id"], kind="page_edit", body=prefix + title,
                permalink=page["url"], raw={"page_id": page["id"], "title": title},
                created_at=datetime.fromisoformat(stamp), edited_at=None))
        return out

    def _comments(self, channel_id: str, page: dict, oldest: datetime) -> list[Message]:
        out, cursor = [], None
        while True:
            kw = {"block_id": page["id"], "page_size": PAGE}
            if cursor:
                kw["start_cursor"] = cursor
            try:
                resp = self._call(self._client.comments.list, **kw)
            except APIResponseError as e:
                if e.code == "object_not_found":
                    return out  # 검색 뒤에 휴지통으로 갔거나 공유가 풀린 페이지: 이 페이지만 건너뛴다
                if e.code == "restricted_resource":
                    raise RuntimeError("Notion 수집용 연동에 '댓글 읽기' 기능이 꺼져 있습니다 "
                                       "(docs/setup.md 13절).") from e
                raise
            for c in resp.get("results", []):
                author = c["created_by"]["id"]
                touched = _edited_at(c) or datetime.fromisoformat(c["created_time"])  # 최근에 고친 옛 댓글도 반영한다
                if touched < oldest or self._is_bot(author):
                    continue
                out.append(Message(
                    platform="notion", source_id=c["id"], channel_external_id=channel_id,
                    author_external_id=author, thread_key=page["id"], kind="comment",
                    body=_comment_body(c),
                    permalink=f"{page['url']}?d={norm_id(c['discussion_id'])}",
                    raw=c, created_at=datetime.fromisoformat(c["created_time"]), edited_at=_edited_at(c)))
            if not resp.get("has_more"):
                return out
            cursor = resp.get("next_cursor")

    def collect(self, channel_external_id: str, oldest: datetime,
                follow_threads: Sequence[str]) -> CollectResult:
        channel = norm_id(channel_external_id)
        self._check_channel(channel)
        out: list[Message] = []
        pages: dict[str, dict] = {}
        for page in self._recent_pages(oldest):
            node = ("page", norm_id(page["id"]))
            self._remember(node, page)
            if _trashed(page) or self.channel_of(page["id"]) != channel:
                continue
            pages[node[1]] = page
            out += self._edit_records(channel_external_id, page, oldest)
        # 최근 30일 안에 댓글이 있던 페이지는 본문이 오래돼도 댓글을 다시 확인한다.
        for pid in follow_threads:
            key = norm_id(pid)
            if key in pages or self.channel_of(pid) != channel:
                continue
            page = self._fetch(("page", key))
            if page is not None and not _trashed(page):
                pages[key] = page
        for page in pages.values():
            out += self._comments(channel_external_id, page, oldest)
        # Notion 기록은 삭제로 표시하지 않는다(해결된 댓글이 API에서 사라지므로).
        return CollectResult(messages=out, scanned_threads=set())
