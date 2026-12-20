# 4단계: Notion 수집 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 관리자가 켠 Notion 페이지·데이터베이스(와 그 아래 페이지)에서 **댓글**과 **페이지 생성·수정 기록**을 매일 수집해, 작성자를 이메일로 사내 인물과 자동 연결하고 조회 화면과 주간 자료에 함께 나오게 한다.

**Architecture:** `NotionCollector`가 1단계의 `Collector` 프로토콜을 구현한다. "채널"은 연동(integration)에 공유된 Notion 개체 중 **가장 위에 있는 것**(부모가 워크스페이스이거나 연동이 볼 수 없는 페이지·데이터베이스)이고, 그 아래의 모든 페이지가 그 채널 범위다. 수집은 검색 API를 "최근 수정 순"으로 받아 `oldest` 이전이 나오면 멈추고, 각 페이지의 조상을 따라 올라가 어느 채널에 속하는지 정한다. 수집 실행기·저장·주간 자료는 그대로 쓰고, `recent_thread_keys`만 댓글을 포함하도록 넓힌다. DB 스키마 변경은 없다(`kind`에 `comment`, `page_edit`가 이미 있음).

**Tech Stack:** Python 3.13, notion-client 3.1(기본 API 버전 `2025-09-03`), SQLAlchemy 2, Streamlit, pytest + 가짜 Notion 워크스페이스.

**Spec:** `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md` (5.1 수집 표의 Notion 행과 그 아래 설명, 5.2 인물 통합, 6장 개인정보, 7장 4단계)

## Global Constraints

- 연동이 볼 수 있는 것은 Notion에서 **연동에 공유한 페이지뿐**이다. 그중에서도 관리자가 켠 채널만 수집한다. 새 채널은 꺼진 상태로 등록된다(1단계 `sync_channels` 그대로).
- 수집용 연동은 주간 자료 게시용 연동과 **따로** 만든다: `MEETING_NOTION_READER_TOKEN`(읽기 전용: 콘텐츠 읽기, 댓글 읽기, 이메일 포함 사용자 정보 읽기). 또한 `MEETING_NOTION_DIGEST_DATABASE_ID`의 데이터베이스와 그 아래 페이지는 채널 목록과 수집에서 항상 뺀다(주간 자료가 다시 수집되는 것을 막음).
- 메시지 매핑(설계 5.1 "댓글 1개 = 메시지 1건, 페이지 생성·수정 = 기록 1건"):
  - 댓글: `kind="comment"`, `source_id = 댓글 id`, `thread_key = 페이지 id`, 본문 = `rich_text`의 `plain_text`를 이은 것, 원문 링크 = `페이지 url + "?d=" + discussion_id(하이픈 제거)`.
  - 생성: `kind="page_edit"`, `source_id = f"{페이지 id}:created"`, 작성자 `created_by`, 시각 `created_time`, 본문 `"[생성] " + 제목`.
  - 수정: `kind="page_edit"`, `source_id = f"{페이지 id}:edited:{last_edited_time}"`, 작성자 `last_edited_by`, 시각 `last_edited_time`, 본문 `"[수정] " + 제목`. `last_edited_time == created_time`이면 만들지 않는다.
  - 모두 `channel_external_id = 채널 id`, 원문 링크의 기본은 페이지의 `url`.
- 봇(`type == "bot"`) 사용자의 댓글·수정은 기록하지 않는다. 휴지통(`in_trash` 또는 `archived`) 페이지는 건너뛴다.
- 작성자: `users.retrieve` → `type == "person"`이면 `UserProfile(id, name, person.email)`. 실패하거나 이메일이 없으면 `UserProfile(id, name 또는 id, None)`.
- 요청 속도: 초당 약 3건(`min_interval_s=0.35`), 일시 오류(`rate_limited`, 5xx)는 1·2·4초 기다리며 최대 3번 재시도 — 2단계 `NotionPublisher._call`과 같은 규칙을 공용 모듈로 옮겨 함께 쓴다.
- 댓글은 수집 뒤 Notion에서 "해결(resolve)"되면 API에 더는 나오지 않는다. 그러므로 Notion 메시지는 **삭제로 표시하지 않는다**(`scanned_threads`는 항상 빈 집합).
- 비밀값(Notion 토큰)은 `.env`에만 둔다. 테스트에 실제 대화 내용을 넣지 않는다.

