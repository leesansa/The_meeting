# 3단계: Discord 수집과 계정 연결 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 관리자가 켠 Discord 공개 채널(과 그 공개 스레드)의 메시지를 매일 수집하고, 관리자가 "계정 연결" 화면에서 Discord 계정을 사내 인물과 연결하면 Slack 발언과 같은 사람으로 합쳐져 조회·주간 자료에 나오게 한다.

**Architecture:** `DiscordCollector`가 1단계의 `Collector` 프로토콜을 구현한다. 상주 봇 없이 Discord REST API(v10)를 `httpx`로 호출한다. 수집 실행기(`meeting.runner.run_collection`), 저장, 삭제 표시, 주간 자료는 플랫폼과 무관하게 이미 동작하므로 고치지 않는다. Discord는 이메일을 주지 않으므로 `identities.person_id`를 관리자가 직접 정한다. DB 스키마 변경은 없다 (`platform` ENUM에 이미 `discord`가 있음).

**Tech Stack:** Python 3.13, httpx(이미 설치됨, 의존성에 명시만 추가), SQLAlchemy 2, Streamlit, pytest + `httpx.MockTransport`(가짜 Discord 서버).

**Spec:** `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md` (5.1 수집, 5.2 인물 통합, 5.5 조회 화면의 관리자 메뉴, 6장 개인정보, 7장 3단계)

## Global Constraints

- 개인 대화(DM)와 비공개 채널, 비공개 스레드는 수집하지 않는다. 관리자가 켠 채널만 수집한다. 새 채널은 꺼진 상태로 등록된다(1단계 `sync_channels` 그대로).
- "공개 채널" 판정: 채널의 `permission_overwrites` 중 `id == guild_id`(@everyone 역할)인 항목의 `deny`에 VIEW_CHANNEL(`1 << 10` = 1024)이 들어 있으면 비공개다.
- 수집 대상 채널 종류: `type` 0(텍스트), 5(공지). 스레드는 `type` 11(공개 스레드)만. `type` 12(비공개 스레드)는 수집하지 않는다.
- 수집 대상 메시지 종류: `type` 0(일반), 19(답장). 봇(`author.bot`)과 웹후크(`webhook_id`) 메시지는 제외. 스레드 첫 메시지 표시용 `type` 21은 제외.
- API 기준 주소: `https://discord.com/api/v10`. 인증 헤더: `Authorization: Bot <토큰>`.
- 429 응답은 본문의 `retry_after`(초, 실수) 또는 `Retry-After` 헤더만큼 기다렸다 다시 시도한다. 최대 5회, 넘으면 예외(채널별 오류로 기록됨).
- 증분 수집 기준 시각은 Discord ID(snowflake)로 바꿔 `after`에 넣는다: `(밀리초 - 1420070400000) << 22`.
- 원문 링크: `https://discord.com/channels/{guild_id}/{채널 또는 스레드 id}/{메시지 id}`.
- 비밀값(Discord 봇 토큰)은 `.env`에만 두고 커밋하지 않는다. 테스트에 실제 대화 내용을 넣지 않는다.
- 계정 연결과 해제는 관리자만 할 수 있고, `access_log`에 `link_identity` 작업으로 남긴다.

## Review Focus

1. **Message Content Intent가 꺼진 봇**: 본문이 모두 빈 문자열로 온다. 빈 메시지를 조용히 저장하면 안 되고, 해당 채널 수집이 "Message Content Intent를 켜세요" 오류로 기록돼야 한다. → Task 2 테스트
2. **비공개 채널·비공개 스레드**: 채널 목록 새로고침에 나오면 안 되고, 수집 중에도 비공개 스레드는 읽지 않아야 한다. → Task 1·3 테스트
3. **수동 연결이 다음 수집에서 풀림**: 관리자가 연결한 Discord 계정은 다음 수집이 이름을 갱신해도 연결이 유지돼야 한다. → Task 4 테스트
4. **스레드가 지워지거나(404) 권한이 사라짐(403)**: 404면 그 스레드 답글을 삭제로 표시하고, 403이면 아무것도 지우지 않고 나머지 수집을 계속한다. → Task 3 테스트
5. **요청 제한(429)과 100건 넘는 메시지**: 기다렸다가 이어서 받고, 100건씩 끊어 받은 메시지가 빠짐없이 저장돼야 한다. → Task 1·2 테스트

