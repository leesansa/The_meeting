# 1단계: Slack 수집 + 권한 있는 조회 화면 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 지정한 Slack 공개 채널의 메시지를 MySQL에 증분 수집하고, 팀장·회의 담당자만 로그인해서 사람·기간·채널·키워드로 조회할 수 있게 한다.

**Architecture:** `src/meeting/` 아래 Python 패키지. 수집기(Slack)는 공통 `Message` 형식으로 변환하고, 수집 실행기(runner)가 인물 통합·저장·삭제 표시·커서 갱신을 맡는다. 조회와 권한 로직은 순수 함수로 두고 Streamlit 화면은 얇게 감싼다. 테스트는 실제 MySQL(ngram 검색 때문에 SQLite 대체 불가)에 대해 돈다.

**Tech Stack:** Python 3.11+, MySQL 8.4, SQLAlchemy 2, PyMySQL[rsa], Alembic, pydantic-settings, slack_sdk, Streamlit ≥ 1.42 (`st.login`), Authlib, pytest.

**Spec:** `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md` (7장 1단계 + 5.1~5.3, 5.5, 5.5.1, 6장)

## Global Constraints

- 문자셋: 서버, DB, 접속 문자열 모두 `utf8mb4`. DB collation `utf8mb4_0900_ai_ci`. 접속 문자열 형식 `mysql+pymysql://user:pw@host/meeting?charset=utf8mb4`.
- 전문 검색: `FULLTEXT ... WITH PARSER ngram`, `ngram_token_size=2`.
- 시간: DB에는 UTC(`DATETIME(6)`, naive UTC)로 저장, 화면 표시와 날짜 필터는 `Asia/Seoul`.
- 중복 방지: `(platform, source_id)` 유니크 + `INSERT ... ON DUPLICATE KEY UPDATE`.
- 수집 범위: DM, 그룹 DM, 비공개 채널은 수집하지 않는다. 관리자가 켠(`enabled=TRUE`) 공개 채널만 수집한다. 새로 발견된 채널의 기본값은 `enabled=FALSE`.
- 재수집 창: 최근 7일(`rescan_days=7`)은 매번 다시 훑어 수정·삭제를 반영한다.
- 권한: `none` / `viewer` / `admin`. 조회 화면은 viewer 이상, 관리 화면은 admin만. 첫 관리자는 `ADMIN_EMAILS` 설정으로 지정.
- 조회·내려받기는 모두 `access_log`에 남긴다.
- 비밀값(토큰, DB 비밀번호)은 `.env` / `.streamlit/secrets.toml`에만 두고 커밋하지 않는다 (`.gitignore`에 추가).
- 비목표(이 단계에서 하지 않음): Discord·Notion 수집, 주간 자료, LLM, 스케줄러, Docker 배포, 실패 알림, 보관 기간 삭제. 2~5단계 계획에서 다룬다.

## Review Focus

1. **접속 문자셋이 utf8mb4가 아닌 경우**: 설계 검증 때 실제로 한글이 깨져 저장되고 검색·조회가 틀렸다. `make_engine`은 charset이 없으면 `utf8mb4`를 붙이고, 다른 값이면 거부해야 한다. → Task 1 테스트
2. **한 글자 검색어** ("돈", "왜"): `ngram_token_size=2`라서 전문 검색으로는 아무것도 안 나온다. 사용자는 그 글자가 든 메시지가 나오길 기대한다 → LIKE로 대체. → Task 3 테스트
3. **날짜 경계 (KST)**: "12/20까지" 검색하면 한국 시간 12/20 23:59 메시지가 포함되고, 12/21 00:00(KST) 메시지는 빠져야 한다. UTC로 잘못 자르면 9시간치가 어긋난다. → Task 3 테스트
4. **채널 하나가 실패하는 경우** (봇이 채널에서 빠짐 `not_in_channel`, 일시 오류): 나머지 채널 수집은 계속되고, 실패 이유가 `collection_state.last_error`에 남아야 한다. → Task 5 테스트
5. **권한 없는 로그인**: `people`에 없는 이메일이나 role `none`은 조회 화면을 볼 수 없고, viewer는 관리 화면에 들어갈 수 없다. 개발용 로그인 우회(`dev_login_email`)는 `env=prod`에서 무시된다. → Task 6 테스트

---

## 파일 구조

