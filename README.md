# The_meeting

Slack · Notion · Discord 대화를 모아 **매주 회의 자료를 자동으로 만들고**, **누가 언제 무슨 말을 했는지** 찾아보는 사내 시스템입니다.

Python 3.11+ · MySQL 8 · SQLAlchemy / Alembic · FastAPI · React / TypeScript / Vite (Node.js 24로 빌드) · APScheduler · 사내 LLM(OpenAI 호환 서버)

**목차:** [할 수 있는 일](#할-수-있는-일) · [파이프라인 구조](#파이프라인-구조) · [DB 구조](#db-구조) · [주요 로직과 핵심 코드](#주요-로직과-핵심-코드) · [실행 방법](#실행-방법) · [문서](#문서) · [현재 상태](#현재-상태)

## 할 수 있는 일

- **수집:** Slack·Discord 공개 채널과 스레드, Notion 공유 페이지의 댓글과 생성·수정 기록. 매일 03:00에 자동으로 모읍니다.
- **조회:** 사람·기간·플랫폼·채널·한국어 키워드로 찾고(최신순 최대 500건), 그 결과를 CSV로 내려받습니다. Slack으로 로그인하고, 허락받은 사람만 볼 수 있습니다.
- **관리:** 수집할 채널, 권한, 계정 연결, 조회 기록, 자동 실행 기록
- **주간 회의 자료 (선택):** 사내 LLM으로 요약해 금요일 16:00에 자료를 만들고, 게시용 토큰과 데이터베이스 ID를 설정했으면 Notion에 올립니다. LLM이 없으면 `MEETING_SCHEDULE_DIGEST_CRON=`처럼 비워서 끄고 수집과 조회만 쓸 수 있습니다.
- **운영:** Docker Compose 배포, 실패하면 Slack 알림(봇 토큰, 운영 채널 ID, `chat:write` 권한 필요. [setup.md 14절](docs/setup.md)), 매일 DB 백업(Google Cloud 구성), 메시지 보관 기간 1년

## 파이프라인 구조

```mermaid
flowchart LR
    S[Slack] --> C
    D[Discord] --> C
    N[Notion] --> C
    C["수집기<br/>collectors/"] -->|공통 Message| R["수집 실행기<br/>runner.py"]
    R -->|계정을 사람과 연결| DB[(MySQL)]
    DB --> W["조회·관리 화면<br/>webapp/"]
    DB --> G["주간 자료 생성<br/>digest/"]
    G <-->|요약| L["사내 LLM<br/>llm.py"]
    G -->|저장| DB
    G -->|게시| P[Notion 주간 자료]
    T["스케줄러<br/>scheduler.py"] -.->|매일 03:00| R
    T -.->|금요일 16:00| G
```

1. **수집:** 플랫폼마다 다른 응답을 수집기가 공통 `Message` 형식으로 바꿉니다.
2. **저장:** 작성자 계정을 사람과 연결하고, 새 글과 수정, Slack·Discord의 삭제를 DB에 반영합니다.
3. **활용:** 화면에서 검색하거나, 한 주의 대화를 LLM으로 요약해 회의 자료로 만듭니다.

| 위치 (기본 경로는 `src/meeting/`) | 역할 |
|---|---|
| `collectors/` | Slack, Discord, Notion 수집기 |
| `domain.py` | 플랫폼에 상관없이 쓰는 `Message` 등 공통 형식 |
| `runner.py` | 채널별 수집, 저장, 삭제 표시, 커서 갱신 |
| `identity.py` | 플랫폼 계정을 이메일 기준으로 한 사람에 연결 |
| `messages.py` | 메시지 저장과 한국어 검색 |
| `digest/` | 스레드 묶기, 요약, 주제 분류, Notion 게시 |
| `llm.py` | 사내 LLM 클라이언트 (외부 주소 차단) |
| `jobs.py`, `scheduler.py` | 매일·매주 작업, 재시도, 실패 알림 |
| `retention.py` | 보관 기간이 지난 메시지 삭제 |
| `auth.py`, `webapp/` | 로그인·권한, FastAPI API와 정적 파일 제공 |
| 저장소 루트의 `frontend/` | React 조회·주간 자료·관리 화면 |
| `db/` | 테이블 정의, 접속, Alembic 마이그레이션 |

## DB 구조

```mermaid
erDiagram
    people |o--o{ identities : "계정 연결"
    people ||--o{ access_log : "조회·변경 기록"
    identities ||--o{ messages : "작성"
    channels ||--o{ messages : "포함"
    channels ||--o| collection_state : "수집 위치"

    people {
        bigint id PK
        varchar email UK
        varchar name
        enum role "none, viewer, admin"
    }
    identities {
        bigint id PK
        enum platform "slack, discord, notion"
        varchar external_id "플랫폼 계정 ID"
        bigint person_id FK "비어 있을 수 있음"
        boolean linked_manually "관리자가 직접 연결"
    }
    channels {
        bigint id PK
        enum platform
        varchar external_id
        varchar name
        boolean enabled "켠 채널만 수집"
    }
    messages {
        bigint id PK
        enum platform "slack, discord, notion"
        varchar source_id "플랫폼 원본 ID"
        bigint channel_id FK
        bigint identity_id FK
        varchar thread_key
        enum kind "message, reply, comment, page_edit"
        mediumtext body "ngram 전문 검색"
        json raw "원본 응답 또는 일부 정보"
        datetime created_at "UTC"
        boolean deleted "원본에서 삭제됨"
    }
    collection_state {
        bigint channel_id PK, FK
        varchar cursor_value "마지막 성공 시각"
        text last_error
    }
    access_log {
        bigint id PK
        bigint person_id FK
        varchar action
        json params
    }
    digests {
        bigint id PK
        date week_start UK
        mediumtext content_md
        varchar notion_page_id
    }
    job_runs {
        bigint id PK
        varchar job
        enum status "running, ok, warning, deferred, failed"
        varchar summary
    }
```

주요 컬럼만 적었습니다. 전체 정의는 [tables.py](src/meeting/db/tables.py)와 [마이그레이션](src/meeting/db/migrations/versions/)에 있습니다.

- **중복 방지:** `messages`는 `(platform, source_id)`, `identities`와 `channels`는 `(platform, external_id)`, `digests`는 `week_start`가 유일합니다. 다시 수집하거나 자료를 다시 만들어도 행이 늘지 않습니다.
- **한국어 검색:** `messages.body`에 ngram 전문 검색 인덱스가 있어 "배포"로 "배포일정"을 찾습니다.
- **시각:** DB에는 UTC로 저장하고 화면과 주간 자료에서는 한국 시간으로 보여줍니다.

## 주요 로직과 핵심 코드

코드는 이해에 필요한 부분만 잘라 왔습니다. `# ...`은 생략한 부분입니다.

### 1. 수집: 최근 구간을 다시 훑기

처음에는 최근 30일을 가져옵니다. 그다음부터는 마지막 수집 시각과 7일 전 중 **더 이른 때**부터 다시 읽어, 늦게 수정되거나 삭제된 글도 반영합니다.

[runner.py](src/meeting/runner.py)

```python
cursor = _read_cursor(session, channel_id)
rescan_from = now - timedelta(days=rescan_days)
oldest = min(cursor, rescan_from) if cursor else now - timedelta(days=initial_backfill_days)
# ...
result = collector.collect(external_id, oldest, follow)
# ...
saved = upsert_messages(session, channel_id, rows)
deleted = mark_missing_deleted(session, channel_id, oldest,
                               {m.source_id for m in result.messages}, result.scanned_threads)
_write_state(session, channel_id, now, None)
```

채널마다 트랜잭션이 따로라서 한 채널이 실패해도 나머지는 계속 수집합니다. 실패한 채널은 커서를 옮기지 않으므로 다음 수집 때 빠진 구간부터 다시 읽습니다.

### 2. 저장: 여러 번 수집해도 한 건

같은 메시지가 다시 들어오면 새로 넣지 않고 내용만 갱신합니다.

[messages.py](src/meeting/messages.py)

```python
stmt = insert(messages).values(values[i:i + UPSERT_BATCH])
session.execute(stmt.on_duplicate_key_update(
    body=stmt.inserted.body, edited_at=stmt.inserted.edited_at, raw=stmt.inserted.raw,
    permalink=stmt.inserted.permalink, deleted=False,
))
```

Slack·Discord에서 다시 훑은 구간에 보이지 않는 글은 지우지 않고 `deleted`로 표시해 검색과 요약에서 뺍니다. 답글은 실제로 확인한 스레드만 판정합니다. Notion 댓글과 생성·수정 기록은 원본이 사라져도 그대로 둡니다.

### 3. 계정 연결: 플랫폼이 달라도 한 사람

이메일이 같은 계정은 한 사람(`people`)으로 묶습니다. 관리자가 직접 연결하거나 해제한 계정은 자동 연결이 덮어쓰지 않습니다.

[identity.py](src/meeting/identity.py)

```python
values["person_id"] = case(
    (identities.c.linked_manually, identities.c.person_id), else_=person_id)
```

Discord처럼 이메일을 알 수 없는 계정은 관리 화면에서 연결합니다.

### 4. 한국어 검색

한글처럼 ASCII가 아닌 문자가 들어간 2글자 이상 단어는 ngram 전문 검색을, 1글자 단어나 영문·숫자 단어는 `LIKE`를 씁니다. ngram 파서가 불용어(`a`, `on` 등)가 든 토큰을 버려서 `api` 같은 단어를 놓치기 때문입니다.

[messages.py](src/meeting/messages.py)

```python
if len(term) >= 2 and not term.isascii():
    long_terms.append(f'+"{term}"')
else:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    conds.append(messages.c.body.like(f"%{escaped}%", escape="\\"))
```

### 5. 주간 자료: 근거 없는 요약은 버리기

스레드별 요약 → 비슷한 주제끼리 묶기 → DB 저장 → Notion 게시(설정 시) 순서로 만듭니다. 이번 주 월요일 0시부터 실행 시각까지 **DB에 수집된** 대화가 대상이고, 답글의 원글이 그 전에 있으면 함께 넣습니다. 자료를 만들기 직전에 따로 수집하지는 않으므로, 기본 일정에서는 금요일 03:00 수집 뒤의 대화가 빠집니다.

LLM은 항목마다 근거 메시지 ID(`refs`)를 내야 하고, 입력에 없는 ID를 대면 그 항목을 버립니다.

[digest/summarize.py](src/meeting/digest/summarize.py)

```python
def refs(self, raw) -> tuple[str, ...] | None:
    refs = _norm_refs(raw)
    if refs is None or not set(refs) <= self.allowed:
        return None
    return refs
```

ID가 실제로 있는지만 확인하며, 요약 내용이 맞는지는 원문 링크로 사람이 확인해야 합니다.

### 6. 대화를 외부 LLM으로 보내지 않기

알려진 외부 LLM 도메인을 먼저 막고, `localhost`, 사설 IP, 등록한 사내 도메인만 허용합니다. LLM 서버가 꺼져 있으면 스케줄러의 주간 작업은 기본 60분 간격으로 최대 3번 다시 시도하고, 직접 실행한 `digest` 명령은 재실행을 예약하지 않고 오류로 끝납니다. 어느 쪽도 외부 API로 대신 보내지 않습니다.

[llm.py](src/meeting/llm.py)

```python
if any(_under(host, d) for d in EXTERNAL_LLM_DOMAINS):
    raise ValueError(f"외부 LLM 주소는 사용할 수 없습니다 (사내 모델만 사용): {host}")
if host == "localhost":
    return
# ...
if ip is not None and (ip.is_private or ip.is_loopback) and not ip.is_global:
    return
if ip is None and any(_under(host, d) for d in allowed_domains):
    return
# ... 그 밖의 주소는 ValueError
```

### 7. 권한: 바꾸는 순간 다시 확인

회사 Slack 워크스페이스의 인증된 이메일로만 로그인할 수 있고, 조회자와 관리자만 화면을 봅니다. 관리자가 설정을 바꿀 때는 DB의 현재 권한을 잠그고 다시 확인해, 회수된 권한으로 열어 둔 화면에서는 바꿀 수 없습니다.

[auth.py](src/meeting/auth.py)

```python
if role is not Role.ADMIN or actor_id is None or session.scalar(
    select(people.c.role).where(people.c.id == actor_id, people.c.is_active).with_for_update()
) != Role.ADMIN:
    raise PermissionError("활성 관리자만 변경할 수 있습니다")
```

단, `MEETING_ADMIN_EMAILS`에 있는 사람은 화면에서 권한을 낮춰도 다음 접속 때 다시 관리자가 됩니다. 회수하려면 이 설정에서도 빼고 앱을 다시 시작하세요.

검색과 CSV 내려받기는 `access_log`에 남습니다.

## 실행 방법

아래는 Linux·macOS 기준이며, Windows에서는 Git Bash에서 실행하고 `.venv/bin/` 대신 `.venv/Scripts/`를 쓰세요.

```bash
# 1. 설정 파일 만들기 (-n: 이미 있으면 덮어쓰지 않음)
cp -n .env.example .env
```

여기서 [docs/setup.md 1절](docs/setup.md)에 따라 Slack 앱을 만들고, 수집할 채널에 봇을 초대한 뒤 `.env`를 채우세요. 값에 `$`나 `#`가 있으면 작은따옴표로 감싸세요.

### 로컬 첫 실행

`.env`에 DB 주소, Slack 토큰, 워크스페이스 도메인과 ID를 입력합니다. 빈 DB에서 관리 화면을 열려면 개발용 로그인 이메일이 관리자 목록에 있어야 합니다. 아래 예제는 `MEETING_ADMIN_EMAILS='["admin@example.com"]'`을 사용합니다. 주소를 바꾸면 아래 `MEETING_DEV_LOGIN_EMAIL`도 맞추세요.

```bash
# 2. DB (이미 쓰는 MySQL 8이 있으면 첫 줄 생략)
docker compose up -d --wait mysql
python -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python -m meeting migrate

# 3. 채널 목록을 가져온 뒤, 관리 화면에서 수집할 채널 켜기
.venv/bin/python -m meeting sync-channels slack
npm --prefix frontend ci && npm --prefix frontend run build
MEETING_ENV=dev MEETING_DEV_LOGIN_EMAIL=admin@example.com .venv/bin/uvicorn meeting.webapp.server:create_app --factory --port 8501
```

http://127.0.0.1:8501 에서 **관리 → 수집 채널**을 열어 채널을 켜세요.

```bash

# 4. 다른 터미널에서: 지금 한 번 수집하고, 자동 실행 켜기
.venv/bin/python -m meeting collect slack
.venv/bin/python -m meeting scheduler
```

개발할 때는 서버와 `npm --prefix frontend run dev`를 각각 실행합니다. Slack 로그인 없이 실행하는 방법은 [docs/setup.md 5절](docs/setup.md)에 있습니다.

### HTTPS 운영 실행

[사내 서버 설치 안내 14절](docs/setup.md#14-운영-배포와-자동-실행)에 따라 HTTPS 프록시와 `MEETING_ENV=prod`를 사용합니다. 관리자 목록에는 실제 Slack 이메일을 넣습니다. 운영 로그인에는 `MEETING_SLACK_CLIENT_ID`, `MEETING_SLACK_CLIENT_SECRET`, `MEETING_SESSION_SECRET`(32자 이상), `MEETING_PUBLIC_URL`(HTTPS 주소에서 `/oauth2callback` 제외)이 필요합니다.

| `python -m meeting` 명령 | 하는 일 |
|---|---|
| `db-check` | DB 접속, 암호화, 한국어 검색 확인 |
| `collect slack` | 켜진 채널 수집 (`discord`, `notion`도 가능) |
| `daily` | 매일 작업(수집, 보관 기간 정리)을 지금 한 번 실행 |
| `digest` | 이번 주 회의 자료 만들기 (`--no-publish`: DB에만 저장) |
| `scheduler` | 매일·매주 작업 자동 실행 |

## 문서

| 문서 | 내용 |
|---|---|
| [docs/google-cloud.md](docs/google-cloud.md) | Google Cloud VM에 설치하기 |
| [docs/setup.md](docs/setup.md) | 토큰 발급, 화면 사용법, 사내 서버 설치 |
| [설계 문서](docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md) | 구조와 결정 사항 |
| [docs/superpowers/plans/](docs/superpowers/plans/) | 단계별 구현 계획 (기록) |

## 현재 상태

2026-12-28에 Google Cloud VM을 React 화면으로 전환했고, 시험용 Slack으로 로그인, 관리 화면, 수집이 되는 것을 확인했습니다. LLM이 없어 주간 자료는 꺼 두었습니다. 같은 날 백업을 임시 DB에 되살려 운영 DB와 건수가 같은 것도 확인했습니다. 2주 연속 자동 실행 확인이 남아 있고, 실제 사내 대화는 보안·개인정보 담당자의 승인 뒤에 연결합니다.