---

## 파일 구조

| 파일 | 역할 |
|---|---|
| `src/meeting/collectors/discord.py` (새로) | Discord REST 호출, 채널 목록, 메시지·스레드 수집, 작성자 정보 |
| `src/meeting/identity.py` (수정) | 계정 연결 후보 목록, 연결·해제 |
| `src/meeting/config.py`, `.env.example` (수정) | `discord_bot_token`, `discord_guild_id` |
| `src/meeting/__main__.py` (수정) | `collect discord`, `sync-channels discord` |
| `src/meeting/webapp/views.py`, `app.py` (수정) | 플랫폼별 채널 새로고침 버튼, "계정 연결" 절 |
| `tests/discord_fake.py` (새로) | 가짜 Discord 서버 (`httpx.MockTransport`용 핸들러) |
| `tests/test_discord.py`, `tests/test_identity_link.py`, `tests/test_discord_collection.py` (새로) | 테스트 |
| `docs/setup.md`, `README.md` (수정) | Discord 앱 준비, 계정 연결 안내 |

---

### Task 1: Discord API 클라이언트와 공개 채널 목록

**Files:**
- Create: `src/meeting/collectors/discord.py`, `tests/discord_fake.py`, `tests/test_discord.py`
- Modify: `src/meeting/config.py`, `.env.example`, `pyproject.toml` (`"httpx>=0.27"` 추가)

**Interfaces:**
- Consumes: `meeting.domain.ChannelInfo`, `UserProfile`
- Produces:
  - `snowflake_from_dt(dt: datetime) -> int`, `dt_from_iso(s: str) -> datetime` (UTC, tz-aware)
  - `class DiscordAPI(http: httpx.Client, sleep=time.sleep, max_retries=5)` with `get(path: str, **params) -> Any` (429 처리 포함). 404는 `DiscordNotFound`, 403은 `DiscordForbidden` 예외로 바꾼다. 그 밖의 4xx/5xx는 `httpx.HTTPStatusError` 그대로.
  - `class DiscordCollector(api: DiscordAPI, guild_id: str)` with `platform = "discord"`, `list_channels() -> list[ChannelInfo]`, `from_settings(s)` (토큰이나 길드 ID가 비면 `ValueError("MEETING_DISCORD_BOT_TOKEN과 MEETING_DISCORD_GUILD_ID를 설정하세요")`)
  - Settings: `discord_bot_token: str = ""`, `discord_guild_id: str = ""`
  - `tests/discord_fake.py`: `class FakeDiscord(guild_id="G1")` — `add_channel(id, name, type=0, private=False)`, `add_message(channel_id, id, author, content, *, type=0, bot=False, webhook=False, at: datetime, mentions=(), attachments=(), thread: dict|None=None, edited_at=None)`, `add_thread(id, parent_id, *, private=False, archived=False, archive_at: datetime|None=None)`, `delete_thread(id)`, `forbid(channel_id)`, `rate_limit_next(n=1, retry_after=0.5)`, `requests: list[httpx.Request]`, `client() -> httpx.Client` (MockTransport + base_url). 메시지 `id`는 테스트가 `snowflake_from_dt(at)`에 순번을 더해 만든다. 핸들러는 `GET /guilds/{g}/channels`, `GET /channels/{id}/messages?after&limit`(after보다 큰 id를 최신순으로 limit개), `GET /guilds/{g}/threads/active`, `GET /channels/{id}/threads/archived/public?before&limit`(archive 시각 내림차순, `has_more`), `GET /users/{id}`를 흉내 내고, 알 수 없는 채널은 404 `{"code":10003}`, `forbid`한 채널은 403을 돌려준다.

- [ ] **Step 1: Write the failing tests** (`tests/test_discord.py`)