```
pyproject.toml
docker-compose.yml               # 개발·테스트용 mysql:8.4
.env.example
.gitignore
alembic.ini
src/meeting/
  __init__.py
  __main__.py                    # CLI: python -m meeting {migrate,sync-channels,collect} slack
  config.py                      # Settings
  db/
    engine.py                    # make_engine, session_factory
    tables.py                    # SQLAlchemy 테이블 정의
    migrations/                  # Alembic (env.py, versions/0001_initial.py)
  domain.py                      # Message, ChannelInfo, UserProfile, CollectResult, Platform
  identity.py                    # ensure_identity
  channels.py                    # sync_channels, set_channel_enabled, enabled_channels
  messages.py                    # upsert_messages, mark_missing_deleted, search_messages
  collectors/
    base.py                      # Collector Protocol
    slack.py                     # SlackCollector
  runner.py                      # run_collection
  auth.py                        # Role, resolve_role, login_email, can_view, set_role, log_access
  webapp/
    app.py                       # Streamlit 진입점 (로그인 게이트 + 화면 전환)
    views.py                     # search_view, admin_view
tests/
  conftest.py                    # 테스트 DB 생성·마이그레이션·세션 fixture
  fixtures/slack/*.json          # Slack API 응답 예시
  test_engine.py test_identity.py test_channels.py test_messages.py
  test_slack_collector.py test_runner.py test_auth.py
```

설계 5.1의 `fetch_since/to_message` 두 메서드 대신, 수집기가 바로 `Message`를 돌려주는 `collect()` 하나로 합쳤다 (설계상 [제안] 항목, 동작은 같음).

---

### Task 1: 프로젝트 뼈대, 설정, DB 연결, 스키마

**Files:**
- Create: `pyproject.toml`, `docker-compose.yml`, `.env.example`, `.gitignore`, `alembic.ini`, `src/meeting/__init__.py`, `src/meeting/config.py`, `src/meeting/db/engine.py`, `src/meeting/db/tables.py`, `src/meeting/db/migrations/env.py`, `src/meeting/db/migrations/versions/0001_initial.py`, `src/meeting/__main__.py`
- Test: `tests/conftest.py`, `tests/test_engine.py`

**Interfaces:**
- Produces:
  - `Settings` (pydantic-settings, `env_prefix="MEETING_"`, `.env` 읽음): `database_url: str`, `slack_bot_token: str = ""`, `slack_workspace_domain: str = ""` (예: `acme` → `acme.slack.com`), `admin_emails: frozenset[str] = frozenset()` (환경변수는 JSON 배열), `env: Literal["dev","prod"] = "prod"`, `dev_login_email: str | None = None`, `rescan_days: int = 7`, `initial_backfill_days: int = 30`, `thread_followup_days: int = 30`
  - `get_settings() -> Settings` (lru_cache)
  - `make_engine(url: str) -> Engine`, `session_factory(engine: Engine) -> sessionmaker[Session]`
  - `tables.py`: 설계 5.3의 `people`(role 포함), `identities`, `channels`, `messages`, `collection_state`, `access_log`. `digests`는 2단계에서 추가.
  - CLI: `python -m meeting migrate` → `alembic upgrade head`
  - 테스트 fixture: `engine`(세션 범위, 테스트용 DB `meeting_test`를 새로 만들고 마이그레이션), `session`(테스트마다 모든 테이블 TRUNCATE 후 제공). 접속 정보는 `MEETING_TEST_DATABASE_URL`(기본 `mysql+pymysql://root:root@127.0.0.1:3306/meeting_test?charset=utf8mb4`).

- [ ] **Step 1: 개발용 MySQL 준비**

`docker-compose.yml`: `mysql:8.4`, 비밀번호 `root`, 포트 3306, `command: --character-set-server=utf8mb4 --collation-server=utf8mb4_0900_ai_ci --ngram-token-size=2`.
`pyproject.toml`: src 레이아웃, 의존성 `sqlalchemy>=2`, `pymysql[rsa]` (MySQL 8.4 기본 인증 caching_sha2_password에 필요), `alembic`, `pydantic-settings`, `slack_sdk`, `streamlit>=1.42`, `Authlib`, 개발 의존성 `pytest`.
`.gitignore`: `.env`, `.streamlit/secrets.toml`, `__pycache__/`, `.venv/`.

Run: `docker compose up -d mysql && pip install -e '.[dev]'`
Expected: `docker compose ps`에 mysql이 healthy/running.

- [ ] **Step 2: 실패하는 테스트 작성** (`tests/test_engine.py`)

```python
def test_make_engine_adds_utf8mb4_when_missing():
    e = make_engine("mysql+pymysql://u:p@h/db")
    assert e.url.query["charset"] == "utf8mb4"

def test_make_engine_rejects_other_charset():
    with pytest.raises(ValueError, match="utf8mb4"):
        make_engine("mysql+pymysql://u:p@h/db?charset=latin1")

def test_korean_and_emoji_round_trip(session):
    session.execute(insert(people).values(email="kim@x.com", name="김민수 🚀"))
    assert session.scalar(select(people.c.name)) == "김민수 🚀"

def test_messages_has_ngram_fulltext(engine):
    ddl = engine.connect().exec_driver_sql("SHOW CREATE TABLE messages").one()[1]
    assert "WITH PARSER `ngram`" in ddl and "utf8mb4" in ddl
```

