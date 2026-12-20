"""테스트용 가짜 Discord REST 서버 (httpx.MockTransport 핸들러)."""
import json
import re
from datetime import datetime

import httpx

VIEW_CHANNEL = 1 << 10
BASE = "https://discord.com/api/v10"


def user(uid: str, name: str, *, bot: bool = False, global_name: bool = True) -> dict:
    return {"id": uid, "username": f"u{uid}", "global_name": name if global_name else None, "bot": bot}


class FakeDiscord:
    def __init__(self, guild_id: str = "G1"):
        self.guild_id = guild_id
        self.channels: dict[str, dict] = {}
        self.msgs: dict[str, list[dict]] = {}
        self.threads: dict[str, dict] = {}
        self.forbidden: set[str] = set()
        self.users: dict[str, dict] = {}
        self.requests: list[httpx.Request] = []
        self._rate_limited = 0
        self.message_content_intent = True
        self._retry_after = 0.5
        # 서버 역할의 기본 권한. @everyone 역할 ID는 서버 ID와 같다.
        self.roles: dict[str, int] = {guild_id: VIEW_CHANNEL}
        self.repeat_archived_page = False  # 비정상 응답: 보관 스레드 목록이 같은 페이지를 계속 돌려줌

    # --- 데이터 준비 ---
    def add_channel(self, cid: str, name: str, type: int = 0, private: bool = False) -> None:
        overwrites = [{"id": self.guild_id, "type": 0, "allow": "0",
                       "deny": str(VIEW_CHANNEL if private else 0)}]
        self.channels[cid] = {"id": cid, "name": name, "type": type, "guild_id": self.guild_id,
                              "permission_overwrites": overwrites}
        self.msgs.setdefault(cid, [])

    def add_message(self, channel_id: str, mid: str, author: dict, content: str, *, at: datetime,
                    type: int = 0, webhook: bool = False, mentions=(), attachments=(),
                    thread: dict | None = None, edited_at: datetime | None = None,
                    extra: dict | None = None) -> dict:
        m = {"id": mid, "channel_id": channel_id, "type": type, "author": author, "content": content,
             "timestamp": at.isoformat(), "edited_timestamp": edited_at.isoformat() if edited_at else None,
             "mentions": list(mentions), "attachments": [{"id": f"a{i}", "filename": f}
                                                         for i, f in enumerate(attachments)]}
        if webhook:
            m["webhook_id"] = "W1"
        if thread:
            m["thread"] = thread
        if extra:
            m.update(extra)
        self.msgs.setdefault(channel_id, []).append(m)
        self.users.setdefault(author["id"], author)
        return m

    def delete_message(self, channel_id: str, mid: str) -> None:
        self.msgs[channel_id] = [m for m in self.msgs[channel_id] if m["id"] != mid]

    def add_role(self, rid: str, permissions: int) -> None:
        self.roles[rid] = permissions

    def set_overwrite(self, cid: str, rid: str, *, allow: int = 0, deny: int = 0) -> None:
        ows = [o for o in self.channels[cid]["permission_overwrites"] if o["id"] != rid]
        ows.append({"id": rid, "type": 0, "allow": str(allow), "deny": str(deny)})
        self.channels[cid]["permission_overwrites"] = ows

    def make_private(self, cid: str) -> None:
        self.channels[cid]["permission_overwrites"][0]["deny"] = str(VIEW_CHANNEL)

    def add_thread(self, tid: str, parent_id: str, *, private: bool = False, archived: bool = False,
                   archive_at: datetime | None = None, type: int | None = None) -> None:
        self.threads[tid] = {"id": tid, "parent_id": parent_id,
                             "type": type if type is not None else (12 if private else 11),
                             "guild_id": self.guild_id,
                             "thread_metadata": {"archived": archived,
                                                 "archive_timestamp": archive_at.isoformat() if archive_at else None}}
        self.msgs.setdefault(tid, [])

    def delete_thread(self, tid: str) -> None:
        self.threads.pop(tid, None)
        self.msgs.pop(tid, None)

    def forbid(self, channel_id: str) -> None:
        self.forbidden.add(channel_id)

    def rate_limit_next(self, n: int = 1, retry_after: float = 0.5) -> None:
        self._rate_limited, self._retry_after = n, retry_after

    def requested(self, pattern: str) -> int:
        return sum(1 for r in self.requests if re.fullmatch(pattern, r.url.path.removeprefix("/api/v10")))

    # --- HTTP ---
    def client(self, token: str = "test-token") -> httpx.Client:
        return httpx.Client(base_url=BASE, headers={"Authorization": f"Bot {token}"},
                            transport=httpx.MockTransport(self._handle))

    @staticmethod
    def _json(data, status: int = 200) -> httpx.Response:
        return httpx.Response(status, content=json.dumps(data).encode(),
                              headers={"Content-Type": "application/json"})

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._rate_limited:
            self._rate_limited -= 1
            return self._json({"message": "rate limited", "retry_after": self._retry_after, "global": False}, 429)
        path = request.url.path.removeprefix("/api/v10")
        q = request.url.params
        if m := re.fullmatch(r"/guilds/(\w+)/channels", path):
            return self._json(list(self.channels.values()))
        if m := re.fullmatch(r"/guilds/(\w+)/roles", path):
            return self._json([{"id": rid, "name": rid, "permissions": str(p)} for rid, p in self.roles.items()])
        if m := re.fullmatch(r"/guilds/(\w+)/threads/active", path):
            return self._json({"threads": [t for t in self.threads.values()
                                           if not t["thread_metadata"]["archived"]]})
        if m := re.fullmatch(r"/channels/(\w+)/threads/archived/public", path):
            cid = m.group(1)
            before = q.get("before")
            limit = int(q.get("limit", 50))
            items = sorted((t for t in self.threads.values() if t["parent_id"] == cid and t["type"] in (10, 11)
                            and t["thread_metadata"]["archived"]),
                           key=lambda t: t["thread_metadata"]["archive_timestamp"], reverse=True)
            if before and not self.repeat_archived_page:  # 실제 API처럼 "그 시각보다 이전"만
                b = datetime.fromisoformat(before)
                items = [t for t in items if datetime.fromisoformat(t["thread_metadata"]["archive_timestamp"]) < b]
            return self._json({"threads": items[:limit], "has_more": len(items) > limit})
        if path == "/applications/@me":
            return self._json({"id": "APP", "flags": (1 << 19) if self.message_content_intent else 0})
        if m := re.fullmatch(r"/channels/(\w+)", path):
            ch = self.channels.get(m.group(1)) or self.threads.get(m.group(1))
            return self._json(ch) if ch else self._json({"message": "Unknown Channel", "code": 10003}, 404)
        if m := re.fullmatch(r"/channels/(\w+)/messages", path):
            cid = m.group(1)
            if cid in self.forbidden:
                return self._json({"message": "Missing Access", "code": 50001}, 403)
            if cid not in self.msgs:
                return self._json({"message": "Unknown Channel", "code": 10003}, 404)
            after = int(q.get("after", 0))
            limit = int(q.get("limit", 50))
            items = sorted((x for x in self.msgs[cid] if int(x["id"]) > after), key=lambda x: int(x["id"]))
            return self._json(list(reversed(items[:limit])))
        if m := re.fullmatch(r"/users/(\w+)", path):
            u = self.users.get(m.group(1))
            return self._json(u) if u else self._json({"message": "Unknown User", "code": 10013}, 404)
        return self._json({"message": "not found"}, 404)
