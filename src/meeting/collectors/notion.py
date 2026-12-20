"""Notion 수집기: 연동에 공유된 페이지·데이터베이스의 댓글과 페이지 생성·수정 기록 (설계 5.1).

"채널"은 공유된 개체 중 가장 위의 것(부모가 워크스페이스이거나 연동이 볼 수 없는 것)이고,
그 아래 페이지는 모두 그 채널 범위다.
"""
from collections.abc import Iterable

from meeting.domain import ChannelInfo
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

    @classmethod
    def from_settings(cls, s) -> "NotionCollector":
        if not s.notion_reader_token:
            raise ValueError("MEETING_NOTION_READER_TOKEN을 설정하세요")
        from notion_client import Client
        return cls(Client(auth=s.notion_reader_token), NotionCaller(),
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
            name = _title(obj) if node[0] == "page" else "[DB] " + _title(obj)
            out.append(ChannelInfo(obj["id"], name))
        return sorted(out, key=lambda c: c.name)