- [ ] **Step 3: 실패 확인**

Run: `pytest tests/test_engine.py -v`
Expected: FAIL (ImportError: `make_engine` 없음)

- [ ] **Step 4: 구현**

`make_engine`: `sqlalchemy.engine.make_url`로 파싱. charset이 없으면 `utf8mb4` 추가, 다르면 `ValueError("charset must be utf8mb4")`. `pool_pre_ping=True`.
`0001_initial.py`: 설계 5.3 DDL 그대로(FULLTEXT ngram은 `op.execute`로 생성). `conftest.py`는 테스트 DB를 `DROP/CREATE DATABASE ... CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci` 후 `alembic upgrade head`.

- [ ] **Step 5: 통과 확인**

Run: `pytest tests/test_engine.py -v`
Expected: 4 passed

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml docker-compose.yml .env.example .gitignore alembic.ini src tests
git commit -m "Add project skeleton, settings, MySQL schema"
```

---

### Task 2: 공통 형식, 인물 통합, 채널 관리

**Files:**
- Create: `src/meeting/domain.py`, `src/meeting/identity.py`, `src/meeting/channels.py`
- Test: `tests/test_identity.py`, `tests/test_channels.py`

**Interfaces:**
- Consumes: Task 1 `tables`, `session` fixture
- Produces:
  ```python
  Platform = Literal["slack", "discord", "notion"]

  @dataclass(frozen=True)
  class Message:
      platform: Platform
      source_id: str              # Slack: f"{channel_id}:{ts}"
      channel_external_id: str
      author_external_id: str
      thread_key: str | None      # Slack: thread_ts 또는 자기 ts
      kind: Literal["message", "reply", "comment", "page_edit"]
      body: str
      permalink: str
      raw: dict
      created_at: datetime        # tz-aware UTC
      edited_at: datetime | None

  @dataclass(frozen=True)
  class ChannelInfo:  external_id: str; name: str
  @dataclass(frozen=True)
  class UserProfile:  external_id: str; display_name: str; email: str | None
  @dataclass(frozen=True)
  class CollectResult: messages: list[Message]; scanned_threads: set[str]
  ```
  - `ensure_identity(session, platform: Platform, profile: UserProfile) -> int` — identity id 반환. 이메일이 있으면 소문자로 `people`과 연결하고, 없는 사람이면 `people`을 새로 만든다(`role='none'`). 이메일이 없으면 `person_id=NULL`(미확인 사용자). 이미 있으면 `display_name`만 갱신.
  - `sync_channels(session, platform: Platform, infos: list[ChannelInfo]) -> None` — 이름 갱신, 새 채널은 `enabled=False`.
  - `set_channel_enabled(session, channel_id: int, enabled: bool) -> None`
  - `enabled_channels(session, platform: Platform) -> list[tuple[int, str]]` — `(channel_id, external_id)`

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_identity_links_to_person_by_email_case_insensitive(session):
    a = ensure_identity(session, "slack", UserProfile("U1", "민수", "Kim@X.com"))
    session.execute(insert(people).values(email="lee@x.com", name="이지은"))
    b = ensure_identity(session, "slack", UserProfile("U1", "김민수", "kim@x.com"))
    assert a == b
    row = session.execute(select(people.c.email, people.c.role)).first()
    assert row == ("kim@x.com", "none")

def test_identity_without_email_is_unlinked(session):
    i = ensure_identity(session, "slack", UserProfile("U9", "guest", None))
    assert session.scalar(select(identities.c.person_id).where(identities.c.id == i)) is None

def test_new_channels_start_disabled_and_names_update(session):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    assert enabled_channels(session, "slack") == []
    cid = session.scalar(select(channels.c.id))
    set_channel_enabled(session, cid, True)
    sync_channels(session, "slack", [ChannelInfo("C1", "dev-renamed")])
    assert enabled_channels(session, "slack") == [(cid, "C1")]
    assert session.scalar(select(channels.c.name)) == "dev-renamed"
```

