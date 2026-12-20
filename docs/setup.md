# 1단계 설치·운영 안내 (Slack 수집 + 조회 화면)

## 1. Slack 앱 만들기 (Slack 워크스페이스 관리자)

1. https://api.slack.com/apps 에서 **Create New App → From scratch**.
2. **OAuth & Permissions → Bot Token Scopes** 에 아래 권한을 추가합니다. 비공개 채널·DM 권한(`groups:*`, `im:*`, `mpim:*`)은 추가하지 않습니다.
   - `channels:read` (공개 채널 목록)
   - `channels:history` (공개 채널 메시지)
   - `users:read`, `users:read.email` (작성자 이름과 이메일)
3. **Install to Workspace** 후 `xoxb-` 로 시작하는 Bot Token을 `.env` 의 `MEETING_SLACK_BOT_TOKEN` 에 넣습니다.
4. 로그인용: `.env` 의 `MEETING_SLACK_TEAM_ID` 에 회사 워크스페이스 ID(T로 시작)를 넣습니다. 다른 워크스페이스 계정이나 이메일 인증이 안 된 계정은 로그인이 거부됩니다. 이어서 **OpenID Connect → Redirect URLs** 에 조회 화면 주소 + `/oauth2callback` 을 등록하고, **Basic Information** 의 Client ID / Client Secret 을 `.streamlit/secrets.toml` 에 넣습니다 (`.streamlit/secrets.toml.example` 참고).
5. 수집할 채널마다 `/invite @앱이름` 으로 봇을 초대합니다.
6. 수집하는 채널에는 **"이 채널은 회의 자료용으로 수집됩니다"** 라는 안내를 고정 메시지로 남깁니다.

## 2. 서버 준비

```bash
cp .env.example .env            # DB 주소, Slack 토큰, 관리자 이메일 입력
docker compose up -d mysql      # 또는 사내 MySQL 8.4 (utf8mb4) 사용
python -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python -m meeting migrate
```

- `MEETING_ADMIN_EMAILS` 는 JSON 배열입니다: `MEETING_ADMIN_EMAILS='["admin@company.com"]'`
- DB 접속 주소에는 반드시 `?charset=utf8mb4` 가 붙어야 합니다 (빠지면 자동으로 붙고, 다른 값이면 실행이 거부됩니다).

## 3. 채널 켜고 수집하기

```bash
.venv/bin/python -m meeting sync-channels slack   # 공개 채널 목록 가져오기 (모두 꺼진 상태)
.venv/bin/streamlit run src/meeting/webapp/app.py # 관리 화면에서 수집할 채널을 켬
.venv/bin/python -m meeting collect slack         # 수집 (채널 하나라도 실패하면 종료 코드 1)
```

- 첫 수집은 최근 30일, 이후에는 마지막 수집 이후 + 최근 7일을 다시 훑어서 수정·삭제를 반영합니다.
- 매일 자동 수집(새벽 3시)은 5단계에서 붙입니다. 그 전에는 cron 으로 `collect slack` 을 돌리면 됩니다.

## 4. 권한

- `MEETING_ADMIN_EMAILS` 의 사람은 처음 로그인할 때 관리자가 됩니다.
- 관리자는 **관리 → 권한** 에서 팀장과 회의 담당자를 "조회자"로 지정합니다. 그 밖의 직원은 로그인해도 "권한이 없습니다"만 보입니다.
- 모든 검색과 CSV 내려받기는 **관리 → 최근 조회 기록** 에 남습니다.

## 5. 개발용 실행 (Slack 로그인 없이)

`MEETING_ENV=dev MEETING_DEV_LOGIN_EMAIL=boss@x.com` 으로 실행하면 그 이메일로 로그인한 것처럼 동작합니다. `MEETING_ENV=prod`(기본값)에서는 무시됩니다.

