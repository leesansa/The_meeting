# 5단계: 운영 자동화 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 사람 손 없이 매일 수집·보관 기간 정리와 매주 주간 자료 생성이 돌고, 실패하면 Slack 운영 채널로 알리며, 관리 화면에서 자동 실행 기록을 확인할 수 있게 한다.

**Architecture:** 실행 로직은 `jobs.py`(매일 작업, 주간 작업)에 순수 함수로 두고, `scheduler.py`는 APScheduler에 한국 시간 cron으로 등록만 한다. 실행 결과는 새 `job_runs` 테이블에 남기고, 알림은 `notify.py`의 Slack 알림기로 보낸다(실패해도 작업을 멈추지 않음). 배포는 앱 이미지 하나로 `webapp`과 `scheduler` 컨테이너를 띄우는 운영용 Compose 파일로 한다.

**Tech Stack:** Python 3.13, APScheduler 3.11(`BlockingScheduler`, `CronTrigger`), `tzdata`, slack_sdk(`chat_postMessage`), SQLAlchemy 2 + MySQL 8.4, Alembic, Streamlit, Docker Compose

**Spec:** `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md` (5.4.1 마지막 줄, 5.6, 5.7, 6장 보관 기간, 7장 5단계)

## Global Constraints

- 스케줄 기본값: 수집 `0 3 * * *`, 주간 자료 `0 16 * * fri`, 둘 다 **Asia/Seoul** 기준이고 설정으로 바꿀 수 있다 (`MEETING_SCHEDULE_COLLECT_CRON`, `MEETING_SCHEDULE_DIGEST_CRON`). 컨테이너 시간대와 상관없이 한국 시간이다.
- 보관 기간: 원본 메시지 365일(`MEETING_RETENTION_DAYS`, 최소 31). 기간이 지난 메시지는 **매일** 삭제한다. 주간 자료(`digests`)와 조회 기록(`access_log`)은 지우지 않는다.
- 사내 LLM이 꺼져 있으면 주간 자료를 **미루고** 운영 채널로 알린다. 외부 API로 대신 보내지 않는다. 재시도는 같은 주를 대상으로 `MEETING_DIGEST_RETRY_MINUTES`(기본 60)마다 최대 `MEETING_DIGEST_MAX_RETRIES`(기본 3)번.
- 수집이나 자료 생성이 실패하면 Slack 운영 채널(`MEETING_OPS_SLACK_CHANNEL`, 채널 ID)로 알린다. 설정이 비어 있으면 로그(표준 출력)에만 남긴다.
- 알림 문구에는 플랫폼, 채널 이름, 오류 문장, 건수만 넣는다. **메시지 본문은 넣지 않는다.**
- 알림 전송 실패는 작업을 멈추지 않는다.
- 토큰이 설정된 플랫폼만 수집한다: Slack(`slack_bot_token`), Discord(`discord_bot_token`과 `discord_guild_id`), Notion(`notion_reader_token`). 순서는 slack → discord → notion → 보관 기간 정리.
- 같은 작업은 동시에 두 번 돌지 않는다(`max_instances=1`, `coalesce=True`, `misfire_grace_time=3600`). 스케줄러 컨테이너는 1개만 띄운다.
- 비밀값은 `.env`와 `.streamlit/secrets.toml`에만 둔다. 운영용 Compose의 DB 비밀번호도 `.env`에서 읽는다.

## Review Focus

1. **스케줄러가 꺼져 있던 동안 놓친 실행**: APScheduler는 메모리 저장소라 다시 켜도 놓친 실행을 따라잡지 않는다. 관리 화면이 "마지막 성공한 매일 작업이 26시간보다 오래됨", "마지막 주간 자료 작업이 8일보다 오래됨"을 경고해야 한다. → Task 5 테스트
2. **시간대**: 서버가 UTC여도 03:00 KST(= 전날 18:00 UTC)에 돌아야 한다. → Task 4 테스트
3. **알림 실패**: 운영 채널에 봇이 없거나 Slack API가 오류를 내도 매일 작업은 끝까지 돌고 기록이 남아야 한다. → Task 2·3 테스트
4. **보관 기간 정리**: 기준 시각보다 새 메시지, 주간 자료, 조회 기록은 그대로이고, 지울 것이 배치 크기보다 많아도 모두 지우고 끝난다. → Task 2 테스트
5. **LLM이 꺼진 금요일**: 미루기 → 같은 주로 재시도 → 최대 횟수 뒤 "실패" 알림. 토요일에 재시도해도 이번 주(월요일 시작) 자료여야 한다. → Task 3·4 테스트

---