- [ ] **Step 2: 실패 확인** — Run: `pytest tests/test_identity.py tests/test_channels.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — upsert는 `sqlalchemy.dialects.mysql.insert(...).on_duplicate_key_update(...)`.
- [ ] **Step 4: 통과 확인** — Run: 위와 같음 / Expected: 3 passed
- [ ] **Step 5: Commit** — `git add src/meeting/domain.py src/meeting/identity.py src/meeting/channels.py tests/test_identity.py tests/test_channels.py && git commit -m "Add domain types, identity linking, channel settings"`

---

### Task 3: 메시지 저장과 검색

**Files:**
- Create: `src/meeting/messages.py`
- Test: `tests/test_messages.py`

**Interfaces:**
- Consumes: Task 2 `Message`, `ensure_identity`, `sync_channels`
- Produces:
  - `upsert_messages(session, channel_id: int, rows: list[tuple[Message, int]]) -> int` — `(message, identity_id)` 목록을 저장. 이미 있으면 `body, edited_at, raw, permalink`를 갱신하고 `deleted=FALSE`로 되돌린다. 저장한 건수 반환.
  - `mark_missing_deleted(session, channel_id: int, since: datetime, seen_source_ids: set[str], scanned_threads: set[str]) -> int` — `created_at >= since`인 메시지 중 `seen_source_ids`에 없는 것을 `deleted=TRUE`로 표시. 대상: `kind='message'` 전부 + `kind='reply'`이면서 `thread_key in scanned_threads`인 것. 표시한 건수 반환.
  - `recent_thread_keys(session, channel_id: int, since: datetime) -> list[str]` — `since` 이후 생성된 메시지 중 답글이 달린 스레드의 `thread_key` (`kind='reply'`가 하나라도 있는 thread_key).
  - ```python
    @dataclass(frozen=True)
    class MessageRow:
        id: int; created_at_kst: datetime; platform: str; channel_name: str
        author_name: str          # people.name, 미연결이면 identities.display_name
        body: str; permalink: str

    def search_messages(session, *, person_id: int | None = None,
                        start: date | None = None, end: date | None = None,
                        channel_ids: list[int] | None = None,
                        platforms: list[str] | None = None,
                        keyword: str | None = None, limit: int = 500) -> list[MessageRow]
    ```
    최신순. `deleted=TRUE` 제외. `start`/`end`는 KST 날짜로, `[start 00:00 KST, end+1일 00:00 KST)`를 UTC로 바꿔 비교.

**키워드 규칙** (구현자가 정할 수 없는 부분):
공백으로 나눈 뒤 각 단어에서 `+ - < > ( ) ~ * " @` 문자를 지운다. 2글자 이상인 단어는 `MATCH(body) AGAINST(:q IN BOOLEAN MODE)`에 `+"단어"` 형태로 AND 결합하고, 1글자 단어는 `body LIKE '%단어%'`(바인드 파라미터, `%`·`_` 이스케이프)로 AND 결합한다. 정리 후 남은 단어가 없으면 키워드 조건 없음.

- [ ] **Step 1: 실패하는 테스트 작성** — 테스트 안에서 `make_msg(source_id, body, created_at, kind="message", thread_key=None)` 헬퍼로 데이터를 만든다.

```python
def test_upsert_updates_edited_body_without_duplicate(session, slack_channel, kim):
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "배포는 화요일"), kim)])
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "배포는 수요일"), kim)])
    rows = search_messages(session)
    assert [r.body for r in rows] == ["배포는 수요일"]

def test_korean_keyword_search(session, seeded):  # seeded: "결제 모듈 배포", "디자인 시안 검토", "결제는 대기 중"
    assert {r.body for r in search_messages(session, keyword="결제")} == {"결제 모듈 배포", "결제는 대기 중"}
    assert [r.body for r in search_messages(session, keyword="결제 배포")] == ["결제 모듈 배포"]

def test_single_character_keyword_falls_back_to_like(session, slack_channel, kim):
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "돈 문제 정리"), kim)])
    assert len(search_messages(session, keyword="돈")) == 1

def test_operator_only_keyword_means_no_filter(session, seeded):
    assert len(search_messages(session, keyword='+-"*')) == 3

def test_date_range_uses_kst_boundaries(session, slack_channel, kim):
    kst = ZoneInfo("Asia/Seoul")
    upsert_messages(session, slack_channel, [
        (make_msg("C1:a", "포함", datetime(2026,12,20,23,59, tzinfo=kst)), kim),
        (make_msg("C1:b", "제외", datetime(2026,12,21,0,0, tzinfo=kst)), kim)])
    rows = search_messages(session, start=date(2026,12,20), end=date(2026,12,20))
    assert [r.body for r in rows] == ["포함"]
    assert rows[0].created_at_kst.hour == 23

def test_filter_by_person_and_deleted_excluded(session, slack_channel, kim, lee):
    t = datetime(2026,12,18, tzinfo=UTC)
    upsert_messages(session, slack_channel, [(make_msg("C1:1","a",t), kim), (make_msg("C1:2","b",t), lee)])
    mark_missing_deleted(session, slack_channel, t, {"C1:2"}, set())
    assert search_messages(session, person_id=person_of(kim)) == []
    assert [r.body for r in search_messages(session)] == ["b"]

def test_reply_only_deleted_when_its_thread_was_scanned(session, slack_channel, kim):
    t = datetime(2026,12,18, tzinfo=UTC)
    upsert_messages(session, slack_channel, [
        (make_msg("C1:r1", "답1", t, kind="reply", thread_key="T1"), kim),
        (make_msg("C1:r2", "답2", t, kind="reply", thread_key="T2"), kim)])
    assert mark_missing_deleted(session, slack_channel, t, set(), {"T1"}) == 1
    assert [r.body for r in search_messages(session)] == ["답2"]
```

