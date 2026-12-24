# 사내 회의 자료 자동화 시스템 — 설계 문서

- 작성일: 2026-12-20
- 상태: 승인 대기 (미정 사항 없음)
- 표기: **[결정]** = 사용자가 정한 것, **[제안]** = 설계자가 정한 기본값(바꿀 수 있음), **[미정]** = 사용자 확인이 필요한 것

---

## 1. 목적과 배경

팀의 논의가 Slack, Notion, Discord에 흩어져 있어서 매주 회의를 준비할 때마다 사람이 직접 찾아 모아야 한다.
이 시스템은 세 도구의 대화를 Python 파이프라인으로 한곳에 모아서 두 가지를 제공한다.

1. **주간 회의 자료 자동 생성**: 한 주의 논의를 주제별로 요약하고, 결정 사항과 미해결 이슈, 담당자별 할 일을 정리해 Notion에 게시한다.
2. **사람별 발언 조회**: "누가, 언제, 어디서, 무슨 말을 했는지"를 사람·기간·채널·키워드로 바로 찾아본다.

성공 기준:
- 회의 담당자가 자료를 따로 만들지 않고, 자동 생성된 Notion 페이지로 회의를 시작할 수 있다.
- 요약의 모든 문장을 원문 메시지 링크로 확인할 수 있다.
- 특정 인물의 특정 기간 발언을 1분 안에 찾을 수 있다.

## 2. 목표 / 비목표 / 실패 조건

**목표**
- Slack, Notion, Discord 세 곳의 데이터 수집 **[결정]**
- 매일 증분 수집, 매주 회의 자료 자동 생성
- 같은 사람의 여러 플랫폼 계정을 하나의 인물로 통합
- 사내망 전용 조회 화면

**비목표**
- Microsoft Teams 연동 (사용하지 않음) **[결정]**
- 실시간 수집 (24시간 봇 상주). 나중에 추가할 수 있는 구조만 남긴다.
- 메시지 작성이나 답장 같은 쓰기 기능. 결과물을 Notion에 게시하는 것만 쓴다.
- 직원 개인 평가용 지표 (발언 수 순위 등)

**실패 조건 (기술적으로 작동해도 실패로 보는 경우)**
- 직원이 모르는 사이에 DM이나 비공개 채널이 수집된다.
- 요약에 원문에 없는 내용이 들어가고 출처를 확인할 수 없다.
- 한글이 깨지거나 검색이 부정확해서 사람들이 결국 원래 도구에서 다시 찾는다.

## 3. 제약 조건

- 언어: Python **[결정]**
- DB: MySQL **[결정]**. 버전은 8.4 LTS 권장 **[제안]** (8.0은 2026년 4월 지원 종료)
  - 2026-12-20에 MySQL 8.0.46으로 ngram 한국어 전문 검색, `ON DUPLICATE KEY UPDATE`, JSON 컬럼, SQLAlchemy+PyMySQL 접속을 직접 테스트해 확인함
  - **문자셋은 서버, DB, 접속 문자열 모두 `utf8mb4`여야 한다.** 테스트에서 접속 문자셋이 latin1이면 한글이 깨진 채 저장되고 검색과 조회가 틀리게 나왔다.
- 요약 모델: **사내에 설치한 모델만 사용한다 [결정]**. 외부 LLM API(Claude, OpenAI 등)는 쓰지 않는다.
- 저장과 실행 위치: **Google Cloud 서울 리전의 VM 한 대(MySQL 포함) [결정, 2026-12-22]**. 원래 원칙은 "대화 내용은 사내 서버 밖으로 나가지 않는다"였으나, 이 결정으로 대화 원문과 백업이 Google Cloud(국내 리전)에 저장된다. 운영 전에 보안·개인정보 담당자의 승인이 필요하다. 요약은 계속 사내 모델만 쓴다. 같은 날 Oracle Cloud로 정했다가 무료 VM 자리가 없어 바꿨다. 구성은 `docs/superpowers/plans/2026-12-22-google-cloud-deploy.md`를 따른다.
- 개인정보: 직원 대화를 수집하므로 수집 범위 공지, 보관 기간, 열람 권한을 정해야 한다 (6장).
- API 제약
  - Slack: 봇이 초대된 채널만 읽을 수 있음. `conversations.history`는 Tier 3 수준 속도 제한.
  - Discord: 메시지 본문을 읽으려면 개발자 포털에서 **Message Content Intent**를 켜야 함.
  - Notion: 초당 약 3건 요청 제한. 연동(integration)이 공유된 페이지와 데이터베이스만 읽을 수 있음.

## 4. 접근 방식 비교