```python
def test_snowflake_round_trip_boundary():
    at = datetime(2026, 12, 14, 0, 0, tzinfo=UTC)
    assert snowflake_from_dt(at) == (int(at.timestamp() * 1000) - 1420070400000) << 22

def test_list_channels_only_public_text_and_announcement():
    fake = FakeDiscord()
    fake.add_channel("10", "general"); fake.add_channel("11", "notice", type=5)
    fake.add_channel("12", "secret", private=True); fake.add_channel("13", "voice", type=2)
    fake.add_channel("14", "forum", type=15)
    names = [c.name for c in collector(fake).list_channels()]
    assert names == ["general", "notice"]

def test_rate_limited_request_waits_and_retries():
    fake = FakeDiscord(); fake.add_channel("10", "general"); fake.rate_limit_next(1, retry_after=0.5)
    slept = []
    c = DiscordCollector(DiscordAPI(fake.client(), sleep=slept.append), "G1")
    assert [x.name for x in c.list_channels()] == ["general"] and slept == [0.5]

def test_rate_limit_gives_up_after_max_retries():
    fake = FakeDiscord(); fake.rate_limit_next(6)
    with pytest.raises(Exception):
        DiscordCollector(DiscordAPI(fake.client(), sleep=lambda s: None), "G1").list_channels()

def test_bot_token_header_and_settings_required():
    fake = FakeDiscord(); collector(fake).list_channels()
    assert fake.requests[0].headers["Authorization"] == "Bot test-token"
    with pytest.raises(ValueError, match="MEETING_DISCORD_BOT_TOKEN"):
        DiscordCollector.from_settings(Settings(database_url="x"))
```

(`collector(fake)`는 이 파일의 도우미: `DiscordCollector(DiscordAPI(fake.client(), sleep=lambda s: None), "G1")`. `fake.client()`는 `Authorization: Bot test-token` 헤더를 붙인 클라이언트를 돌려준다.)

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_discord.py -q` → FAIL (모듈 없음)
- [ ] **Step 3: Implement** `FakeDiscord`, `snowflake_from_dt`, `dt_from_iso`, `DiscordAPI`, `DiscordCollector.list_channels`/`from_settings`, 설정 두 개와 `.env.example` 항목. `from_settings`는 `httpx.Client(base_url="https://discord.com/api/v10", headers={"Authorization": f"Bot {token}"}, timeout=30)`을 만든다.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → 모두 PASS
- [ ] **Step 5: Commit** `Add Discord API client and public channel listing`

---

### Task 2: 채널 메시지 수집

**Files:**
- Modify: `src/meeting/collectors/discord.py`
- Test: `tests/test_discord.py`

**Interfaces:**
- Consumes: Task 1의 `DiscordAPI`, `FakeDiscord`, `snowflake_from_dt`
- Produces:
  - `DiscordCollector.collect(channel_external_id: str, oldest: datetime, follow_threads: Sequence[str]) -> CollectResult` (이 Task에서는 채널 본문만; 스레드는 Task 3)
  - `DiscordCollector.user_profile(external_id: str) -> UserProfile` — 수집 중 본 `author`로 캐시를 채우고(`display_name = global_name or username`, `email=None`), 캐시에 없으면 `GET /users/{id}`, 실패하면 `UserProfile(id, id, None)`.
  - `class MessageContentIntentOff(RuntimeError)`
  - 메시지 매핑: `source_id = 메시지 id`, `channel_external_id = 부모 채널 id`, `thread_key = 메시지 id`, `kind="message"`, `created_at = timestamp`, `edited_at = edited_timestamp`.
  - 본문: `<@id>`와 `<@!id>`를 `mentions`의 이름으로 `@이름` 치환. 첨부가 있으면 줄마다 `[첨부] 파일이름`을 덧붙인다.

- [ ] **Step 1: Write the failing tests**

```python
def test_collect_pages_through_more_than_100_messages_after_oldest():
    # 250건 + oldest 이전 1건 → 250건, 요청의 after는 snowflake_from_dt(oldest)