## Review Focus

1. **주간 자료 데이터베이스가 다시 수집됨**: 게시용 토큰과 같은 연동을 실수로 썼거나, 주간 자료 DB가 수집 연동에 공유된 경우에도 채널 목록과 수집에 나오면 안 된다. → Task 1·2 테스트
2. **같은 페이지가 두 채널에 걸침**: 공유된 페이지 안에 또 공유된 하위 페이지가 있어도 채널은 가장 위의 것 하나뿐이고, 기록은 그 채널 하나에만 저장된다. → Task 1·2 테스트
3. **해결된 댓글**: 다음 수집에서 API에 안 나와도 저장된 댓글이 삭제로 표시되면 안 된다. → Task 4 테스트
4. **오래된 페이지에 새 댓글**: 페이지 본문은 오래전에 수정됐어도, 최근 30일 안에 댓글이 있던 페이지는 다시 댓글을 확인한다(`follow_threads`). 페이지 수정 시각이 댓글로 바뀌지 않는 경우를 대비한다. → Task 3 테스트
5. **이메일 권한이 없는 연동**: 사용자 정보에 이메일이 없으면 이름으로만 저장되고 "계정 연결" 화면에 미연결로 나와야 한다(수집이 멈추면 안 됨). → Task 2·4 테스트

---

## 파일 구조

| 파일 | 역할 |
|---|---|
| `src/meeting/notion_api.py` (새로) | 공용 Notion 호출 규칙(속도 제한, 재시도) |
| `src/meeting/digest/notion.py` (수정) | 게시기가 공용 호출 규칙을 쓰도록 |
| `src/meeting/collectors/notion.py` (새로) | 채널(가장 위 개체) 목록, 범위 판정, 생성·수정 기록, 댓글, 작성자 |
| `src/meeting/messages.py` (수정) | `recent_thread_keys`가 `comment`도 포함 |
| `src/meeting/config.py`, `.env.example` (수정) | `notion_reader_token` |
| `src/meeting/__main__.py`, `src/meeting/webapp/app.py` (수정) | `collect notion`, `sync-channels notion`, 관리 화면 새로고침 버튼 |
| `tests/notion_fake_workspace.py` (새로) | 가짜 Notion 워크스페이스(읽기 API) |
| `tests/test_notion_api.py`, `tests/test_notion_collector.py`, `tests/test_notion_collection.py` (새로) | 테스트 |
| `docs/setup.md`, `README.md` (수정) | Notion 수집 연동 준비 |

---

### Task 1: 공용 호출 규칙과 채널 목록

**Files:**
- Create: `src/meeting/notion_api.py`, `src/meeting/collectors/notion.py`, `tests/notion_fake_workspace.py`, `tests/test_notion_api.py`, `tests/test_notion_collector.py`
- Modify: `src/meeting/digest/notion.py`, `src/meeting/config.py`, `.env.example`