| 방식 | 내용 | 장점 | 단점 |
|---|---|---|---|
| 1. Notion 중심형 | 메시지를 전부 Notion DB에 저장하고, 사람별 뷰로 조회 | 새 화면 없음 | 데이터가 많아지면 느림, API 속도 제한, 한국어 검색 약함 |
| **2. DB + Python 조회 화면** | MySQL에 저장, 매일 배치 수집, 주간 자료는 Notion에 게시, 조회는 Streamlit 화면 | 전부 Python, 빠르고 검색이 자유로움 | 조회 화면용 사내 서버가 하나 필요 |
| 3. 실시간 봇형 | 봇이 메시지를 받는 즉시 저장 | 항상 최신 | 24시간 운영과 장애 대응 부담, 주간 회의 용도에는 과함 |

**선택: 2번 [결정]**. 회의 자료는 이미 쓰는 Notion에서 보고, Notion이 약한 "누가 뭐라고 했는지 찾기"는 전용 화면이 맡는다.
DB는 PostgreSQL 대신 MySQL을 쓴다 **[결정]**.

## 5. 전체 구조

```
 ┌─────────┐ ┌─────────┐ ┌─────────┐
 │  Slack  │ │ Discord │ │ Notion  │
 └────┬────┘ └────┬────┘ └────┬────┘
      │ 매일 새벽 배치 (증분 수집)
 ┌────▼───────────▼───────────▼────┐
 │  collectors/ (플랫폼별 커넥터)    │
 │  → 공통 Message 형식으로 변환     │
 └───────────────┬─────────────────┘
                 ▼
 ┌─────────────────────────────────┐
 │  MySQL 8.4 (utf8mb4, ngram 검색) │
 └──────┬──────────────────┬───────┘
        │ 매주 1회           │ 수시 조회
 ┌──────▼───────┐   ┌──────▼────────────┐
 │ digest/      │   │ webapp/ (Streamlit)│
 │ 주제 묶기+요약 │   │ 사람·기간·키워드 조회 │
 └──────┬───────┘   └───────────────────┘
        ▼
 Notion "주간 회의 자료" 페이지
```

### 5.1 수집기 (collectors)

모든 수집기는 같은 인터페이스를 따른다 **[제안]**.

```python
class Collector(Protocol):
    platform: str
    def fetch_since(self, channel: ChannelConfig, cursor: str | None) -> Iterator[RawMessage]: ...
    def to_message(self, raw: RawMessage) -> Message: ...
```

| 플랫폼 | 가져오는 것 | 사용 API | 작성자 정보 |
|---|---|---|---|
| Slack | 지정 공개 채널의 메시지와 스레드 답글 | `conversations.history`, `conversations.replies`, `users.info` | 이메일 포함 (`users:read.email` 권한) |
| Discord | 지정 채널의 메시지와 스레드 | REST `GET /channels/{id}/messages` (상주 봇 불필요) | 이메일 없음 → 수동 매핑 |
| Notion | 지정 페이지와 DB의 **댓글**, **페이지 생성·수정 기록** | `comments` 조회, `blocks/children`, 페이지 `last_edited_by` | 이메일 포함 (사용자 정보 권한) |

- Notion은 채팅이 아니므로 "댓글 1개 = 메시지 1건", "페이지가 새로 만들어지거나 수정됨 = 기록 1건(제목과 변경 요약)"으로 취급한다 **[제안]**.
- 증분 수집: 채널별 마지막 수집 시각(커서)을 `collection_state`에 저장하고 그 이후만 가져온다. 수정된 메시지를 반영하기 위해 최근 7일은 다시 훑는다 **[제안]**.
- 중복 방지: `(platform, source_id)` 유니크 키 + `INSERT ... ON DUPLICATE KEY UPDATE`.
- 속도 제한: 429 응답이 오면 `Retry-After`만큼 기다렸다가 재시도한다. Notion은 초당 3건 이하로 제한한다.

### 5.2 인물 통합

- `people` 테이블에 사내 이메일 기준으로 한 사람을 1행으로 둔다.
- `identities` 테이블이 플랫폼 계정을 사람에 연결한다.
- Slack과 Notion은 이메일로 자동 연결한다. Discord는 관리자가 조회 화면의 "계정 연결" 메뉴에서 직접 연결한다 **[제안]**.
- 연결되지 않은 계정은 "미확인 사용자"로 표시하고, 관리자 화면에 목록을 띄운다.

### 5.3 데이터베이스 스키마 (초안)