### Task 1: 설정, 의존성, 자동 실행 기록 테이블

**Files:**
- Modify: `pyproject.toml` (`"apscheduler>=3.10,<4"`, `"tzdata>=2024.1"` 추가), `src/meeting/config.py`, `.env.example`, `src/meeting/db/tables.py`
- Create: `src/meeting/db/migrations/versions/0003_job_runs.py`, `src/meeting/job_runs.py`
- Test: `tests/test_job_runs.py`

**Interfaces:**
- Produces:
  - `Settings` 새 필드: `schedule_collect_cron: str = "0 3 * * *"`, `schedule_digest_cron: str = "0 16 * * fri"`, `retention_days: int = Field(365, ge=31)`, `ops_slack_channel: str = ""`, `digest_retry_minutes: int = 60`, `digest_max_retries: int = 3`
  - 테이블 `job_runs(id BIGINT PK, job VARCHAR(32), started_at DATETIME(6), finished_at DATETIME(6) NULL, status ENUM('running','ok','warning','deferred','failed'), summary VARCHAR(2000) NOT NULL DEFAULT '')`, 인덱스 `(job, started_at)`
  - `job_runs.py`: `start_run(session, job: str, now: datetime) -> int`, `finish_run(session, run_id: int, now: datetime, status: str, summary: str) -> None` (summary는 2000자로 자름), `recent_runs(session, limit: int = 20) -> list[Row]`, `last_run(session, job: str, statuses: tuple[str, ...]) -> Row | None`
  - 작업 이름 상수: `DAILY = "daily"`, `DIGEST = "digest"`

- [ ] **Step 1: 실패하는 테스트 작성** (`tests/test_job_runs.py`)
  - `test_settings_schedule_defaults`: `Settings(database_url="x", _env_file=None)`의 두 cron 기본값, `retention_days == 365`, `ops_slack_channel == ""`
  - `test_retention_days_minimum`: `retention_days=30`이면 `ValidationError`
  - `test_start_and_finish_run`: 시작하면 status `running`, finished_at 없음 → `finish_run(..., "ok", "요약")` 뒤 값이 바뀜
  - `test_summary_is_truncated`: 3000자 요약이 2000자로 저장됨
  - `test_last_run_filters_by_job_and_status`: daily ok(어제), daily failed(오늘), digest ok → `last_run(s, "daily", ("ok","warning"))`가 어제 것
  - `test_recent_runs_newest_first`
- [ ] **Step 2: 실행해서 실패 확인** — `.venv/bin/pytest tests/test_job_runs.py -q` → FAIL (ImportError)
- [ ] **Step 3: 구현** — 0002와 같은 방식(`op.execute` + `TABLE_OPTS`)으로 마이그레이션, 테이블 정의, `job_runs.py`. 시각은 `to_utc_naive`로 저장. `.env.example`에 새 설정 6개를 "5단계" 주석과 함께 추가. `.venv/bin/pip install -e .`로 새 의존성 설치.
- [ ] **Step 4: 통과 확인** — `.venv/bin/pytest -q` → 전체 PASS
- [ ] **Step 5: 커밋** — `Add job run history table and operations settings`

### Task 2: 보관 기간 정리와 알림기

**Files:**
- Create: `src/meeting/retention.py`, `src/meeting/notify.py`
- Test: `tests/test_retention.py`, `tests/test_notify.py`