**Interfaces:**
- Produces:
  - `class NotionCaller(sleep=time.sleep, min_interval_s=0.35)` with `call(fn, **kwargs)` — 2단계 `NotionPublisher._call`의 동작을 그대로 옮긴 것. `NotionPublisher`는 내부에서 이것을 쓰고 생성자 인자(`sleep`, `min_interval_s`)는 그대로 둔다.
  - Settings: `notion_reader_token: str = ""`
  - `class NotionCollector(client, caller: NotionCaller, *, exclude_ids: Iterable[str] = ())` with `platform = "notion"`, `list_channels() -> list[ChannelInfo]`, `from_settings(s)` (`notion_reader_token`이 비면 `ValueError("MEETING_NOTION_READER_TOKEN을 설정하세요")`; `exclude_ids`에 `notion_digest_database_id`를 넣음).
  - `ChannelInfo.name`: 페이지는 제목, 데이터베이스는 `"[DB] " + 제목`.
  - id 비교는 하이픈을 뺀 소문자로 한다: `norm_id(s: str) -> str`.
  - `tests/notion_fake_workspace.py`: `class FakeWorkspace` — `add_page(id, title, *, parent: tuple[str, str], created_by, last_edited_by, created_at, edited_at=None, in_trash=False)` (`parent`는 `("workspace", "")`, `("page_id", 페이지)`, `("data_source_id", 데이터 소스)`, `("block_id", 블록)` 중 하나), `add_database(id, title, *, parent, data_source_id)`, `add_block(id, parent: tuple[str, str])`, `add_user(id, name, *, email=None, bot=False)`, `add_comment(page_id, id, author, text, *, at, discussion_id)`, `resolve_comment(id)`, `hide(id)`(연동이 볼 수 없게: 검색·조회 모두 404), `calls: list[tuple[str, dict]]`. `client`는 notion-client와 같은 모양의 `search(**kw)`, `pages.retrieve(page_id)`, `databases.retrieve(database_id)`, `data_sources.retrieve(data_source_id)`, `blocks.retrieve(block_id)`, `comments.list(block_id, start_cursor=None, page_size=100)`, `users.retrieve(user_id)`를 가진다. `search`는 `filter={"property":"object","value":"page"|"data_source"}`, `sort={"timestamp":"last_edited_time","direction":"descending"}`, `start_cursor`, `page_size`를 처리하고, 결과는 2025-09-03 형식(페이지 `parent`에 `type`과 해당 id, 데이터베이스 행 페이지는 `{"type":"data_source_id","data_source_id":…, "database_id":…}`, 데이터 소스의 `parent`는 `{"type":"database_id", …}`)을 따른다.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_notion_api.py
def test_caller_waits_between_calls_and_retries_rate_limited():
    # 첫 호출 rate_limited → 1초 기다린 뒤 성공; 연속 두 호출 사이 sleep에 0.35 이하의 양수 대기가 기록됨
def test_caller_gives_up_after_three_retries_and_does_not_retry_validation_errors():
    # rate_limited 4번 → 예외; validation_error → 재시도 없이 바로 예외

# tests/test_notion_collector.py
def test_channels_are_top_level_shared_objects_only():
    # 워크스페이스 아래 페이지 A, A 아래 페이지 A1(공유됨), 숨긴 페이지 H 아래 페이지 B, 워크스페이스 아래 DB D(행 R)
    # → 채널 이름 == {"A", "B", "[DB] D"}  (A1, R은 채널이 아님)
def test_digest_database_and_trashed_pages_are_excluded():
    # exclude_ids=[주간 자료 DB id] → 그 DB 없음; 휴지통 페이지 없음
def test_reader_token_required():
    # Settings(database_url="x", _env_file=None) → ValueError("MEETING_NOTION_READER_TOKEN…")
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_notion_api.py tests/test_notion_collector.py -q` → FAIL (모듈 없음)
- [ ] **Step 3: Implement** `NotionCaller`(그리고 `NotionPublisher`가 이를 쓰게), 설정, `FakeWorkspace`, `list_channels`. 목록은 검색 API를 `page`와 `data_source`로 각각 끝까지 받아 만든다. 데이터 소스는 부모 데이터베이스(`databases.retrieve`)로 바꿔 데이터베이스 하나를 한 개체로 본다. 개체의 부모가 워크스페이스이거나, 부모를 따라가다 연동이 볼 수 없는 것(404)을 만나면 "가장 위"다. `block_id` 부모는 `blocks.retrieve`로 그 블록의 부모를 따라간다.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → 모두 PASS(2단계 `tests/test_notion.py` 포함)
- [ ] **Step 5: Commit** `Add shared Notion caller and Notion channel listing`

---

### Task 2: 페이지 생성·수정 기록

**Files:**
- Modify: `src/meeting/collectors/notion.py`
- Test: `tests/test_notion_collector.py`

**Interfaces:**
- Consumes: Task 1의 `NotionCollector`, `FakeWorkspace`, `norm_id`
- Produces:
  - `NotionCollector.collect(channel_external_id: str, oldest: datetime, follow_threads: Sequence[str]) -> CollectResult` (이 Task에서는 생성·수정 기록만; 댓글은 Task 3). `scanned_threads`는 항상 빈 집합.
  - `NotionCollector.channel_of(page_id: str) -> str | None` — 그 페이지가 속한 채널(가장 위 개체) id. 조상 조회 결과는 수집기 인스턴스에 캐시한다.
  - `NotionCollector.user_profile(external_id: str) -> UserProfile`
  - 최근 수정 페이지는 검색(`page`, `last_edited_time` 내림차순)을 넘기다가 `last_edited_time < oldest`가 나오면 멈춘다. 받은 결과는 인스턴스에 캐시해, 다른 채널의 `collect`가 같은 결과를 다시 받지 않게 한다(더 오래된 `oldest`가 오면 이어서 받는다).

- [ ] **Step 1: Write the failing tests**

```python
def test_created_and_edited_records_for_pages_in_channel():
    # 채널 A 아래: oldest 이후 생성된 P1(수정 없음), oldest 이전 생성·이후 수정된 P2
    # → 본문 {"[생성] P1", "[수정] P2"}, 작성자 각각 created_by / last_edited_by
    # → P2 기록의 source_id == f"{P2}:edited:{P2의 last_edited_time}", thread_key == P2, kind == "page_edit"
    # → permalink == 페이지 url, channel_external_id == A