```sql
CREATE DATABASE meeting CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE people (
  id          BIGINT AUTO_INCREMENT PRIMARY KEY,
  email       VARCHAR(255) NOT NULL UNIQUE,
  name        VARCHAR(100) NOT NULL,
  team        VARCHAR(100),
  is_active   BOOLEAN NOT NULL DEFAULT TRUE,
  role        ENUM('none','viewer','admin') NOT NULL DEFAULT 'none'  -- 조회 화면 권한
);

CREATE TABLE access_log (
  id          BIGINT AUTO_INCREMENT PRIMARY KEY,
  person_id   BIGINT NOT NULL REFERENCES people(id),  -- 조회한 사람
  action      VARCHAR(50) NOT NULL,                   -- search, export_csv, ...
  params      JSON,                                   -- 검색 조건(대상 인물, 기간, 키워드)
  created_at  DATETIME(6) NOT NULL
);

CREATE TABLE identities (
  id           BIGINT AUTO_INCREMENT PRIMARY KEY,
  platform     ENUM('slack','discord','notion') NOT NULL,
  external_id  VARCHAR(100) NOT NULL,
  display_name VARCHAR(100),
  person_id    BIGINT NULL REFERENCES people(id),
  UNIQUE KEY uq_identity (platform, external_id)
);

CREATE TABLE channels (
  id           BIGINT AUTO_INCREMENT PRIMARY KEY,
  platform     ENUM('slack','discord','notion') NOT NULL,
  external_id  VARCHAR(100) NOT NULL,
  name         VARCHAR(200) NOT NULL,
  enabled      BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE KEY uq_channel (platform, external_id)
);

CREATE TABLE messages (
  id            BIGINT AUTO_INCREMENT PRIMARY KEY,
  platform      ENUM('slack','discord','notion') NOT NULL,
  source_id     VARCHAR(150) NOT NULL,          -- 플랫폼 원본 ID
  channel_id    BIGINT NOT NULL REFERENCES channels(id),
  identity_id   BIGINT NOT NULL REFERENCES identities(id),
  thread_key    VARCHAR(150) NULL,              -- 스레드 묶음
  kind          ENUM('message','reply','comment','page_edit') NOT NULL,
  body          MEDIUMTEXT NOT NULL,
  permalink     VARCHAR(500) NOT NULL,          -- 원문 링크
  raw           JSON,                           -- 원본 응답 보관
  created_at    DATETIME(6) NOT NULL,           -- UTC 저장
  edited_at     DATETIME(6) NULL,
  deleted       BOOLEAN NOT NULL DEFAULT FALSE,
  UNIQUE KEY uq_source (platform, source_id),
  KEY ix_identity_time (identity_id, created_at),
  KEY ix_channel_time (channel_id, created_at),
  FULLTEXT KEY ft_body (body) WITH PARSER ngram
) ENGINE=InnoDB;

CREATE TABLE collection_state (
  channel_id   BIGINT PRIMARY KEY REFERENCES channels(id),
  cursor_value VARCHAR(200),
  last_run_at  DATETIME(6),
  last_error   TEXT
);

CREATE TABLE digests (
  id            BIGINT AUTO_INCREMENT PRIMARY KEY,
  week_start    DATE NOT NULL UNIQUE,
  content_md    MEDIUMTEXT NOT NULL,
  notion_page_id VARCHAR(100),
  created_at    DATETIME(6) NOT NULL
);
```

- 시간은 UTC로 저장하고 화면에서 한국 시간(Asia/Seoul)으로 표시한다.
- MySQL 설정: `ngram_token_size=2` (기본값, 한국어에 적합), `character-set-server=utf8mb4`.
- 접속 문자열: `mysql+pymysql://user:pw@host/meeting?charset=utf8mb4`.

### 5.4 주간 회의 자료 생성 (digest)

1. 지난 7일(월 00:00 ~ 일 24:00 KST)의 메시지를 가져온다.
2. 스레드와 채널 단위로 묶어 "논의 덩어리"를 만든다.
3. 사내 LLM으로 덩어리마다 요약하고, 비슷한 주제끼리 합친다 (→ 5.4.1).
4. 최종 자료를 아래 형식으로 만든다. 각 항목 끝에 원문 링크를 단다.

```
# 주간 회의 자료 (2026-12-14 ~ 12-20)

## 1. 주요 논의
- 결제 모듈 배포 일정 → 수요일로 변경 (김민수, #dev) [원문]
## 2. 결정된 사항
## 3. 미해결 이슈 / 확인 필요
## 4. 담당자별 할 일
| 담당자 | 할 일 | 출처 |
## 5. 채널별 활동 요약
```

5. Notion "주간 회의 자료" 데이터베이스에 새 페이지로 게시하고, `digests`에 기록한다.
6. 같은 주를 다시 실행하면 새 페이지를 만들지 않고 기존 페이지를 갱신한다.