- [ ] **Step 2: 실패 확인** — Run: `pytest tests/test_messages.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 Interfaces와 키워드 규칙대로. tz-aware `created_at`은 UTC naive로 바꿔 저장.
- [ ] **Step 4: 통과 확인** — Run: `pytest tests/test_messages.py -v` / Expected: 7 passed
- [ ] **Step 5: Commit** — `git add src/meeting/messages.py tests/test_messages.py && git commit -m "Add message upsert, deletion marking, Korean search"`

---

### Task 4: Slack 수집기

**Files:**
- Create: `src/meeting/collectors/base.py`, `src/meeting/collectors/slack.py`, `tests/fixtures/slack/history.json`, `tests/fixtures/slack/replies_T1.json`, `tests/fixtures/slack/users.json`, `tests/fixtures/slack/conversations_list.json`
- Test: `tests/test_slack_collector.py`

**Interfaces:**
- Consumes: Task 2 `Message`, `ChannelInfo`, `UserProfile`, `CollectResult`
- Produces:
  ```python
  class Collector(Protocol):
      platform: Platform
      def list_channels(self) -> list[ChannelInfo]: ...
      def collect(self, channel_external_id: str, oldest: datetime,
                  follow_threads: Sequence[str]) -> CollectResult: ...
      def user_profile(self, external_id: str) -> UserProfile: ...

  class SlackCollector:  # implements Collector
      def __init__(self, client: slack_sdk.WebClient, workspace_domain: str): ...
  ```
  - `SlackCollector.from_settings(s: Settings) -> SlackCollector` — `WebClient(token=s.slack_bot_token)`에 `RateLimitErrorRetryHandler(max_retry_count=5)` 추가.

**규칙:**
- `list_channels`: `conversations.list(types="public_channel", exclude_archived=True)`. cursor로 모든 페이지를 읽는다. 비공개 채널·DM은 요청하지 않는다.
- `collect`: `conversations.history(channel, oldest=<oldest 유닉스 ts>)`의 모든 페이지를 읽는다. `reply_count > 0`인 부모와 `follow_threads`의 ts마다 `conversations.replies(channel, ts)`의 모든 페이지를 읽는다(부모 자신은 replies 결과에서 빼고, `oldest`보다 오래된 답글도 뺀다). 읽은 스레드 ts는 모두 `scanned_threads`에 넣는다.
- 남기는 메시지: `subtype`이 없거나 `thread_broadcast`, `file_share`인 것. `bot_id`가 있거나 그 밖의 subtype(join, leave, topic 등)은 버린다.
- 변환: `source_id=f"{channel}:{ts}"`, `thread_key = msg.get("thread_ts") or ts`, `kind = "reply" if thread_ts and thread_ts != ts else "message"`, `created_at`=ts의 UTC 시각, `edited_at`=`edited.ts`.
- 본문의 `<@U123>`는 `user_profile`로 찾은 `@표시이름`으로 바꾼다(실행 중 캐시).
- permalink: `https://{workspace_domain}.slack.com/archives/{channel}/p{ts에서 '.' 제거}`, 답글이면 `?thread_ts={thread_ts}&cid={channel}`를 붙인다.
- `user_profile`: `users.info` → `display_name`(비어 있으면 `real_name`), `profile.email`(없으면 None). 인스턴스 안에서 캐시.

- [ ] **Step 1: 실패하는 테스트 작성** — `FakeSlackClient`가 메서드 이름과 인자(`cursor`, `ts`)로 fixture JSON을 돌려준다. `history.json`은 두 페이지(`response_metadata.next_cursor`)이고, 일반 메시지, 수정된 메시지, `channel_join`, 봇 메시지, 답글 2개가 달린 부모(T1), `<@U2>` 멘션을 포함한다.