**Interfaces:**
- Consumes: `messages`, `digests`, `access_log` 테이블
- Produces:
  - `purge_expired_messages(sessions: sessionmaker, *, now: datetime, days: int, batch: int = 1000) -> int` — `created_at < now - days`인 메시지를 `DELETE ... ORDER BY id LIMIT batch`로 배치마다 커밋하며 지우고, 지운 총 건수를 돌려준다.
  - `class Notifier(Protocol): def send(self, text: str) -> bool`
  - `class LogNotifier`: 표준 출력에 `[알림] ` + text를 찍고 True
  - `class SlackNotifier(client, channel: str, *, fallback: Notifier = LogNotifier())`: `client.chat_postMessage(channel=..., text=...)`. 어떤 예외든 잡아서 fallback으로 "알림 전송 실패: <오류>"와 원문을 남기고 False
  - `notifier_from_settings(settings) -> Notifier`: `ops_slack_channel`과 `slack_bot_token`이 둘 다 있으면 `SlackNotifier(WebClient(token), channel)`, 아니면 `LogNotifier()`

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_purge_deletes_only_expired_messages`: 400일 전, 366일 전, 364일 전, 어제 메시지 → `purge(days=365)`가 2를 돌려주고 남은 건 364일 전·어제
  - `test_purge_keeps_digests_and_access_log`: 오래된 digests·access_log 행이 그대로
  - `test_purge_loops_over_batches`: 오래된 메시지 5건, `batch=2` → 5 반환, 남은 오래된 메시지 0
  - `test_purge_nothing_returns_zero`
  - `test_slack_notifier_posts_to_channel`: 가짜 client가 받은 channel·text 확인, True
  - `test_slack_notifier_failure_falls_back`: `chat_postMessage`가 `SlackApiError`를 던지면 False, fallback(가짜)이 "알림 전송 실패" 문구와 원문을 받음
  - `test_notifier_from_settings`: 채널이 없으면 `LogNotifier`, 채널+토큰이면 `SlackNotifier`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_retention.py tests/test_notify.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — `.venv/bin/pytest -q` → 전체 PASS
- [ ] **Step 5: 커밋** — `Add message retention purge and ops notifier`

### Task 3: 매일 작업과 주간 작업

**Files:**
- Create: `src/meeting/jobs.py`
- Modify: `src/meeting/__main__.py` (기존 `_collector`, `_run`, `_run_digest`를 `jobs.py`에서 쓰도록 공용화)
- Test: `tests/test_jobs.py`

**Interfaces:**
- Consumes: `run_collection` (1단계, `ChannelReport(channel_id, saved, deleted, error)`), `run_digest` (2단계, `DigestResult(week_start, digest_id, notion_page_id, failed_threads)`, `LLMUnavailable`), Task 1·2의 함수
- Produces:
  - `configured_platforms(settings) -> list[str]` — Global Constraints의 순서와 조건
  - `@dataclass JobOutcome(status: str, summary: str)` — status는 `ok | warning | deferred | failed`
  - `daily_job(sessions, settings, *, now, collector_for: Callable[[str], Collector], notifier: Notifier) -> JobOutcome`
    - `start_run(DAILY)` → 플랫폼마다 `run_collection` (수집기 생성이나 실행이 예외를 던지면 그 플랫폼만 실패로 셈) → `purge_expired_messages` → `finish_run`
    - 채널 오류가 하나라도 있으면 `warning`, 플랫폼 전체가 실패하면 `failed`. 이때만 알림: `"[회의 자료] 매일 수집: <플랫폼> '<채널 이름>' 오류: <오류>"` 줄들(채널 이름은 `channels.name`)
    - 요약 예: `"slack 저장 120건(채널 3개), discord 저장 4건(채널 1개, 오류 1), 보관 기간 정리 15건"`
  - `digest_job(sessions, settings, *, now, week_start: date | None, llm, publisher, notifier, attempt: int = 1) -> JobOutcome`
    - `run_digest`가 `LLMUnavailable`이면: `attempt <= digest_max_retries`이면 `deferred` + 알림 "사내 LLM 서버에 연결할 수 없어 주간 자료를 미룹니다 (N/최대 회 재시도 예정)", 아니면 `failed` + 알림 "재시도 N회 모두 실패"
    - 다른 예외면 `failed` + 알림. 성공 시 `failed_threads > 0`이면 `warning`, 아니면 `ok`. 성공하면 Notion 페이지가 있을 때 "주간 자료를 게시했습니다 (<week_start> 주)" 알림(본문은 넣지 않음)
    - 모든 경우 `job_runs`에 DIGEST로 기록
  - `week_of(now: datetime) -> date` — 한국 시간 기준으로 그 주 월요일 (재시도 때 같은 주를 넘기기 위해 스케줄러가 씀)

- [ ] **Step 1: 실패하는 테스트 작성** (가짜 수집기, `tests/fakes.py`의 가짜 LLM, 기록용 가짜 알림기 사용)
  - `test_configured_platforms`: 토큰 조합별 결과, Discord는 서버 ID가 없으면 빠짐
  - `test_daily_job_collects_each_platform_then_purges`: 가짜 수집기 2개 → 둘 다 실행, 오래된 메시지가 지워짐, 상태 `ok`, 알림 없음, `job_runs`에 ok 1건
  - `test_daily_job_channel_error_warns_with_channel_name`: 채널 1개가 오류 → `warning`, 알림에 채널 이름과 오류가 있고 메시지 본문은 없음
  - `test_daily_job_platform_crash_does_not_stop_others`: 첫 플랫폼의 수집기 생성이 예외 → 다음 플랫폼과 정리는 실행, 상태 `warning`
  - `test_daily_job_survives_notifier_failure`: 알림기가 False를 돌려줘도 `job_runs`가 기록됨
  - `test_digest_job_llm_down_defers_then_fails`: `attempt=1` → `deferred`, `attempt=4`(최대 3) → `failed`, 외부 주소 호출 없음
  - `test_digest_job_success_and_warning`: 성공 → `ok`와 게시 알림, 실패 스레드가 있으면 `warning`
  - `test_week_of_uses_korea_time`: `2026-12-20 16:00 UTC`(= 12-21 월요일 01:00 KST) → `2026-12-21`; `2026-12-19 03:00 UTC`(토요일) → `2026-12-14`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_jobs.py -q` → FAIL