#### 5.4.1 사내 LLM 구성

- **사내 설치 모델만 사용 [결정]**.
- 서빙: 사내 GPU 서버에 **vLLM**(또는 소규모로 시작할 때는 Ollama)으로 띄우고, OpenAI 호환 API(`/v1/chat/completions`)로 부른다 **[제안]**. 코드에서는 `openai` 패키지에 `base_url`만 사내 주소로 지정하므로, 모델을 바꿔도 코드는 그대로다.
- 모델 선택 기준 **[제안]**: ① 한국어 요약 품질, ② **상업적 사용이 허용되는 라이선스**(일부 한국어 특화 모델은 연구용으로만 허용되므로 반드시 확인), ③ 보유 GPU에 올라가는 크기. 구현 1~2단계에서 실제 사내 대화 샘플로 후보 2~3개를 비교해 정한다.
- 하드웨어 기준 (대략): 7~9B급 모델은 24GB GPU 1장, 30B급은 48GB 이상(또는 4bit 양자화 시 24GB) 필요. 주간 자료는 일주일에 한 번 도는 배치 작업이라 응답 속도는 중요하지 않으므로, 작은 GPU로도 시간을 들여 처리할 수 있다.
- 작은 모델은 긴 입력에 약하므로, 한 번에 많이 넣지 않고 "스레드별 요약 → 주제별 합치기 → 최종 정리" 3단계로 나눠 처리한다 **[제안]**.
- 사내 모델 서버가 꺼져 있으면 주간 자료 생성을 미루고 운영 채널로 알린다. 외부 API로 대신 보내지 않는다.

환각 방지: 요약 프롬프트에 메시지 ID를 함께 넣고, 결과의 각 항목에 근거 메시지 ID를 반드시 달게 한다. 근거 ID가 없거나 존재하지 않는 항목은 버린다 **[제안]**.

### 5.5 조회 화면 (webapp)

> 아래는 초기 설계입니다. 현재 조회 화면과 로그인, 배포 방식은 [React 조회 화면 설계](2026-12-24-react-frontend-design.md)를 따릅니다.

```
┌───────────────────────────────────────────────┐
│ 사람 [김민수 ▾] 기간 [12/01~12/20] 채널 [전체 ▾] │
│ 키워드 [결제            ] [검색]                │
├───────────────────────────────────────────────┤
│ 12/18 14:02  Slack #dev                        │
│  결제 모듈 배포 일정은 다음주 수요일로 변경 [원문] │
│ 12/17 10:41  Notion 「결제 장애 회고」 댓글        │
│  결제 실패 로그 정리했습니다              [원문] │
└───────────────────────────────────────────────┘
```

- 기능: 사람·기간·채널·플랫폼·키워드 필터, 결과 CSV 내려받기, 지난 주간 자료 목록.
- 관리자 메뉴: 수집 채널 켜고 끄기, Discord 계정 연결, 수집 오류 확인.
- 접근: **팀장과 회의 담당자만 [결정]** (→ 5.5.1).

#### 5.5.1 로그인과 권한

- 권한은 두 가지다 **[제안]**.
  - `viewer`: 팀장, 회의 담당자. 수집된 모든 채널의 메시지를 조회하고, CSV로 내려받고, 주간 자료를 볼 수 있다.
  - `admin`: 시스템 관리자. viewer 권한에 더해 수집 채널 설정, 계정 연결, **권한 부여와 회수**를 할 수 있다.
  - 그 밖의 직원(`none`)은 로그인해도 "권한이 없습니다" 화면만 보인다.
- 로그인: Streamlit 내장 OIDC 로그인(`st.login`)에 **"Slack으로 로그인"**을 연결한다 **[제안]**. 전 직원이 Slack 계정을 가지고 있어서 별도 계정을 만들 필요가 없다. 사내에 Google Workspace나 Okta 같은 SSO가 있으면 그것으로 바꿔도 된다.
- 로그인한 이메일을 `people.role`과 대조해서 권한을 정한다. 첫 관리자는 설정 파일(`ADMIN_EMAILS`)로 지정하고, 이후 권한은 관리자 화면에서 부여한다.
- 사내망에서만 접속할 수 있게 한다 (방화벽 또는 사내 VPN). Google Cloud에서는 HTTPS 포트를 회사 공인 IP에만 연다.
- **조회 기록 [제안]**: 누가 누구의 발언을 언제 검색하고 내려받았는지 `access_log`에 남기고, 관리자 화면에서 볼 수 있게 한다. 열람 권한을 가진 사람이 소수인 만큼, 그 권한이 남용되지 않았다는 것을 확인할 수 있어야 직원들이 시스템을 믿을 수 있다.
- **주간 자료도 같은 사람만 [제안]**: Notion의 "주간 회의 자료" 데이터베이스는 팀장과 회의 담당자만 들어 있는 팀스페이스(또는 공유 설정이 제한된 페이지) 아래에 둔다. 조회 화면만 막고 Notion을 열어 두면 권한 제한이 의미가 없어지기 때문이다.

