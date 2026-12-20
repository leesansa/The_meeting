# 미뤄둔 문제 정리 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 1~5단계 PR의 "Deferred items"에 남은 작은 문제들을 고쳐, 사내 배포 전에 운영자가 부딪힐 수 있는 오동작과 불편을 줄인다.

**Architecture:** 새 기능 없이 기존 모듈을 고친다. DB 변경은 마이그레이션 2개(0004 계정 수동 연결 표시, 0005 메시지 날짜 인덱스)다. 각 작업은 실패하는 테스트로 문제를 재현한 뒤 고친다.

**Tech Stack:** 기존과 같음 (Python 3.13, SQLAlchemy 2 + MySQL, Alembic, notion-client 3.1, httpx, APScheduler 3.11, Streamlit, Docker Compose)

**Spec:** `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md`
**출처:** [leesansa/The_meeting#1](https://github.com/leesansa/The_meeting/pull/1) ~ [#5](https://github.com/leesansa/The_meeting/pull/5) 본문의 "Deferred items"

## 정리 대상 (출처 → 작업)

| # | 문제 | 출처 | 처리 |
|---|---|---|---|
| A | 기본 조회 기간이 오늘 포함 8일 | PR 1 | Task 1 |
| B | 관리 화면 권한 목록에 검색 없음 (전 직원 나열) | PR 1 | Task 1 |
| C | Notion 재시도 중복(최대 12번), Retry-After 미사용, 시간 초과·깨진 5xx 재시도 안 함 | PR 2, 4 | Task 2 |
| J | Notion 검색 응답이 `has_more=True`인데 커서가 없으면 무한 반복 | PR 4 | Task 2 |
| I | Notion "사용자 정보 읽기"가 꺼져 있으면 경고 없이 ID가 이름으로 저장 | PR 4 | Task 3 |
| K | Notion 댓글 수정 미반영, 첨부만 있는 댓글은 본문이 빔 | PR 4 | Task 3 |
| L | 가짜 Notion이 실제 API와 다른 점 | PR 4 | Task 3 |
| E | 계정 연결이 "확인 후 갱신" 두 단계라 동시 변경이 둘 다 적용됨, 없는 계정도 성공 기록 | PR 3 | Task 4 |
| H | 직접 연결한 Slack 계정이 나중에 이메일이 생기면 이메일 연결로 바뀜 | PR 3 | Task 4 |
| F | Discord 보관 스레드가 같은 시각에 보관돼 페이지 경계에 걸치면 빠짐 | PR 3 | Task 5 |
| G | Discord 공개 채널 판정이 채널의 @everyone 설정만 봄 | PR 4 | Task 5 |
| D | 작성자 이름이 아주 길면 요약 입력 한 줄이 글자 한도를 넘음 | PR 2 | Task 6 |
| M | 보관 기간 정리가 날짜 인덱스 없이 매일 테이블 전체를 훑음 | PR 5 | Task 6 |
| N | 매일 작업 상태 표시 오류 (정리 실패만으로 "실패", 토큰 폐기는 "경고") | PR 5 | Task 6 |
| R | 토요일 재시도 시 토요일 메시지까지 자료에 들어감 | PR 5 | Task 6 |
| O | DB 비밀번호에 기호가 있으면 접속 주소가 깨짐 | PR 5 | Task 7 |
| P | `.streamlit/secrets.toml`이 없으면 Docker가 같은 이름의 폴더를 만듦 | PR 5 | Task 7 |
| Q | 두 앱 컨테이너가 `.env` 전체를 받음 | PR 5 | **하지 않음** (아래 "하지 않기로 한 것") |
| S | 오래된 Notion 페이지에 처음 달린 댓글을 놓칠 수 있음 | PR 4, 5 | **사내 확인 후 결정** |

## Global Constraints

- 고치는 문제 외의 동작, 화면 문구, 명령어 출력은 바꾸지 않는다. 기존 테스트는 문제의 기대값을 바꾸는 경우(Task 1 기본 기간)만 고친다.
- 모든 수정은 실패하는 테스트로 먼저 재현한다.
- 알림·오류 문장에 메시지 본문을 넣지 않는다 (5단계 원칙 유지).
- Notion 호출 재시도는 `NotionCaller` 한 곳에서만 한다. 429 대기는 `Retry-After` 초(최대 60초), 없거나 숫자가 아니면 1·2·4초.
- 새 설정은 `.env.example`과 `docs/setup.md`에 함께 적는다.
- PR 제목: `후속: 미뤄둔 문제 정리` (CLAUDE.md 형식). 병합은 사용자가 요청할 때만.

## Review Focus

1. **0004 마이그레이션이 운영 중인 DB에 적용될 때**: 이미 `link_identity` 조회 기록이 있는 계정은 "직접 연결"로 표시돼야 하고, 이후 수집에서 이메일이 생겨도 연결이 바뀌지 않아야 한다. 관리자가 "(연결 안 함)"으로 푼 계정도 다시 자동 연결되면 안 된다. → Task 4 테스트
2. **`Retry-After`가 아주 크거나 숫자가 아님**: 60초를 넘겨 기다리지 않고, 숫자가 아니면 기본 대기로 넘어간다. → Task 2 테스트
3. **역할로 채널을 여는 Discord 서버의 업그레이드**: @everyone이 서버 전체에서 채널 보기가 꺼져 있고 설정(`MEETING_DISCORD_MEMBER_ROLE_IDS`)이 비어 있으면, 이미 켜 둔 채널이 "공개 채널이 아닙니다" 오류로 바뀐다. 안내서에 업그레이드 주의로 적고, 설정을 넣으면 다시 수집돼야 한다. → Task 5 테스트
4. **DB 접속 주소 두 방식이 함께 있을 때**: `MEETING_DATABASE_URL`이 있으면 그것을 쓰고, 빈 문자열이면 `MEETING_DB_*`로 만든다. 둘 다 없으면 알아보기 쉬운 오류. → Task 7 테스트
5. **플랫폼 하나의 모든 채널이 실패**: 그 플랫폼은 "실패"로 세고, 설정된 플랫폼이 모두 실패하면 매일 작업이 "실패"가 되어 26시간 점검 경고에 걸린다. 보관 기간 정리만 실패하면 "경고"다. → Task 6 테스트

---

### Task 1: 조회 기간과 권한 목록 검색 (A, B)

**Files:**
- Modify: `src/meeting/webapp/views.py`, `src/meeting/auth.py`
- Test: `tests/test_webapp.py`(기존 `test_default_period_uses_kst_today` 기대값 수정), `tests/test_auth.py`

**Interfaces:**
- Produces:
  - `default_period(now) -> (today - 6일, today)` — 오늘 포함 7일
  - `role_list(session, query: str, limit: int = 50) -> list[Row(id, name, email, role)]` (`auth.py`): `query`가 비면 조회자·관리자만, 있으면 이름·이메일에 대소문자 무시 부분 일치(권한 무관), 이름순, 최대 `limit`
  - 관리 화면 "권한" 절: "이름 또는 이메일로 찾기" 입력칸 → `role_list` 결과만 표시. 비었을 때 안내 "권한이 있는 사람만 보입니다. 새로 권한을 주려면 이름이나 이메일로 찾으세요."

- [ ] **Step 1: 실패하는 테스트**
  - `test_default_period_uses_kst_today`(기존)의 기대값을 `2026-12-20 16:00 UTC`(= 21일 KST) → `(2026-12-15, 2026-12-21)`로 바꿈
  - `test_role_list_empty_query_shows_only_privileged`: 조회자 1, 관리자 1, 일반 3 → 2명
  - `test_role_list_search_matches_name_and_email_case_insensitive`: `"KIM"`이 이메일 `kim@x.com`과 이름 `김Kim`을 찾음, 일반 직원도 포함
  - `test_role_list_limit`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_webapp.py tests/test_auth.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS. 개발 모드 Streamlit에서 권한 절 검색을 브라우저로 확인
- [ ] **Step 5: 커밋** — `Use a 7-day default period and add search to the role list`

### Task 2: Notion 호출 재시도 한 곳으로 (C, J)

**Files:**
- Modify: `src/meeting/notion_api.py`, `src/meeting/collectors/notion.py`, `src/meeting/digest/notion.py`
- Test: `tests/test_notion_api.py`, `tests/test_notion_collector.py`

**Interfaces:**
- Produces:
  - `NotionCollector.from_settings`와 `NotionPublisher.from_settings`가 `Client(auth=..., retry=False)`로 만든다 (라이브러리 자체 재시도 끔)
  - `NotionCaller.call`의 재시도 대상: `APIResponseError` 중 429·`RETRY_CODES`(기존), `RequestTimeoutError`, 상태 5xx인 `UnknownHTTPResponseError`, `httpx.TransportError`. 최대 3번 재시도(총 4번 시도)
  - 429 대기: `e.headers["retry-after"]`가 숫자면 `min(값, 60)`초, 아니면 `RETRY_WAITS[i]`
  - `_recent_pages`: `has_more`가 참이어도 `next_cursor`가 없으면 끝

- [ ] **Step 1: 실패하는 테스트**
  - `test_from_settings_disables_library_retry`: 두 `from_settings`의 클라이언트 옵션 `retry is False`
  - `test_rate_limit_waits_retry_after_seconds`: 429 + `Retry-After: 7` → 가짜 sleep이 `7`을 받음
  - `test_retry_after_is_capped_and_parsed_safely`: `"3600"` → 60, `"soon"` → 1
  - `test_timeouts_and_unknown_5xx_are_retried`: `RequestTimeoutError` 한 번, `UnknownHTTPResponseError(502)` 한 번 뒤 성공 → 결과 반환, 3번 호출
  - `test_unknown_4xx_is_not_retried`
  - `test_recent_pages_stops_without_cursor`: 가짜 검색이 `has_more=True, next_cursor=None`을 주면 검색 호출 1번
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_notion_api.py tests/test_notion_collector.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: 커밋** — `Retry Notion calls in one place and honour Retry-After`

### Task 3: Notion 수집 정확도와 가짜 Notion (I, K, L)

**Files:**
- Modify: `src/meeting/collectors/notion.py`, `tests/notion_fake_workspace.py`, `docs/setup.md` 13절
- Test: `tests/test_notion_collector.py`

**Interfaces:**
- Produces:
  - `user_profile`: `users.retrieve`가 `restricted_resource`면 `RuntimeError("Notion 수집용 연동에 '사용자 정보 읽기' 기능이 꺼져 있습니다 (docs/setup.md 13절).")` — 그 채널이 오류로 남는다. `object_not_found`(탈퇴 사용자)는 지금처럼 ID로 표시
  - 댓글: `last_edited_time`이 `created_time`과 다르면 `edited_at`에 넣는다. `attachments`가 있으면 본문 뒤에 `" [첨부 N개]"`, 본문이 비면 `"[첨부 N개]"`
  - 가짜 Notion: 숨긴 페이지의 `comments.list`는 404, 데이터베이스도 `archived`를 가짐, 시각은 밀리초 포함(`...00.000Z`), 필터 없는 검색은 페이지와 데이터 소스를 함께 돌려줌

- [ ] **Step 1: 실패하는 테스트**
  - `test_missing_user_capability_is_a_clear_error`
  - `test_deleted_user_falls_back_to_id` (기존 동작 고정)
  - `test_edited_comment_sets_edited_at`, `test_attachment_only_comment_has_placeholder_body`, `test_comment_with_text_and_attachment`
  - `test_fake_matches_api_shapes`: 밀리초 시각을 `_dt`가 읽고, 숨긴 페이지 댓글 목록이 `object_not_found`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_notion_collector.py -q` → FAIL
- [ ] **Step 3: 구현** — 가짜 Notion을 바꾼 뒤 기존 Notion 테스트가 모두 통과해야 한다(실패하면 수집기 버그로 보고 고친다)
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: 커밋** — `Report missing Notion user capability, track comment edits and attachments`

### Task 4: 계정 연결 동시 변경과 직접 연결 보존 (E, H)

**Files:**
- Create: `src/meeting/db/migrations/versions/0004_identity_manual_link.py`
- Modify: `src/meeting/db/tables.py`, `src/meeting/identity.py`
- Test: `tests/test_identity_link.py`, `tests/test_identity.py`

**Interfaces:**
- Produces:
  - `identities.linked_manually BOOLEAN NOT NULL DEFAULT 0`. 0004는 컬럼을 추가하고, `access_log`에 `action='link_identity'` 기록이 하나라도 있는 계정을 1로 채운다
  - `apply_identity_link`: 한 번의 조건부 UPDATE(`WHERE id = :id AND person_id <=> :expected`)로 `person_id`와 `linked_manually=1`을 함께 바꾸고, 바뀐 행이 1개일 때만 조회 기록을 남기고 `True`. 없는 계정이나 다른 관리자가 먼저 바꾼 경우 `False`, 기록 없음
  - `ensure_identity`: `linked_manually`가 1이면 `person_id`를 바꾸지 않는다(이름은 갱신)
  - `link_candidates`: `access_log` JSON 조회 대신 `linked_manually`로 "직접 연결" 계정을 고른다

- [ ] **Step 1: 실패하는 테스트**
  - `test_link_is_a_single_conditional_update`: 화면에서 본 값과 DB가 다르면 `False`이고 DB·기록이 그대로
  - `test_link_unknown_identity_returns_false_without_log`
  - `test_manual_link_survives_email_appearing`: Slack 계정을 A에 직접 연결 → 같은 계정이 이메일(B의 이메일)과 함께 다시 수집돼도 A에 남음
  - `test_manual_unlink_is_not_relinked_by_email`
  - `test_link_candidates_include_manual_links_via_column`
  - `test_migration_0004_backfills_from_access_log`: 0003으로 내린 DB에 `link_identity` 기록을 넣고 0004로 올리면 그 계정만 1 (테스트 DB를 따로 만들어 Alembic `downgrade`/`upgrade`)
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_identity.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: 커밋** — `Make identity links atomic and keep manual links when an email appears`

### Task 5: Discord 보관 스레드 경계와 공개 채널 판정 (F, G)

**Files:**
- Modify: `src/meeting/collectors/discord.py`, `src/meeting/config.py`, `.env.example`, `tests/discord_fake.py`, `docs/setup.md` 11절
- Test: `tests/test_discord.py`

**Interfaces:**
- Produces:
  - 보관 스레드 넘김: 다음 요청의 `before`를 마지막 스레드의 `archive_timestamp`에 1밀리초를 더한 값으로 하고, 이미 본 스레드 ID는 건너뛴다. 새 ID가 하나도 없는 페이지가 오면 끝
  - `Settings.discord_member_role_ids: str = ""` (쉼표로 구분한 역할 ID, 프로퍼티 `discord_member_role_id_list`)
  - 공개 판정 `_is_public(channel, guild_id, roles: dict[str, int], member_roles: tuple[str, ...]) -> bool`: 대상 역할 = @everyone(역할 ID = 서버 ID) + `member_roles`. 대상 역할 중 하나라도 "역할 기본 권한 → 채널의 그 역할 deny 적용 → allow 적용" 결과에 채널 보기(`VIEW_CHANNEL`)가 있으면 공개. 역할 목록(`GET /guilds/{id}/roles`)은 수집기마다 한 번만 받는다
  - 안내서 11절: 역할로 채널을 여는 서버는 `MEETING_DISCORD_MEMBER_ROLE_IDS`에 "전 직원" 역할을 넣으라는 설명과 업그레이드 주의

- [ ] **Step 1: 실패하는 테스트**
  - `test_archived_threads_with_same_timestamp_across_pages_are_all_scanned`: 가짜 서버가 `before`를 "그 시각보다 이전"으로 처리하고, 페이지 크기 2에 같은 보관 시각 스레드 3개 → 3개 모두 수집, 중복 없음
  - `test_archived_paging_stops_when_no_new_threads`
  - `test_channel_hidden_from_everyone_by_server_role_is_not_public`: @everyone 역할에 채널 보기가 없고 채널 설정도 없음 → 목록에서 빠짐
  - `test_member_role_makes_role_gated_channel_public`: 위 서버 + 설정한 역할에 채널 보기 허용 → 공개
  - `test_everyone_overwrite_allow_makes_channel_public`
  - 기존 "채널 @everyone deny → 비공개" 테스트는 그대로 통과
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_discord.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: 커밋** — `Page Discord archived threads safely and check public channels by role permissions`

### Task 6: 주간 자료 입력 길이, 보관 정리 인덱스, 작업 상태, 재시도 기간 (D, M, N, R)

**Files:**
- Create: `src/meeting/db/migrations/versions/0005_messages_created_at_index.py`
- Modify: `src/meeting/digest/threads.py`, `src/meeting/db/tables.py`, `src/meeting/jobs.py`, `src/meeting/scheduler.py`, `src/meeting/__main__.py`, `docs/setup.md` 14절
- Test: `tests/test_threads.py`, `tests/test_retention.py`, `tests/test_jobs.py`, `tests/test_scheduler.py`

**Interfaces:**
- Produces:
  - 요약 입력 한 줄의 작성자 이름은 최대 40자(넘으면 `…`). `chunk_thread`의 모든 줄이 `max_chars` 이하
  - 인덱스 `ix_messages_created_at (created_at)` (0005)
  - 매일 작업 상태: 플랫폼은 "수집기 생성·실행 예외" 또는 "채널이 1개 이상이고 모두 오류"면 실패. 설정된 플랫폼이 모두 실패하면 `failed`, 그 밖의 문제(일부 채널 오류, 보관 기간 정리 실패)는 `warning`. 플랫폼이 없고 정리만 실패해도 `warning`
  - 재시도 기간: 스케줄러가 첫 시도 시각 `as_of`를 재시도에 넘긴다. `run_digest(week_start, attempt, as_of)`, `digest_job(..., as_of: datetime | None = None)`은 `run_digest(now=as_of or now)`로 자료 기간 끝을 정한다. 실행 기록 시각은 실제 시각
  - 안내서 14절에서 "토요일 재시도에는 토요일 메시지도 들어갑니다" 류의 설명이 있으면 지우고 "재시도해도 첫 실행 시각까지의 대화로 만듭니다"로 적는다

- [ ] **Step 1: 실패하는 테스트**
  - `test_long_author_name_is_shortened_and_lines_fit`: 이름 300자, `max_chars=200` → 모든 줄 ≤ 200
  - `test_messages_created_at_index_exists` (`SHOW INDEX FROM messages`)
  - `test_daily_job_platform_with_all_channels_failing_is_failed`: 플랫폼 하나, 채널 2개 모두 오류 → `failed`
  - `test_daily_job_purge_failure_alone_is_warning`: 수집 성공, 정리만 예외 → `warning`
  - `test_retry_keeps_first_attempt_time`: 금요일 07:00 UTC 첫 시도가 미뤄짐 → `digest-retry` 인자가 `(주, 2, 금요일 07:00 UTC)`
  - `test_digest_job_uses_as_of_for_period`: 가짜 `run_digest`가 받은 `now`가 `as_of`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_threads.py tests/test_retention.py tests/test_jobs.py tests/test_scheduler.py -q` → FAIL
- [ ] **Step 3: 구현** — 기존 스케줄러·작업 테스트의 `run_digest` 가짜 함수 인자도 새 시그니처에 맞춘다
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: 커밋** — `Fit long author names, index message dates, fix daily status, keep retry period`

### Task 7: DB 접속 정보 분리와 비밀 파일 마운트 (O, P)

**Files:**
- Modify: `src/meeting/config.py`, `.env.example`, `compose.prod.yml`, `docs/setup.md` 2·14절
- Create: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `Settings.database_url: str = ""`, 새 필드 `db_host: str = ""`, `db_port: int = 3306`, `db_user: str = ""`, `db_password: str = ""`, `db_name: str = "meeting"`
  - `model_validator(mode="after")`: `database_url`이 비어 있고 `db_host`가 있으면 `URL.create("mysql+pymysql", username, password, host, port, database, query={"charset": "utf8mb4"}).render_as_string(hide_password=False)`로 채운다. 둘 다 없으면 `ValueError("MEETING_DATABASE_URL 또는 MEETING_DB_HOST를 설정하세요")`
  - `compose.prod.yml`: 앱 컨테이너는 `MEETING_DATABASE_URL: ""`, `MEETING_DB_HOST: mysql`, `MEETING_DB_USER: meeting`, `MEETING_DB_PASSWORD: ${MYSQL_APP_PASSWORD:?...}`, `MEETING_DB_NAME: meeting`. `secrets.toml`은 긴 형식 bind 마운트에 `create_host_path: false`
  - 안내서에서 "비밀번호는 영문과 숫자만", "secrets.toml이 없으면 폴더가 생김" 안내를 지우고, 파일이 없으면 Compose가 시작을 거부한다고 적는다

- [ ] **Step 1: 실패하는 테스트**
  - `test_db_url_built_from_parts_with_symbols`: 비밀번호 `p@ss/w#rd:1` → `make_url(s.database_url).password == "p@ss/w#rd:1"`, 호스트 `mysql`, `charset=utf8mb4`
  - `test_database_url_wins_over_parts`
  - `test_missing_db_settings_is_a_clear_error`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_config.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 설정 검사** — 임시 `.env`(`.env.example` 복사)로 `docker compose -f compose.prod.yml config -q` 통과, 기호가 든 `MYSQL_APP_PASSWORD`로도 통과, 확인 뒤 임시 `.env` 삭제. Docker 데몬이 없으면 이미지 빌드는 하지 않고 원장에 기록
- [ ] **Step 5: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 6: 커밋** — `Build the DB URL from separate settings and refuse a missing secrets file`

## 하지 않기로 한 것

- **Q. 컨테이너별 `.env` 분리**: 조회 화면도 채널 목록 새로고침 때문에 Slack·Discord·Notion 수집 토큰이 필요해서, 나눠도 빠지는 값은 Notion 게시 토큰과 LLM 설정 정도다. 파일 두 개를 함께 관리하는 부담이 더 커서 하지 않는다. 안내서 14절에 "`.env`는 서버에서 관리자만 읽게 권한을 제한"만 적는다(Task 7에 포함).

## 사내에서 확인한 뒤 정할 것

- **S. 오래된 Notion 페이지의 첫 댓글**: 사내 워크스페이스에서 댓글을 달았을 때 페이지 `last_edited_time`이 바뀌는지 확인한다. 바뀌면 할 일이 없다. 바뀌지 않으면 "켜 둔 채널의 모든 페이지 댓글을 주 1회 확인"하는 작업을 따로 계획한다(요청 수가 페이지 수만큼 늘어남).
- 실제 Slack·Discord·Notion 연동, Notion 댓글 링크(`?d=`), Docker 이미지 빌드, MySQL 8.4, 2주 연속 자동 실행은 이 계획과 별개로 `docs/setup.md` 14절 절차로 확인한다.