- [ ] **Step 3: 구현** — `__main__.py`의 기존 동작과 출력은 그대로 둔다(기존 CLI 테스트가 통과해야 함).
- [ ] **Step 4: 통과 확인** — `.venv/bin/pytest -q` → 전체 PASS
- [ ] **Step 5: 커밋** — `Add daily and weekly jobs with failure alerts`

### Task 4: 스케줄러와 명령어

**Files:**
- Create: `src/meeting/scheduler.py`
- Modify: `src/meeting/__main__.py`
- Test: `tests/test_scheduler.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: Task 3의 `daily_job`, `digest_job`, `week_of`
- Produces:
  - `KST = ZoneInfo("Asia/Seoul")`
  - `build_scheduler(settings, *, run_daily: Callable[[], None], run_digest: Callable[[date, int], None], scheduler=None) -> BaseScheduler` — `CronTrigger.from_crontab(expr, timezone=KST)`로 작업 id `daily`, `digest` 등록. 옵션은 Global Constraints대로. `scheduler`를 넘기지 않으면 `BlockingScheduler(timezone=KST)`
  - 주간 작업은 실행 시점의 `week_of(now)`와 `attempt=1`로 `run_digest`를 부른다.
  - `schedule_retry(scheduler, settings, *, week_start, attempt, now)` — `now + digest_retry_minutes`에 `DateTrigger`로 `run_digest(week_start, attempt)`를 한 번 등록(id `digest-retry`, `replace_existing=True`)
  - CLI: `python -m meeting scheduler` (시작 시 "스케줄러 시작: 수집 <cron>, 주간 자료 <cron> (Asia/Seoul)" 출력 후 대기), `python -m meeting daily` (매일 작업을 한 번 실행, 실패·경고면 종료 코드 1)
  - 주간 작업이 `deferred`를 돌려주면 `schedule_retry(attempt+1)`

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_jobs_registered_in_korea_time`: `BackgroundScheduler(timezone="UTC")`를 넘겨 등록만 하고, `daily` 트리거의 `get_next_fire_time(None, 2026-12-20 00:00 UTC)`가 `2026-12-20 18:00 UTC`(= 21일 03:00 KST)
  - `test_digest_trigger_is_friday_16_kst`: `2026-12-20 00:00 UTC` 다음 실행이 `2026-12-25 07:00 UTC`
  - `test_job_options_prevent_overlap`: 두 작업 모두 `max_instances == 1`, `coalesce is True`, `misfire_grace_time == 3600`
  - `test_custom_cron_from_settings`: `schedule_collect_cron="30 2 * * *"`가 반영됨
  - `test_deferred_digest_schedules_retry_for_same_week`: 가짜 `run_digest`가 deferred를 내도록 만든 래퍼 → `digest-retry` 작업이 60분 뒤, 인자가 `(같은 week_start, 2)`
  - `test_cli_daily_runs_job`(`tests/test_cli.py`): `meeting.jobs.daily_job`을 가짜로 바꿔 호출되고, `warning`이면 종료 코드 1
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_scheduler.py tests/test_cli.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — `.venv/bin/pytest -q` → 전체 PASS
- [ ] **Step 5: 커밋** — `Add Korea-time scheduler and daily command`

### Task 5: 관리 화면의 자동 실행 기록

**Files:**
- Modify: `src/meeting/webapp/views.py`, `src/meeting/job_runs.py`
- Test: `tests/test_job_runs.py`

**Interfaces:**
- Consumes: Task 1의 `recent_runs`, `last_run`
- Produces:
  - `job_health_warnings(session, now: datetime) -> list[str]` (`job_runs.py`)
    - 성공(`ok`·`warning`)한 매일 작업이 없거나 26시간보다 오래됐으면 "매일 수집이 26시간 넘게 성공하지 않았습니다. 스케줄러 컨테이너를 확인하세요."
    - 주간 작업(상태 무관)이 없거나 8일보다 오래됐으면 "주간 자료 작업이 8일 넘게 실행되지 않았습니다."
    - `running` 상태로 6시간 넘게 남은 기록이 있으면 "끝나지 않은 작업이 있습니다: <job> (<시작 시각 KST>)"
  - 관리 화면 "자동 실행 기록" 절: 경고(`st.warning`) 후 최근 20건 표(작업, 시작·종료 KST, 상태, 요약)

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_health_warns_when_no_runs`: 기록이 없으면 경고 2개
  - `test_health_ok_with_recent_runs`: 어제 daily ok, 3일 전 digest deferred → 경고 없음
  - `test_health_warns_on_stale_daily`: 마지막 daily ok가 27시간 전(그 뒤 failed만 있음) → 매일 수집 경고
  - `test_health_warns_on_stuck_running`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_job_runs.py -q` → FAIL