```python
def test_collect_reads_all_pages_and_threads(collector):
    r = collector.collect("C1", datetime(2026,12,1,tzinfo=UTC), follow_threads=[])
    kinds = sorted(m.kind for m in r.messages)
    assert kinds == ["message", "message", "message", "message", "reply", "reply"]
    assert r.scanned_threads == {"1765000000.000100"}

def test_collect_skips_join_and_bot_messages(collector):
    bodies = [m.body for m in collector.collect("C1", OLDEST, []).messages]
    assert not any("has joined" in b for b in bodies)
    assert "배포 봇 알림" not in bodies

def test_message_fields(collector):
    m = next(m for m in collector.collect("C1", OLDEST, []).messages if m.kind == "reply")
    assert m.source_id.startswith("C1:")
    assert m.thread_key == "1765000000.000100"
    assert m.permalink == "https://acme.slack.com/archives/C1/p1765000100000200?thread_ts=1765000000.000100&cid=C1"
    assert m.created_at.tzinfo is not None

def test_edited_and_mentions(collector):
    msgs = {m.source_id: m for m in collector.collect("C1", OLDEST, []).messages}
    assert msgs["C1:1765000200.000300"].edited_at is not None
    assert "@이지은" in msgs["C1:1765000300.000400"].body

def test_follow_threads_fetches_old_thread_replies(collector):
    r = collector.collect("C1", OLDEST, follow_threads=["1764000000.000900"])
    assert "1764000000.000900" in r.scanned_threads

def test_list_channels_public_only(collector, fake_client):
    assert [c.name for c in collector.list_channels()] == ["dev", "general"]
    assert fake_client.calls["conversations_list"][0]["types"] == "public_channel"
```

- [ ] **Step 2: 실패 확인** — Run: `pytest tests/test_slack_collector.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 규칙대로.
- [ ] **Step 4: 통과 확인** — Run: `pytest tests/test_slack_collector.py -v` / Expected: 6 passed
- [ ] **Step 5: Commit** — `git add src/meeting/collectors tests/fixtures tests/test_slack_collector.py && git commit -m "Add Slack collector"`

---

### Task 5: 수집 실행기와 CLI

**Files:**
- Create: `src/meeting/runner.py`
- Modify: `src/meeting/__main__.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: Task 2 `ensure_identity`, `enabled_channels`, `sync_channels`; Task 3 `upsert_messages`, `mark_missing_deleted`, `recent_thread_keys`; Task 4 `Collector`
- Produces:
  ```python
  @dataclass
  class ChannelReport: channel_id: int; saved: int = 0; deleted: int = 0; error: str | None = None

  def run_collection(sessions: sessionmaker, collector: Collector, *, now: datetime,
                     rescan_days: int, initial_backfill_days: int,
                     thread_followup_days: int) -> list[ChannelReport]
  ```
  - CLI: `python -m meeting sync-channels slack` (→ `sync_channels`), `python -m meeting collect slack` (→ `run_collection`, 채널별 결과 출력, 오류가 하나라도 있으면 종료 코드 1).

**규칙 (채널마다 별도 트랜잭션):**
1. `cursor = collection_state.cursor_value` (지금까지 본 가장 늦은 `created_at`, ISO 문자열).
2. `oldest = min(cursor, now - rescan_days)`; 커서가 없으면 `now - initial_backfill_days`.
3. `follow = recent_thread_keys(channel_id, now - thread_followup_days)`.
4. `collector.collect(...)` → 작성자마다 `ensure_identity(collector.user_profile(...))` → `upsert_messages` → `mark_missing_deleted(since=oldest, seen=..., scanned_threads=...)`.
5. `collection_state`에 새 커서, `last_run_at=now`, `last_error=NULL` 저장 후 커밋.
6. 예외가 나면 그 채널만 롤백하고, 새 트랜잭션으로 `last_error=f"{type(e).__name__}: {e}"`와 `last_run_at`을 저장한 뒤 다음 채널로 넘어간다. 커서는 그대로 둔다.

- [ ] **Step 1: 실패하는 테스트 작성** — `FakeCollector`는 채널별로 `CollectResult`를 미리 정해 두거나 예외를 던진다.

```python
def test_first_run_backfills_and_sets_cursor(sessions, two_enabled_channels):
    fake = FakeCollector({"C1": result_with(["C1:1", "C1:2"])})
    reports = run_collection(sessions, fake, now=NOW, rescan_days=7, initial_backfill_days=30, thread_followup_days=30)
    assert fake.calls["C1"]["oldest"] == NOW - timedelta(days=30)
    assert reports[0].saved == 2
    assert cursor_of(sessions, "C1") is not None

def test_second_run_rescans_last_7_days_and_marks_deleted(sessions, two_enabled_channels):
    run_collection(sessions, FakeCollector({"C1": result_with(["C1:1","C1:2"])}), now=NOW, ...)
    fake = FakeCollector({"C1": result_with(["C1:1"])})
    r = run_collection(sessions, fake, now=NOW + timedelta(days=1), ...)
    assert fake.calls["C1"]["oldest"] == NOW + timedelta(days=1) - timedelta(days=7)
    assert r[0].deleted == 1

def test_one_channel_failure_does_not_stop_others(sessions, two_enabled_channels):
    fake = FakeCollector({"C1": SlackApiError("not_in_channel", {"error": "not_in_channel"}),
                          "C2": result_with(["C2:1"])})
    reports = {r.channel_id: r for r in run_collection(sessions, fake, now=NOW, ...)}
    assert "not_in_channel" in reports[id_of("C1")].error
    assert reports[id_of("C2")].saved == 1
    assert "not_in_channel" in last_error_of(sessions, "C1")

def test_disabled_channels_are_not_collected(sessions, one_disabled_channel):
    fake = FakeCollector({})
    assert run_collection(sessions, fake, now=NOW, ...) == []
    assert fake.calls == {}
```

