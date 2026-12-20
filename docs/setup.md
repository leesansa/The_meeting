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