def test_skips_bots_webhooks_and_system_messages_keeps_inline_replies():
    # type 0 사람, type 19 답장 → 남음 / bot, webhook, type 7(입장) → 빠짐
def test_mentions_attachments_permalink_and_edit_time():
    # "<@!42> 확인" + mentions=[{"id":"42","global_name":"이지은"}] → "@이지은 확인"
    # 첨부 a.png → 본문 끝 "[첨부] a.png"
    # permalink == "https://discord.com/channels/G1/10/<id>"; edited_at == 수정 시각
def test_user_profile_from_seen_author_without_extra_request():
    # collect 뒤 user_profile("7").display_name == "김민수", email is None, /users 요청 없음
def test_all_empty_bodies_means_message_content_intent_off():
    # 사람 메시지 3건 이상, 모두 content == "" 이고 첨부 없음 → MessageContentIntentOff
    # 메시지에 "Message Content Intent" 문구 포함
def test_a_few_empty_bodies_are_not_an_error():
    # 빈 메시지 2건 + 정상 1건 → 오류 없음
```

(위 주석은 각 테스트가 단언할 값이다. 시나리오 데이터는 `FakeDiscord`로 만든다.)

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_discord.py -q` → 새 테스트 FAIL
- [ ] **Step 3: Implement** `collect`(채널 본문 부분), `user_profile`, 본문 변환, intent 검사. 페이지 넘기기: `after`로 100개씩 받고, 다음 `after`는 받은 id 중 최댓값, 100개 미만이면 끝. intent 검사는 한 채널에서 남긴 사람 메시지가 3건 이상이고 전부 본문과 첨부가 비었을 때만 예외.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: Commit** `Collect Discord channel messages with mentions and attachments`

---

### Task 3: 스레드 수집

**Files:**
- Modify: `src/meeting/collectors/discord.py`
- Test: `tests/test_discord.py`

**Interfaces:**
- Consumes: Task 2의 `collect`
- Produces: `collect`가 스레드 답글까지 돌려준다. 답글 매핑: `source_id = 메시지 id`, `channel_external_id = 부모 채널 id`, `thread_key = 스레드 id`, `kind = "reply"`, permalink의 가운데는 스레드 id. `CollectResult.scanned_threads` = 실제로 끝까지 읽었거나 404였던 스레드 id 집합.

스캔할 스레드: (a) `GET /guilds/{g}/threads/active` 중 `parent_id == 채널`이고 `type == 11`, (b) `GET /channels/{채널}/threads/archived/public`을 `archive_timestamp` 내림차순으로 넘기다가 `oldest`보다 이전이 나오면 멈춤, (c) `follow_threads`. 길드 활성 스레드 목록은 수집기 인스턴스에서 한 번만 받아 캐시한다. 스레드 메시지도 `after = snowflake_from_dt(oldest)`로 받고, `type` 21은 건너뛴다.

- [ ] **Step 1: Write the failing tests**

```python
def test_public_thread_replies_share_thread_key_with_starter_message():
    # 부모 메시지 id=M (thread={"id": M}), 스레드 M에 답글 2건
    # → 부모 kind="message", thread_key=M / 답글 kind="reply", thread_key=M, channel_external_id=부모 채널
def test_private_threads_are_never_requested():
    # 비공개 스레드(type 12) → 그 스레드로 가는 /channels/<id>/messages 요청이 없음
def test_archived_threads_scanned_until_older_than_oldest():
    # archive 시각이 oldest 이후 1개, 이전 1개 → 앞의 것만 읽음
def test_follow_threads_are_rescanned():
    # 목록에 없는 스레드 id를 follow_threads로 주면 읽고 scanned_threads에 포함
def test_deleted_thread_counts_as_scanned_forbidden_thread_is_skipped():
    # follow_threads=[삭제된 id, forbid한 id] → 예외 없음,
    # scanned_threads에 삭제된 id는 있고 forbid한 id는 없음
def test_active_thread_list_requested_once_per_collector():
    # 채널 2개 collect → /guilds/G1/threads/active 요청 1회
```