- [ ] **Step 2: 실패 확인** — Run: `pytest tests/test_runner.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 규칙대로. CLI는 `argparse`.
- [ ] **Step 4: 통과 확인** — Run: `pytest tests/test_runner.py -v` / Expected: 4 passed
- [ ] **Step 5: Commit** — `git add src/meeting/runner.py src/meeting/__main__.py tests/test_runner.py && git commit -m "Add collection runner and CLI"`

---

### Task 6: 로그인, 권한, 조회 기록

**Files:**
- Create: `src/meeting/auth.py`
- Test: `tests/test_auth.py`

**Interfaces:**
- Consumes: Task 1 `Settings`, `tables`
- Produces:
  ```python
  class Role(StrEnum): NONE = "none"; VIEWER = "viewer"; ADMIN = "admin"
  Page = Literal["search", "admin"]

  def login_email(oidc_email: str | None, settings: Settings) -> str | None
      # env == "dev" 이고 dev_login_email이 있으면 그 값, 아니면 oidc_email. 결과는 소문자.
  def resolve_role(session, email: str | None, admin_emails: frozenset[str]) -> tuple[int | None, Role]
      # (person_id, role). admin_emails(대소문자 무시)에 있으면 ADMIN이며, people 행이 없으면 만든다.
      # people에 없거나 is_active=FALSE면 (None 또는 id, NONE).
  def can_view(role: Role, page: Page) -> bool
      # search: VIEWER, ADMIN / admin: ADMIN
  def set_role(session, actor: tuple[int, Role], target_person_id: int, role: Role) -> None
      # actor가 ADMIN이 아니면 PermissionError. access_log에 action="set_role" 기록.
  def log_access(session, person_id: int, action: str, params: dict) -> None
  ```

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_unknown_email_has_no_access(session):
    assert resolve_role(session, "nobody@x.com", frozenset())[1] is Role.NONE
    assert resolve_role(session, None, frozenset())[1] is Role.NONE

def test_admin_bootstrap_from_settings_case_insensitive(session):
    pid, role = resolve_role(session, "boss@x.com", frozenset({"Boss@X.com"}))
    assert role is Role.ADMIN and pid is not None

def test_page_permissions():
    assert not can_view(Role.NONE, "search")
    assert can_view(Role.VIEWER, "search") and not can_view(Role.VIEWER, "admin")
    assert can_view(Role.ADMIN, "admin")

def test_dev_login_ignored_in_prod():
    s = Settings(database_url="x", env="prod", dev_login_email="dev@x.com")
    assert login_email("Real@X.com", s) == "real@x.com"
    assert login_email(None, s.model_copy(update={"env": "dev"})) == "dev@x.com"

def test_only_admin_can_set_role_and_it_is_logged(session, kim_viewer, boss_admin):
    with pytest.raises(PermissionError):
        set_role(session, kim_viewer, boss_admin[0], Role.NONE)
    set_role(session, boss_admin, kim_viewer[0], Role.NONE)
    assert resolve_role(session, "kim@x.com", frozenset())[1] is Role.NONE
    assert session.scalar(select(access_log.c.action)) == "set_role"

def test_inactive_person_has_no_access(session, kim_viewer):
    session.execute(update(people).values(is_active=False))
    assert resolve_role(session, "kim@x.com", frozenset())[1] is Role.NONE
```