## 6. 테스트

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest     # MySQL 필요: MEETING_TEST_DATABASE_URL (기본 root:root@127.0.0.1:3306/meeting_test)
```

---

# 2단계: 주간 회의 자료 (사내 LLM + Notion)

## 7. 사내 LLM 서버 (vLLM)

대화 내용은 사내 서버 밖으로 나가지 않습니다. LLM 주소는 `localhost`, 사설 IP(10.x, 172.16~31.x, 192.168.x), 또는 `MEETING_LLM_ALLOWED_DOMAINS`에 등록한 사내 도메인만 허용됩니다. 그 밖의 주소(OpenAI, Anthropic 등 외부 서비스 포함)를 넣으면 실행이 거부됩니다.

1. GPU가 있는 사내 서버에 vLLM을 띄웁니다.

   ```bash
   vllm serve <모델 이름> --host 0.0.0.0 --port 8000 --api-key <사내용 임의 키>
   ```

   - 모델 라이선스가 **상업적 사용을 허용하는지** 꼭 확인하세요. 한국어 특화 모델 중에는 연구용으로만 허용되는 것이 있습니다.
   - 대략적인 GPU 기준: 7~9B급은 24GB 1장, 30B급은 48GB 이상(4bit 양자화 시 24GB).

2. `.env`에 다음 값을 넣습니다.

   ```
   MEETING_LLM_BASE_URL=http://<GPU 서버>:8000/v1
   MEETING_LLM_MODEL=<모델 이름>
   MEETING_LLM_API_KEY=<사내용 임의 키>
   # GPU 서버를 IP가 아닌 사내 도메인으로 부를 때만 (쉼표로 여러 개)
   MEETING_LLM_ALLOWED_DOMAINS=<사내 도메인, 예: corp.internal>
   ```

3. `MEETING_DIGEST_MAX_CHARS`(기본 6000)는 한 번에 모델에 보내는 대화 글자 수입니다. 한국어는 대략 한 글자가 토큰 1개 이상이므로, 모델의 입력 한도(context length)가 8k 토큰 이하라면 3000 정도로 낮추세요. 한도를 넘긴 스레드는 "요약하지 못한 스레드"로 표시됩니다.

## 8. 모델 고르기

후보 모델 2~3개를 같은 vLLM 서버(또는 각각의 서버)에 올린 뒤 비교합니다.

```bash
.venv/bin/python -m meeting llm-eval --models 후보1,후보2 --threads 10 --out /안전한/경로/report.md
```

- 보고서에는 모델별로 다음 항목이 나옵니다.
  - 성공 스레드 수
  - JSON 형식 실패 수
  - 근거가 맞지 않아 버린 항목 수
  - 평균 소요 시간
  - 스레드별 요약을 나란히 놓은 비교
- **보고서에는 사내 대화가 담기므로 커밋하거나 외부에 공유하지 마세요.**

## 9. Notion 준비

1. 팀장과 회의 담당자만 들어 있는 팀스페이스(또는 공유가 제한된 페이지)에 **"주간 회의 자료"** 데이터베이스를 만듭니다. 속성은 다음과 같습니다.
   - `이름`: 제목
   - `주 시작`: 날짜
2. https://www.notion.so/my-integrations 에서 연동(integration)을 만들고, **그 데이터베이스에만** 연결합니다 (데이터베이스 ⋯ → 연결 추가).
3. `.env`에 다음 값을 넣습니다.

   ```
   MEETING_NOTION_TOKEN=<연동 토큰>
   MEETING_NOTION_DIGEST_DATABASE_ID=<데이터베이스 ID>
   ```

## 10. 주간 자료 만들기

```bash
.venv/bin/python -m meeting migrate                    # digests 테이블 추가
.venv/bin/python -m meeting digest                     # 이번 주 월요일 ~ 지금
.venv/bin/python -m meeting digest --week 2026-12-07   # 지정한 주(월요일) 전체
.venv/bin/python -m meeting digest --no-publish        # Notion 없이 DB와 조회 화면에만
```

- 같은 주에 다시 실행하면 새 페이지를 만들지 않고 기존 Notion 페이지를 갱신합니다. Notion에서 페이지를 지웠다면 새로 만듭니다.
- 사내 LLM 서버에 연결할 수 없으면 아무것도 쓰지 않고 종료 코드 1로 끝납니다. 외부 API로 대신 보내지 않습니다.
- 요약하지 못한 스레드가 있으면 자료 끝에 건수가 표시됩니다. 원문은 조회 화면에서 확인할 수 있습니다.
- 만든 자료는 조회 화면의 **주간 자료** 메뉴(조회자 이상)에서도 볼 수 있습니다.
- 매주 자동 실행(금요일 16:00)과 실패 알림은 5단계에서 붙입니다. 그 전에는 cron으로 `digest`를 실행하세요.