def test_pages_of_other_channels_and_old_pages_are_not_returned():
    # 채널 B의 페이지, oldest 이전에 마지막 수정된 페이지 → 없음
def test_nested_shared_page_belongs_to_top_channel_only():
    # A > A1(공유됨) > A2: A2 수정 → collect(A)에 나오고, A1은 채널이 아님
def test_database_rows_belong_to_database_channel():
    # DB D의 행 R 생성 → collect(D)에 "[생성] R"
def test_bot_edits_and_trashed_pages_are_skipped():
def test_digest_database_rows_never_collected():
    # exclude_ids의 DB 행이 최근 수정돼도, 어떤 채널 collect에도 없음
def test_user_profile_with_and_without_email():
    # 이메일 있는 사람 → email은 Notion 값 그대로(소문자 처리는 ensure_identity가 함);
    # 이메일 없음 → email None, 이름; 조회 실패(404) → UserProfile(id, id, None)
def test_search_results_shared_between_channel_collects():
    # 채널 2개 collect → 검색 호출 횟수가 채널 하나일 때와 같음
```

- [ ] **Step 2: Run** → 새 테스트 FAIL
- [ ] **Step 3: Implement** 제목은 `properties` 중 `type == "title"`인 속성의 `plain_text`를 이어서 만든다(없으면 `"(제목 없음)"`).
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: Commit** `Collect Notion page creation and edit records`

---

### Task 3: 댓글

**Files:**
- Modify: `src/meeting/collectors/notion.py`, `src/meeting/messages.py`
- Test: `tests/test_notion_collector.py`, `tests/test_messages.py`

**Interfaces:**
- Consumes: Task 2의 `collect`, `channel_of`
- Produces:
  - `collect`가 댓글도 돌려준다. 댓글을 확인할 페이지 = (이번에 찾은 최근 수정 페이지 중 이 채널 것) ∪ (`follow_threads` 중 `channel_of(...) == 이 채널`인 페이지). `comments.list(block_id=페이지)`를 끝까지 넘기고 `created_time >= oldest`인 것만 남긴다.
  - `meeting.messages.recent_thread_keys`가 `kind in ("reply", "comment")`인 행의 `thread_key`를 돌려준다(시그니처 그대로).

- [ ] **Step 1: Write the failing tests**

```python
def test_comments_on_recent_pages_with_author_and_discussion_link():
    # P1에 댓글 2건(oldest 이후 1, 이전 1) → 1건, kind "comment", thread_key == P1,
    # permalink == f"{P1 url}?d={discussion_id 하이픈 제거}", 본문 == plain_text 이은 것
def test_follow_threads_recheck_comments_on_old_pages():
    # 오래전에 수정된 P3에 새 댓글, follow_threads=[P3] → 그 댓글이 나옴
def test_follow_thread_of_other_channel_is_ignored():
    # follow_threads에 다른 채널 페이지 → 그 페이지 댓글 요청 없음
def test_bot_comments_are_skipped():

# tests/test_messages.py
def test_recent_thread_keys_include_comment_threads(session):
    # kind "comment" 행의 thread_key가 결과에 포함되고, kind "message"는 여전히 제외