- [ ] **Step 2: 실패 확인** — Run: `pytest tests/test_auth.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 Interfaces대로.
- [ ] **Step 4: 통과 확인** — Run: `pytest tests/test_auth.py -v` / Expected: 6 passed
- [ ] **Step 5: Commit** — `git add src/meeting/auth.py tests/test_auth.py && git commit -m "Add roles, login resolution, access log"`

---

### Task 7: Streamlit 조회·관리 화면과 실행 안내

**Files:**
- Create: `src/meeting/webapp/app.py`, `src/meeting/webapp/views.py`, `.streamlit/secrets.toml.example`, `docs/setup.md`
- Modify: `README.md`
- Test: `tests/test_webapp.py`

**Interfaces:**
- Consumes: Task 3 `search_messages`, `MessageRow`; Task 2 `set_channel_enabled`, `sync_channels`; Task 6 전부; Task 4 `SlackCollector.from_settings`
- Produces:
  - `app.py` 흐름: `st.user.is_logged_in`이 아니고 dev 우회도 없으면 "Slack으로 로그인" 버튼(`st.login("slack")`)만 보인다 → `login_email` → `resolve_role` → `can_view(role, "search")`가 거짓이면 "권한이 없습니다. 관리자에게 문의하세요."와 로그아웃 버튼만 보인다 → 사이드바에서 "조회"(viewer 이상)와 "관리"(admin만)를 고른다.
  - `search_view(session, viewer: tuple[int, Role]) -> None`: 필터는 사람(people 목록), 기간(기본 최근 7일, KST), 플랫폼, 채널, 키워드. 결과 표에는 시각(KST) · 플랫폼 · 채널 · 작성자 · 본문 · [원문] 링크를 보여준다. 검색을 누르면 `log_access(action="search", params=필터)`를 남긴다. CSV 내려받기(`st.download_button`, UTF-8 BOM으로 엑셀에서 한글이 안 깨지게)는 누를 때 `log_access(action="export_csv")`를 남긴다.
  - `admin_view(session, admin: tuple[int, Role]) -> None`: ① "Slack 채널 목록 새로고침"(→ `sync_channels`) ② 채널별 수집 켜기/끄기 체크박스 + 마지막 수집 시각·오류 ③ 사람별 권한 선택(→ `set_role`) ④ 미확인 사용자(`person_id IS NULL`) 목록 ⑤ 최근 조회 기록 100건.
  - `views.py`의 데이터 준비는 순수 함수로 분리한다: `rows_to_csv(rows: list[MessageRow]) -> bytes`.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_csv_has_bom_and_korean_header():
    data = rows_to_csv([MessageRow(1, datetime(2026,12,20,9,0), "slack", "dev", "김민수", "결제, 배포", "https://...")])
    assert data.startswith("\ufeff".encode())
    text = data.decode("utf-8-sig")
    assert text.splitlines()[0] == "시각,플랫폼,채널,작성자,본문,원문"
    assert '"결제, 배포"' in text
```

- [ ] **Step 2: 실패 확인** — Run: `pytest tests/test_webapp.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 화면은 위 흐름대로. `secrets.toml.example`에는 Slack OIDC 설정을 넣는다:

```toml
[auth]
redirect_uri = "https://meeting.internal.example/oauth2callback"
cookie_secret = "<임의의 긴 문자열>"
[auth.slack]
client_id = "<Slack 앱 Client ID>"
client_secret = "<Slack 앱 Client Secret>"
server_metadata_url = "https://slack.com/.well-known/openid-configuration"
```

`docs/setup.md`에 운영자 준비 절차를 쓴다: Slack 앱 만들기, 봇 권한(`channels:read`, `channels:history`, `users:read`, `users:read.email`), "Sign in with Slack" 리디렉션 URL 등록, 봇을 수집할 채널에 초대, 수집 채널에 "이 채널은 회의 자료용으로 수집됩니다" 안내 고정, `.env` 작성(`MEETING_ADMIN_EMAILS='["관리자@회사"]'`), `python -m meeting migrate` → `sync-channels slack` → 관리 화면에서 채널 켜기 → `collect slack`.

- [ ] **Step 4: 통과 확인** — Run: `pytest tests/test_webapp.py -v` / Expected: 1 passed

- [ ] **Step 5: 화면 직접 확인 (dev 모드)**

Run: `MEETING_ENV=dev MEETING_DEV_LOGIN_EMAIL=boss@x.com MEETING_ADMIN_EMAILS='["boss@x.com"]' streamlit run src/meeting/webapp/app.py --server.headless true`
Playwright로 `http://localhost:8501`을 열어 확인한다:
- 관리 화면이 보인다.
- 테스트 데이터("결제 모듈 배포")를 넣고 조회 화면에서 "결제"를 검색하면 그 행과 [원문] 링크가 보인다.
- `MEETING_DEV_LOGIN_EMAIL=nobody@x.com`으로 다시 띄우면 "권한이 없습니다"만 보인다.

- [ ] **Step 6: 전체 테스트**

Run: `pytest -v`
Expected: 모두 통과 (31 passed)

- [ ] **Step 7: Commit**

```bash
git add src/meeting/webapp .streamlit/secrets.toml.example docs/setup.md README.md tests/test_webapp.py
git commit -m "Add Streamlit lookup and admin screens with Slack login"
```

---

## 1단계 완료 기준 (설계 7장)

권한 있는 사람만 로그인해서 Slack 채널 1개의 메시지를 사람별로 조회할 수 있음. 실제 Slack 워크스페이스로 하는 확인은 `docs/setup.md` 절차대로 운영자가 진행한다 (Slack 앱 토큰과 OIDC 설정이 필요).