- [ ] **Step 2: Run** → 새 테스트 FAIL
- [ ] **Step 3: Implement** 위 규칙대로 스레드 수집. `DiscordNotFound`는 scanned에 넣고 건너뛰고, `DiscordForbidden`은 scanned에 넣지 않고 건너뛴다.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: Commit** `Collect public Discord threads`

---

### Task 4: 명령어와 수집 실행 연결

**Files:**
- Modify: `src/meeting/__main__.py`
- Create: `tests/test_discord_collection.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Consumes: `meeting.runner.run_collection(sessions, collector, *, now, rescan_days, initial_backfill_days, thread_followup_days)`, `meeting.channels.sync_channels`, `set_channel_enabled`, `meeting.messages.search_messages`, `meeting.digest.threads.load_threads`
- Produces: `python -m meeting sync-channels discord`, `python -m meeting collect discord`. `_collector("discord", settings)`가 `DiscordCollector.from_settings(settings)`을 돌려준다.

- [ ] **Step 1: Write the failing tests** (`tests/test_discord_collection.py`, DB 사용)

```python
def test_collect_saves_messages_and_threads_searchable_by_author(sessions):
    # FakeDiscord 채널 1개(켜짐) + 메시지 2 + 스레드 답글 1 → run_collection 뒤
    # search_messages 결과 3건, 작성자 이름은 Discord global_name
def test_deleted_message_and_deleted_thread_are_marked(sessions):
    # 1차 수집 뒤 메시지 1건과 스레드 하나를 지우고 2차 수집 → 해당 행 deleted=True
def test_manual_link_survives_recollection(sessions):
    # 1차 수집 → identities.person_id를 기존 인물로 지정 → global_name 바꿔 2차 수집
    # → person_id 유지, display_name은 새 이름
def test_intent_off_is_recorded_as_channel_error_other_channels_continue(sessions):
    # 채널 A는 빈 본문 3건, 채널 B는 정상 → A의 collection_state.last_error에 "Message Content Intent", B는 저장됨
def test_discord_thread_becomes_one_digest_thread(sessions):
    # load_threads가 부모 메시지와 답글을 thread_key 하나로 묶고 platform == "discord"
```

`tests/test_cli.py`에 `collect discord`가 `_run`을 Discord 수집기로 부르는 테스트를 1단계 Slack 테스트와 같은 방식(monkeypatch)으로 추가한다.

- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement** CLI의 `platform` 선택지에 `"discord"` 추가, `_collector` 분기.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS. 실패한 테스트가 수집기 쪽 문제를 드러내면 Task 2·3 코드를 고친다(실행기와 저장 코드는 고치지 않는 것이 원칙이며, 고쳐야 하면 장부에 사유를 남긴다).
- [ ] **Step 5: Commit** `Wire Discord collector into CLI and collection runner`

---

### Task 5: 계정 연결 화면과 운영 안내

**Files:**
- Modify: `src/meeting/identity.py`, `src/meeting/webapp/views.py`, `src/meeting/webapp/app.py`, `docs/setup.md`, `README.md`
- Create: `tests/test_identity_link.py`

**Interfaces:**
- Consumes: `meeting.auth.log_access`, `Role`
- Produces:
  - `@dataclass(frozen=True) class LinkCandidate: identity_id: int; platform: str; external_id: str; display_name: str | None; person_id: int | None; message_count: int`
  - `link_candidates(session) -> list[LinkCandidate]` — Discord 계정 전부 + 다른 플랫폼에서 `person_id`가 없는 계정. 연결 안 된 것 먼저, 그다음 메시지 수 많은 순.
  - `apply_identity_link(session, actor: tuple[int, Role], identity_id: int, *, expected_person_id: int | None, person_id: int | None) -> bool` — `actor`가 admin이 아니면 `PermissionError`. 현재 값이 `expected_person_id`와 다르면 바꾸지 않고 `False`(다른 관리자가 먼저 바꿈). 바꾸면 `log_access(actor[0], "link_identity", {"identity_id": …, "from": …, "to": …})` 후 `True`. `person_id=None`은 연결 해제.
  - `admin_view(session, admin, collector_factories: dict[str, Callable[[], Collector]])` — 플랫폼마다 "<플랫폼> 채널 목록 새로고침" 버튼. "미확인 사용자" 표 대신 "계정 연결" 절: 후보마다 선택 상자(옵션: "(연결 안 함)" + 기존 인물 `이름 (이메일)`), 바꾸면 `apply_identity_link`. 연결할 수 있는 사람은 `people`에 이미 있는 사람(Slack으로 수집되었거나 로그인한 사람)뿐이다.
  - `app.py`: 토큰이 설정된 플랫폼만 `collector_factories`에 넣는다.

- [ ] **Step 1: Write the failing tests** (`tests/test_identity_link.py`)

```python
def test_link_and_unlink_are_logged(sessions):
    # 연결 → identities.person_id == 인물, access_log에 link_identity 1건(from None, to 인물)
    # 해제(person_id=None) → None, 로그 2건