- [ ] **Step 3: 구현** — 화면은 기존 `admin_view`의 마지막 절로 추가
- [ ] **Step 4: 통과 확인** — `.venv/bin/pytest -q` → 전체 PASS. 개발 모드로 Streamlit을 띄워 관리 화면에 경고와 표가 나오는지 브라우저로 확인
- [ ] **Step 5: 커밋** — `Show job run history and health warnings in admin screen`

### Task 6: 배포 파일과 운영 안내

**Files:**
- Create: `Dockerfile`, `.dockerignore`, `compose.prod.yml`
- Modify: `docs/setup.md`, `README.md`

**Interfaces:**
- Consumes: Task 4의 `scheduler` 명령
- Produces:
  - `Dockerfile`: `python:3.13-slim`, `pip install .`, 작업 폴더 `/app`, `TZ` 설정 없음(코드가 한국 시간을 씀), 사용자 비루트
  - `compose.prod.yml`: `mysql`(8.4, 1단계 Compose와 같은 utf8mb4·ngram 설정, 비밀번호는 `${MYSQL_ROOT_PASSWORD:?}`, 포트 외부 공개 안 함), `webapp`(`streamlit run src/meeting/webapp/app.py --server.port 8501`, 헬스체크 `/_stcore/health`, `.streamlit/secrets.toml` 읽기 전용 마운트), `scheduler`(`python -m meeting scheduler`, `restart: unless-stopped`), `migrate`(프로필 `tools`, `python -m meeting migrate`). 앱 컨테이너는 `env_file: .env`, `MEETING_DATABASE_URL`은 `mysql` 호스트를 가리킨다.
  - `.dockerignore`: `.env`, `.streamlit/secrets.toml`, `.venv`, `.git`, `.superpowers`, `__pycache__`
  - `docs/setup.md` 14절 "운영 배포와 자동 실행": 준비물, `docker compose -f compose.prod.yml --profile tools run --rm migrate`, `up -d`, 운영 채널 만들고 봇 초대, Slack 앱에 `chat:write` 권한 추가 후 재설치, `.env` 새 설정, 수동 점검(`docker compose ... exec scheduler python -m meeting daily`), **2주 연속 자동 실행 확인 방법**(관리 화면 "자동 실행 기록"에 매일 ok/warning 14건, 금요일 digest 2건), 보관 기간 설명, 백업 권장(`mysqldump`, 정책은 사내 결정)
  - 3·10·11·13절의 "5단계에서 붙입니다" 문장을 14절 안내로 바꾼다. README 상태를 "1~5단계"로, 5단계 계획 링크 추가

- [ ] **Step 1: 설정 검사** — `docker compose -f compose.prod.yml config`를 실행할 수 있으면 실행해 문법 확인(이 환경에 Docker가 없으면 `python -c "import yaml; yaml.safe_load(open('compose.prod.yml'))"`로 YAML 문법만 확인하고 원장에 기록)
- [ ] **Step 2: 이미지 없이 진입점 확인** — `.venv/bin/python -m meeting scheduler --help`와 `.venv/bin/python -m meeting daily --help`가 도움말을 출력
- [ ] **Step 3: 전체 테스트** — `.venv/bin/pytest -q` → 전체 PASS
- [ ] **Step 4: 커밋** — `Add production compose, Dockerfile and operations guide`

## 알려진 한계 (계획 단계에서 정한 것)

- 스케줄러가 꺼져 있던 동안 놓친 실행은 자동으로 따라잡지 않는다. 관리 화면 경고로 알아채고 `daily`나 `digest` 명령으로 직접 돌린다.
- 스케줄러 자체가 죽으면 알림을 보낼 주체가 없다. 관리 화면 경고가 유일한 신호다.
- 보관 기간이 지나 지워진 메시지에 연결된 사람·계정 정보(`people`, `identities`)는 남는다.
- 백업은 만들지 않는다. 사내 백업 정책에 따른다.
- 이 환경에는 Docker가 없어서 이미지 빌드와 Compose 실행은 사내에서 확인해야 한다.