### 5.6 실행과 배포

- 사내 서버(또는 사내 클라우드 VM) 1대에 Docker Compose로 `mysql`, `webapp`, `scheduler` 3개 컨테이너를 띄운다 **[제안]**. LLM 서버(vLLM)는 GPU가 있는 사내 서버에 따로 둔다. GPU 서버가 같은 장비라면 컨테이너를 하나 더 추가한다.
- 스케줄 **[제안]**: 수집은 매일 03:00 KST, 주간 자료는 매주 금요일 16:00 KST (회의 요일에 맞게 설정에서 변경).
- 비밀값(Slack/Discord/Notion 토큰, LLM API 키, DB 비밀번호)은 `.env` 파일이나 사내 비밀 저장소에 두고 저장소에는 올리지 않는다.
- 수집이나 자료 생성이 실패하면 Slack 운영 채널로 알린다.

### 5.7 저장소 구조 (제안)

```
the_meeting/
  src/meeting/
    config.py          # 설정 (채널 목록, 스케줄)
    db/                # SQLAlchemy 모델, 마이그레이션(Alembic)
    collectors/        # slack.py, discord.py, notion.py
    identity.py        # 인물 통합
    digest/            # 묶기, 요약, Notion 게시
    webapp/            # Streamlit 화면
    scheduler.py       # APScheduler 또는 cron 진입점
  tests/
  docker-compose.yml
```

주요 라이브러리 **[제안]**: `slack_sdk`, `httpx`(Discord REST), `notion-client`, `SQLAlchemy 2` + `PyMySQL`, `Alembic`, `streamlit`, `openai`(사내 vLLM 호출용, 외부 전송 없음), `APScheduler`, `pytest`.

## 6. 개인정보와 권한

**[제안] 기본 원칙**
- DM, 그룹 DM, 비공개 채널은 수집하지 않는다. 관리자가 명시적으로 켠 공개 채널과 Notion 페이지만 수집한다.
- 수집 대상 채널에는 "이 채널은 회의 자료용으로 수집됩니다"라는 안내를 고정 메시지로 남긴다.
- 원본 메시지 보관 기간은 1년, 주간 자료는 무기한. 기간이 지난 메시지는 매일 자동 삭제한다.
- 원래 플랫폼에서 삭제된 메시지는 다음 수집 때 `deleted=TRUE`로 표시하고 화면과 요약에서 뺀다.

**결정된 사항**
1. 요약 모델 → **사내 설치 모델만 사용 [결정, 2026-12-20]** (5.4.1)
2. 조회 화면과 주간 자료 열람 → **팀장과 회의 담당자만 [결정, 2026-12-20]** (5.5.1)

## 7. 단계별 진행

| 단계 | 내용 | 완료 기준 |
|---|---|---|
| 1 | 프로젝트 뼈대, MySQL 스키마, Slack 수집기, 로그인과 권한, 기본 조회 화면 | 권한 있는 사람만 로그인해서 Slack 채널 1개의 메시지를 사람별로 조회할 수 있음 |
| 2 | 사내 LLM 서버 구성과 모델 비교, 주간 회의 자료 생성과 Notion 게시 | 한 주치 자료가 Notion에 자동 게시됨 |
| 3 | Discord 수집기, 계정 연결 화면 | Discord 메시지가 같은 사람으로 합쳐져 조회됨 |
| 4 | Notion 수집기 (댓글, 페이지 수정) | Notion 활동이 조회와 주간 자료에 포함됨 |
| 5 | 운영: Docker 배포, 스케줄, 실패 알림, 보관 기간 정리 | 사람 손 없이 2주 연속 자동 실행됨 |

## 8. 구현자에게 맡기는 것

- 주제 묶기 알고리즘의 세부 방식 (스레드 단위로 시작하고 필요하면 임베딩 유사도 추가)
- LLM 프롬프트 문구 (모델 후보 비교는 2단계에서 수행)
- Streamlit 화면의 세부 배치
- 테스트: 각 수집기는 저장해 둔 API 응답 예시(fixture)로 단위 테스트하고, DB 테스트는 Docker로 띄운 MySQL로 한다.