def test_stale_expected_value_is_not_applied(sessions):
    # 다른 관리자가 먼저 연결한 뒤 expected_person_id=None으로 다른 인물 연결 시도 → False, 값 그대로
def test_non_admin_cannot_link(sessions):
    # actor role viewer → PermissionError, 로그 없음
def test_candidates_unlinked_first_then_by_message_count(sessions):
    # 연결된 Discord 1, 미연결 Discord 2(메시지 5, 1), 미연결 Slack 1, 연결된 Slack 1
    # → 순서: 미연결(메시지 많은 순) … , 연결된 Discord; 연결된 Slack은 없음
def test_linked_discord_messages_appear_under_person_filter(sessions):
    # 연결 뒤 search_messages(person_id=인물)에 Slack과 Discord 메시지가 함께 나옴
```

- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement** `identity.py` 함수, `admin_view` 수정, `app.py` 수정.
- [ ] **Step 4: 문서**
  - `docs/setup.md`에 "11. Discord 준비" 추가: 개발자 포털에서 앱·봇 만들기, **Message Content Intent 켜기**, 초대 URL(`scope=bot`, `permissions=66560` = 채널 보기 1024 + 메시지 기록 읽기 65536), 서버 ID 복사(개발자 모드), `.env`의 `MEETING_DISCORD_BOT_TOKEN`·`MEETING_DISCORD_GUILD_ID`, `sync-channels discord` → 관리 화면에서 켜기 → `collect discord` (cron 예시는 Slack과 같은 시각), 수집 채널에 고정할 안내 문구, 포럼 채널은 아직 수집하지 않음.
  - "12. 계정 연결": 관리 화면 "계정 연결"에서 Discord 계정을 사람과 연결, 잘못 연결하면 "(연결 안 함)"으로 되돌림, 기록은 조회 기록에 남음.
  - `README.md` 현재 상태에 3단계 한 줄과 계획 링크.
- [ ] **Step 5: 브라우저 확인** (dev 모드, Playwright): 관리자로 "계정 연결"에서 Discord 계정을 연결하면 "조회"에서 그 사람으로 Discord 메시지가 나오는지, viewer 계정에는 "관리" 메뉴가 없는지.
- [ ] **Step 6: Run** `.venv/bin/pytest -q` → PASS
- [ ] **Step 7: Commit** `Add account linking screen and Discord setup guide`

---

## 알려진 한계 (계획 단계에서 정한 것)

- 포럼 채널(`type` 15)은 수집하지 않는다. 필요해지면 포럼 게시글(스레드)만 읽는 방식으로 추가한다.
- 서버 닉네임이 아니라 Discord 전역 표시 이름(`global_name`, 없으면 `username`)을 쓴다. REST 메시지에 서버 닉네임이 항상 오지 않기 때문이다.
- 계정 연결은 이미 `people`에 있는 사람(Slack 수집이나 로그인으로 등록된 사람)에게만 할 수 있다. 회사 Slack 계정이 없고 Discord만 쓰는 사람은 연결할 수 없고 Discord 이름으로만 표시된다.