```

- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: Commit** `Collect Notion comments and follow recently discussed pages`

---

### Task 4: 명령어, 관리 화면, 수집 실행 연결, 안내

**Files:**
- Modify: `src/meeting/__main__.py`, `src/meeting/webapp/app.py`, `docs/setup.md`, `README.md`
- Create: `tests/test_notion_collection.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Consumes: `meeting.runner.run_collection`, `meeting.channels.sync_channels`, `set_channel_enabled`, `meeting.messages.search_messages`, `meeting.digest.threads.load_threads`, `meeting.identity.link_candidates`
- Produces: `python -m meeting sync-channels notion`, `python -m meeting collect notion`; `_collector("notion", settings)`; `app._collector_factories`에 `notion_reader_token`이 있을 때 `"notion"` 추가.

- [ ] **Step 1: Write the failing tests** (`tests/test_notion_collection.py`, DB 사용)

```python
def test_notion_author_with_slack_email_is_the_same_person(sessions):
    # Slack으로 kim@acme.com 인물이 이미 있음 → Notion 댓글 작성자 이메일 Kim@Acme.com
    # → search_messages(person_id=김민수)에 Slack 메시지와 Notion 댓글이 함께
def test_resolved_comment_is_not_marked_deleted(sessions):
    # 1차 수집 뒤 댓글 resolve → 2차 수집 → 그 행 deleted False
def test_user_without_email_shows_in_link_candidates(sessions):
    # 이메일 없는 Notion 작성자 → link_candidates에 person_id None으로 나옴
def test_page_edits_and_comments_become_one_digest_thread(sessions):
    # 같은 페이지의 "[수정]" 기록과 댓글 → load_threads에서 thread 하나, platform "notion"
def test_rerun_does_not_duplicate_records(sessions):
    # 같은 상태로 두 번 수집 → 행 수 그대로
```

`tests/test_cli.py`에 `collect notion`과 `_collector("notion", …)` 테스트를 3단계 Discord 테스트와 같은 방식으로 추가한다.

- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement** CLI 선택지와 `_collector` 분기, `_collector_factories`.
- [ ] **Step 4: 문서**
  - `docs/setup.md` "13. Notion 수집 준비": 수집용 연동을 게시용과 **따로** 만들기(권한: 콘텐츠 읽기, 댓글 읽기, 이메일 포함 사용자 정보 읽기; 콘텐츠 삽입·수정 권한 없음), 수집할 페이지·데이터베이스에서 "연결 추가"로 이 연동 공유하기(하위 페이지도 함께 공유됨, 개인 페이지는 공유하지 말 것), 주간 자료 DB는 공유하지 말 것, `.env`의 `MEETING_NOTION_READER_TOKEN`, `sync-channels notion` → 관리 화면에서 켜기 → `collect notion`(cron 예시).
  - 무엇이 기록되는지: 댓글 1개 = 1건, 페이지 생성·수정 = 1건(제목만, 무엇을 바꿨는지는 Notion API가 알려주지 않음), 해결된 댓글은 지워지지 않음, 블록 안 인라인 댓글은 아직 수집하지 않음.
  - `README.md` 현재 상태에 4단계 한 줄과 계획 링크, 다음 단계 문구 갱신.
- [ ] **Step 5: 브라우저 확인** (dev 모드, Playwright): 가짜 워크스페이스로 dev DB에 수집한 뒤, 조회 화면에서 플랫폼 "notion"으로 거르면 "[수정] …"과 댓글이 나오는지.
- [ ] **Step 6: Run** `.venv/bin/pytest -q` → PASS
- [ ] **Step 7: Commit** `Wire Notion collector into CLI and admin screen, add setup guide`

---

## 알려진 한계 (계획 단계에서 정한 것)

- 수정 기록에는 "누가 언제 어떤 페이지를 고쳤는지"만 남는다. Notion API가 변경 내용(무엇이 바뀌었는지)을 주지 않기 때문이다. 설계 5.1의 "변경 요약"은 이전 본문을 저장해 비교해야 하므로 미룬다.
- Notion은 마지막 수정자·시각만 알려주므로, 하루에 여러 사람이 고쳐도 수집 시점의 마지막 수정자 한 명만 기록된다.
- 블록(문단) 안에 단 인라인 댓글은 수집하지 않는다(페이지 단위 댓글만). 블록을 모두 훑어야 해서 요청 수가 크게 늘기 때문이다.
- 해결된 댓글, 휴지통으로 간 페이지의 기록은 지우지 않는다.
