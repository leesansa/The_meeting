# 1단계 설치·운영 안내 (Slack 수집 + 조회 화면)

저장소 루트에서 설정 파일을 먼저 만듭니다. 기존 파일은 그대로 유지됩니다.

```bash
cp -n .env.example .env
```

## 1. Slack 앱 만들기 (Slack 워크스페이스 관리자)

1. https://api.slack.com/apps 에서 **Create New App → From scratch**.
2. **OAuth & Permissions → Bot Token Scopes** 에 아래 권한을 추가합니다. 비공개 채널·DM 권한(`groups:*`, `im:*`, `mpim:*`)은 추가하지 않습니다.
   - `channels:read` (공개 채널 목록)
   - `channels:history` (공개 채널 메시지)
   - `users:read`, `users:read.email` (작성자 이름과 이메일)

   같은 화면의 **User Token Scopes**에 넣으면 안 됩니다. 나중에 권한을 추가하면 **Reinstall to Workspace**를 눌러야 적용됩니다.
3. **Install to Workspace** 후 `xoxb-` 로 시작하는 Bot Token을 `.env` 의 `MEETING_SLACK_BOT_TOKEN` 에 넣습니다. 워크스페이스 주소가 `https://acme.slack.com` 이면 `MEETING_SLACK_WORKSPACE_DOMAIN` 에 `acme` 를 넣습니다. 원문 링크를 만드는 데 쓰이고, 틀려도 오류가 나지 않으니 꼭 확인하세요.
4. HTTPS 운영 로그인용(로컬 개발 로그인에서는 생략 가능): `.env` 의 `MEETING_SLACK_TEAM_ID` 에 회사 워크스페이스 ID(T로 시작)를 넣습니다. 브라우저 주소 `app.slack.com/client/T.../C...`에서 `T...`만 복사합니다. 다른 워크스페이스 계정이나 이메일 인증이 안 된 계정은 로그인이 거부됩니다. 로그인 설정도 `.env`에 넣습니다. 값에 `$`나 `#`가 있으면 작은따옴표로 감싸세요.
   - **Basic Information**의 Client ID(`숫자.숫자`)와 Client Secret을 각각 `MEETING_SLACK_CLIENT_ID`, `MEETING_SLACK_CLIENT_SECRET`에 넣습니다.
   - `MEETING_SESSION_SECRET`에는 `openssl rand -hex 32`로 만든 32자 이상의 난수를 넣습니다.
   - `MEETING_PUBLIC_URL`에는 조회 화면의 HTTPS 주소만 넣습니다. **OAuth & Permissions → Redirect URLs**에는 이 주소에 `/oauth2callback`을 붙여 등록하고 **Save URLs**를 누릅니다.
5. 수집할 채널마다 `/invite @앱이름` 으로 봇을 초대합니다.
6. 수집하는 채널에는 **"이 채널은 회의 자료용으로 수집됩니다"** 라는 안내를 고정 메시지로 남깁니다.

## 2. 서버 준비

`.env`에 DB 주소와 관리자 이메일을 입력합니다.

```bash
docker compose up -d --wait mysql      # 또는 사내 MySQL 8.4 (utf8mb4) 사용
python -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python -m meeting migrate
```

- `MEETING_ADMIN_EMAILS` 는 JSON 배열입니다: `MEETING_ADMIN_EMAILS='["admin@example.com"]'`
- DB 접속 주소에는 반드시 `?charset=utf8mb4` 가 붙어야 합니다 (빠지면 자동으로 붙고, 다른 값이면 실행이 거부됩니다).
- 주소 하나(`MEETING_DATABASE_URL`) 대신 항목별로 넣을 수도 있습니다: `MEETING_DATABASE_URL`을 비우고 `MEETING_DB_HOST`, `MEETING_DB_PORT`(기본 3306), `MEETING_DB_USER`, `MEETING_DB_PASSWORD`, `MEETING_DB_NAME`(기본 meeting)을 넣습니다. 비밀번호에 `@ / # :` 같은 기호가 있으면 이 방식을 쓰세요. 둘 다 있으면 `MEETING_DATABASE_URL`이 우선입니다.
- `.env`에는 토큰과 비밀번호가 들어 있으니 서버 운영 계정만 읽게 하세요: `chmod 600 .env`

## 3. 채널 켜고 수집하기

로컬 첫 실행에서는 Node.js 24로 화면을 빌드하고 개발용 로그인으로 실행합니다. 빈 DB에서 관리 화면을 열려면 `MEETING_DEV_LOGIN_EMAIL`이 `MEETING_ADMIN_EMAILS`에 있어야 합니다. 아래 명령은 2절의 예제 주소를 사용합니다.

```bash
.venv/bin/python -m meeting sync-channels slack   # 공개 채널 목록 가져오기 (모두 꺼진 상태)
npm --prefix frontend ci && npm --prefix frontend run build
MEETING_ENV=dev MEETING_DEV_LOGIN_EMAIL=admin@example.com .venv/bin/uvicorn meeting.webapp.server:create_app --factory --port 8501
```

http://127.0.0.1:8501 의 **관리 → 수집 채널**에서 수집할 채널을 켠 뒤 다른 터미널에서 실행합니다.

```bash
.venv/bin/python -m meeting collect slack         # 수집 (채널 하나라도 실패하면 종료 코드 1)
```

- 첫 수집은 최근 30일, 이후에는 마지막 수집 이후 + 최근 7일을 다시 훑어서 수정·삭제를 반영합니다.
- 매일 자동 수집(새벽 3시)은 14절의 스케줄러가 합니다.

## 4. 권한

- `MEETING_ADMIN_EMAILS` 의 사람은 처음 로그인할 때 관리자가 됩니다.
- 관리자는 **관리 → 권한** 에서 팀장과 회의 담당자를 "조회자"로 지정합니다. 그 밖의 직원은 로그인해도 "권한이 없습니다"만 보입니다.
- 모든 검색과 CSV 내려받기는 **관리 → 최근 조회 기록** 에 남습니다.

## 5. 개발용 실행 (Slack 로그인 없이)

`MEETING_ENV=dev MEETING_DEV_LOGIN_EMAIL=admin@example.com` 으로 실행하면 그 이메일로 로그인한 것처럼 동작합니다. `MEETING_ENV=prod`(기본값)에서는 무시됩니다.

관리 화면을 사용하려면 3절처럼 개발용 이메일을 관리자 목록에 넣습니다. 저장소 루트에서 터미널 두 개를 엽니다. 첫 번째에서 API 서버를 실행합니다.

```bash
MEETING_ENV=dev MEETING_DEV_LOGIN_EMAIL=admin@example.com .venv/bin/uvicorn meeting.webapp.server:create_app --factory --port 8501
```

두 번째에서 개발 서버를 실행하고 Vite가 출력한 주소를 엽니다. Vite가 API와 로그인 요청을 8501 포트로 전달하므로 미리 화면을 빌드할 필요가 없습니다.

```bash
npm --prefix frontend ci && npm --prefix frontend run dev
```

## 6. 테스트

테스트 전용 MySQL을 사용하세요. DB 이름은 `_test` 또는 `_ci`로 끝나야 합니다.
pytest는 지정한 이름에 임의의 접미사를 붙여 새 DB를 만들고 종료할 때 그 DB만 삭제합니다.
테스트 계정에 해당 임시 DB의 생성·삭제 권한이 필요합니다.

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
- 매주 자동 실행(금요일 16:00)과 실패 알림은 14절의 스케줄러가 합니다.

## 11. Discord 준비 (3단계, Discord 서버 관리자)

봇은 상주하지 않고, 수집 명령을 실행할 때만 Discord API로 기록을 읽습니다. 개인 대화(DM), 비공개 채널, 비공개 스레드는 읽지 않습니다.

1. [Discord 개발자 포털](https://discord.com/developers/applications)에서 앱을 만들고 **Bot** 메뉴에서 토큰을 발급합니다.
2. 같은 Bot 메뉴에서 **Message Content Intent**를 켭니다. 끄면 본문이 비어서 오고, 수집이 "Message Content Intent를 켜세요" 오류로 멈춥니다.
3. 아래 주소로 봇을 서버에 초대합니다. 권한은 채널 보기(1024)와 메시지 기록 읽기(65536)뿐입니다.

   ```
   https://discord.com/oauth2/authorize?client_id=<앱 ID>&scope=bot&permissions=66560
   ```

4. Discord 설정 → 고급 → 개발자 모드를 켜고, 서버 이름을 우클릭해 **서버 ID**를 복사합니다.
5. `.env`에 넣습니다.

   ```
   MEETING_DISCORD_BOT_TOKEN=<봇 토큰>
   MEETING_DISCORD_GUILD_ID=<서버 ID>
   ```

6. 채널 목록을 가져오고, 관리 화면에서 수집할 채널을 켠 뒤 수집합니다.

   ```bash
   .venv/bin/python -m meeting sync-channels discord   # 공개 텍스트·공지 채널만, 새 채널은 꺼진 상태
   .venv/bin/python -m meeting collect discord
   ```

   - 관리 화면의 "Discord 채널 목록 새로고침" 버튼으로도 가져올 수 있습니다(토큰이 설정돼 있을 때만 보임).
   - 매일 자동 수집은 14절의 스케줄러가 합니다. 토큰이 설정돼 있으면 Discord도 함께 수집합니다.
7. 수집하는 채널에는 **"이 채널은 회의 자료용으로 수집됩니다"** 라는 안내를 고정 메시지로 남깁니다.

- 공개 스레드는 함께 수집되고, 원래 메시지와 같은 스레드로 묶여 주간 자료에 들어갑니다.
- "공개 채널"은 @everyone만 가진 사람이 볼 수 있는 채널입니다. 서버 역할의 기본 권한과 채널의 권한 설정을 Discord와 같은 순서로 계산합니다.
- 서버 전체에서 @everyone의 채널 보기를 끄고 "전 직원" 같은 역할로 채널을 열어 주는 서버라면, 그 역할 ID를 `.env`에 넣습니다. 그러면 "@everyone + 그 역할"을 가진 사람이 볼 수 있는 채널도 공개로 봅니다. 역할 ID는 서버 설정 → 역할에서 역할을 우클릭해 복사합니다(개발자 모드 필요).

  ```
  MEETING_DISCORD_MEMBER_ROLE_IDS=<전 직원 역할 ID>   # 여러 개면 쉼표로 구분
  ```

- **업그레이드 주의:** 이 판정은 "미뤄둔 문제 정리" 업데이트부터 역할 권한까지 봅니다. 역할로 채널을 여는 서버에서 위 설정 없이 업데이트하면, 이미 켜 둔 채널이 "공개 채널이 아닙니다" 오류로 바뀌고 수집이 멈춥니다. 설정을 넣으면 다음 수집부터 다시 모입니다.
- 켠 채널이 나중에 비공개로 바뀌면 수집을 멈추고 "공개 채널이 아닙니다" 오류를 남깁니다. 이미 모은 메시지는 그대로 두니, 필요하면 관리 화면에서 수집을 끄세요.
- 포럼 채널은 아직 수집하지 않습니다.
- 작성자 이름은 서버 닉네임이 아니라 Discord 표시 이름입니다.

## 12. 계정 연결

Discord는 이메일을 알려주지 않아서, 누가 누구인지 관리자가 직접 연결해야 합니다.

1. 관리 화면의 **계정 연결**에서 Discord 계정 옆의 선택 상자에서 사람을 고릅니다. 발언이 많은 미연결 계정이 위에 나옵니다.
2. 연결하면 그 Discord 발언이 그 사람의 Slack 발언과 함께 조회되고, 다음 수집에서도 연결이 유지됩니다.
3. 잘못 연결했다면 **(연결 안 함)**으로 되돌리세요. 연결과 해제 기록은 "최근 조회 기록"에 `link_identity`로 남습니다.

- 고를 수 있는 사람은 이미 등록된 사람(Slack 수집이나 로그인으로 등록됨)뿐입니다. 회사 Slack 계정이 없는 사람은 Discord 이름으로만 표시됩니다.
- Slack에서 이메일이 없어 연결되지 못한 계정도 같은 목록에 나옵니다.

## 13. Notion 수집 준비 (4단계, Notion 워크스페이스 관리자)

Notion은 채팅이 아니라서 **페이지 댓글**과 **페이지 생성·수정 기록**을 대화로 모읍니다.

1. https://www.notion.so/profile/integrations 에서 **수집용 연동을 새로 만듭니다.** 9절의 게시용 연동과 따로 만드세요.
   - 기능: **콘텐츠 읽기**, **댓글 읽기**, **사용자 정보 읽기(이메일 포함)** 만 켭니다.
   - 콘텐츠 삽입·업데이트, 댓글 삽입은 끕니다. 수집기가 Notion을 바꿀 일은 없습니다.
2. 수집할 페이지나 데이터베이스에서 `⋯` → **연결 추가** → 이 연동을 고릅니다.
   - 하위 페이지도 함께 공유됩니다. 개인 페이지는 공유하지 마세요.
   - **주간 자료 데이터베이스는 공유하지 마세요.** 공유돼 있어도 코드가 항상 제외하지만, 연동에 보이지 않는 편이 안전합니다.
3. `.env`에 토큰을 넣습니다.

   ```
   MEETING_NOTION_READER_TOKEN=<수집용 연동 토큰>
   ```

4. 채널 목록을 가져오고, 관리 화면에서 수집할 채널을 켠 뒤 수집합니다.

   ```bash
   .venv/bin/python -m meeting sync-channels notion   # 공유된 가장 위 페이지·DB가 채널, 새 채널은 꺼진 상태
   .venv/bin/python -m meeting collect notion
   ```

   - 관리 화면의 "Notion 채널 목록 새로고침" 버튼으로도 가져올 수 있습니다(토큰이 설정돼 있을 때만 보임).
   - 매일 자동 수집은 14절의 스케줄러가 합니다. 토큰이 설정돼 있으면 Notion도 함께 수집합니다.

**무엇이 기록되나요**

- 페이지 댓글 1개 = 메시지 1건. "원문" 링크는 그 댓글 토론으로 바로 열립니다.
- 댓글을 고치면 다음 수집에서 고친 내용으로 바뀝니다. 첨부 파일은 본문 끝에 "[첨부 N개]"로 표시됩니다.
- 페이지 생성 = "[생성] 제목", 수정 = "[수정] 제목" 기록 1건. 같은 페이지의 댓글·수정 기록은 한 스레드로 묶여 주간 자료에 들어갑니다.
- 작성자는 Notion 이메일로 Slack 계정과 자동으로 같은 사람이 됩니다. 이메일이 없는 계정은 12절 "계정 연결"에 나옵니다.

**한계**

- 수정 기록은 "누가 언제 어느 페이지를 고쳤는지"만 남습니다. 무엇을 바꿨는지는 Notion API가 알려주지 않습니다.
- 수집 사이에 여러 사람이 고쳐도 마지막 수정자 한 명만 기록됩니다.
- 문단 안의 인라인 댓글은 수집하지 않습니다. 페이지 아래쪽 댓글만 모읍니다.
- Notion에서 해결한 댓글과 휴지통으로 간 페이지의 기록은 지우지 않고 그대로 둡니다.
- 오래 수정되지 않은 페이지에 **처음** 달린 댓글은 놓칠 수 있습니다. 댓글은 최근 수정된 페이지와, 최근 30일 안에 댓글이 있던 페이지에서만 확인합니다. 댓글이 달려도 페이지 수정 시각이 바뀌지 않는 경우에 해당하며, 실제 워크스페이스에서 확인이 필요합니다.

**수집 오류가 보이면**

- "더 위의 '…'이(가) 공유되어…": 켜 둔 채널의 상위 페이지가 나중에 연동에 공유된 경우입니다. 채널 목록을 새로고침해 그 상위 채널을 켜고, 이 채널은 끄세요.
- "채널 페이지를 볼 수 없습니다": 채널 페이지의 공유가 풀렸거나 삭제됐습니다.
- "'댓글 읽기' 기능이 꺼져 있습니다": 1번의 연동 기능 설정을 확인하세요.
- "'사용자 정보 읽기' 기능이 꺼져 있습니다": 1번의 연동 기능 설정에서 사용자 정보 읽기(이메일 포함)를 켜세요. 꺼져 있으면 작성자를 알 수 없어 수집을 멈춥니다.

---

# 5단계: 운영 배포와 자동 실행

## 14. 운영 배포와 자동 실행

> Google Cloud VM에 배포한다면 [google-cloud.md](google-cloud.md)를 따르세요. HTTPS와 매일 백업이 포함됩니다. 아래의 일정, 보관 기간, 확인 방법은 똑같이 적용됩니다.

사내 서버(또는 사내 클라우드 VM) 1대에 `mysql`, `webapp`(조회 화면), `scheduler`(자동 실행) 컨테이너를 띄웁니다. 사내 LLM(vLLM)은 7절대로 GPU 서버에 따로 둡니다.

**준비물**: Docker와 Docker Compose, 이 저장소, `.env`(1~13절의 토큰과 설정)

운영에서는 `MEETING_ENV=prod`와 HTTPS 프록시를 사용합니다. 1절의 로그인 설정을 채우고 `MEETING_ADMIN_EMAILS`에 관리자의 실제 Slack 이메일을 넣습니다.

기존 사내 서버는 [조회 화면 전환 순서](google-cloud.md#기존-운영-서버의-조회-화면-전환)를 따릅니다. 사내 저장소 폴더에서 운영 계정으로 `git`을 실행하고, 모든 `sudo docker compose`를 `docker compose -f compose.prod.yml`로 바꾸세요. 화면 확인에는 사내 HTTPS 주소를 사용합니다.

1. `.env`에 DB 비밀번호 두 개를 넣습니다. 저장소에는 올리지 마세요.

   ```
   MYSQL_ROOT_PASSWORD=<관리자 비밀번호>
   MYSQL_APP_PASSWORD=<앱 비밀번호>
   ```

   DB 접속 정보는 Compose가 `mysql` 컨테이너 기준으로 항목별로 넘기므로(`MEETING_DB_*`), 비밀번호에 기호가 있어도 됩니다. 단, 로그인 설정이나 비밀번호에 `$`나 `#`가 있으면 값을 작은따옴표로 감싸세요(예: `MYSQL_APP_PASSWORD='ab$cd'`). `.env`는 `chmod 600 .env`로 운영 계정만 읽게 하세요.
2. 실패 알림을 받을 **Slack 운영 채널**을 만들고(비공개도 됩니다) 봇을 `/invite @앱이름`으로 초대합니다.
   - Slack 앱의 **OAuth & Permissions → Bot Token Scopes**에 `chat:write`를 추가하고 **Reinstall to Workspace**를 누릅니다.
   - `.env`에 채널 ID(채널 정보 맨 아래, C로 시작)를 넣습니다: `MEETING_OPS_SLACK_CHANNEL=<채널 ID>`
   - 비워 두면 알림은 `scheduler` 컨테이너 로그에만 남습니다.
3. 이미지를 만들고 DB 스키마를 올린 뒤 실행합니다.

   ```bash
   docker compose -f compose.prod.yml build
   docker compose -f compose.prod.yml up -d mysql
   docker compose -f compose.prod.yml --profile tools run --rm migrate
   docker compose -f compose.prod.yml up -d webapp scheduler
   ```

   - 조회 화면 컨테이너는 서버 자신(`127.0.0.1:8501`)에만 열립니다. 사내 리버스 프록시(nginx 등)에 **HTTPS** 주소(예: `https://meeting.<사내 도메인>`)를 만들어 `http://127.0.0.1:8501`로 넘기세요.
   - `MEETING_PUBLIC_URL`은 이 HTTPS 주소로, Slack Redirect URL은 이 주소에 `/oauth2callback`을 붙인 값으로 맞춥니다. 운영 로그인 설정이 빠지면 화면 서버가 시작되지 않습니다.
   - MySQL 포트는 밖으로 열지 않습니다.
4. 처음 한 번은 직접 돌려서 확인합니다.

   ```bash
   docker compose -f compose.prod.yml exec scheduler python -m meeting daily    # 수집 + 보관 기간 정리
   docker compose -f compose.prod.yml logs -f scheduler                         # "스케줄러 시작: ..." 확인
   ```

**자동으로 하는 일** (한국 시간 기준, 서버 시간대와 상관없음)

| 작업 | 기본 일정 | 하는 일 |
|---|---|---|
| 매일 작업 | 03:00 (`MEETING_SCHEDULE_COLLECT_CRON`) | 토큰이 설정된 플랫폼을 Slack → Discord → Notion 순서로 수집하고, 보관 기간이 지난 메시지를 지웁니다 |
| 주간 작업 | 금요일 16:00 (`MEETING_SCHEDULE_DIGEST_CRON`) | 이번 주 자료를 만들어 Notion에 게시합니다 |

- 일정은 cron 형식(`분 시 일 월 요일`)으로 바꿀 수 있습니다. 요일은 숫자 대신 `mon`~`sun` 이름으로 씁니다(숫자는 거부됩니다). 예: 월요일 오전 회의라면 `MEETING_SCHEDULE_DIGEST_CRON=0 8 * * mon`. 이때는 월요일 0시부터 8시까지의 대화만 들어가므로 지난주 자료는 `digest --week <지난주 월요일>`로 만드세요.
- 주간 자료를 쓰지 않으려면 `MEETING_SCHEDULE_DIGEST_CRON=`을 비워 둡니다. 매일 작업은 그대로 돕니다.
- 사내 LLM 서버가 꺼져 있으면 자료를 미루고 60분마다 같은 주로 다시 시도합니다(최대 3번, `MEETING_DIGEST_RETRY_MINUTES`, `MEETING_DIGEST_MAX_RETRIES`). 재시도해도 첫 실행 시각까지의 대화로 만듭니다. 모두 실패하면 운영 채널로 알립니다. 외부 API로 대신 보내지 않습니다.
- 알림에는 플랫폼, 채널 이름, 오류, 건수만 들어갑니다. 대화 내용은 넣지 않습니다.
- 스케줄러 컨테이너는 **1개만** 띄웁니다. 2개를 띄우면 같은 작업이 두 번 돕니다.

**보관 기간**

- 원본 메시지는 365일(`MEETING_RETENTION_DAYS`, 최소 31) 뒤 매일 작업에서 지웁니다. 주간 자료와 조회 기록은 지우지 않습니다.
- 메시지가 지워져도 사람과 계정 정보(이름, 이메일, 계정 연결)는 남습니다.

**잘 돌고 있는지 확인하기**

- 관리 화면 맨 아래 **자동 실행 기록**에 매일 작업과 주간 작업의 결과가 남습니다.
- 아래 경우에는 같은 곳에 경고가 뜹니다. 스케줄러가 멈추면 알림을 보낼 주체가 없으므로, 이 경고가 유일한 신호입니다.
  - 매일 수집이 26시간 넘게 성공하지 않음
  - 주간 작업이 8일 넘게 실행되지 않음 (주간 자료를 꺼 두었으면 확인하지 않음)
  - 6시간 넘게 끝나지 않은 작업이 있음
- 스케줄러가 꺼져 있던 동안 놓친 실행은 따라잡지 않습니다. 다시 켠 뒤 `daily`나 `digest` 명령으로 직접 돌리세요.
- **2주 연속 자동 실행 확인(5단계 완료 기준)**: 운영 시작 후 2주 동안 손대지 않고, 자동 실행 기록에 매일 작업이 14번(`ok` 또는 `warning`), 금요일 주간 작업이 2번 남았는지 봅니다. `warning`이면 운영 채널 알림에 어느 채널이 왜 실패했는지 나옵니다.

**백업**

- `compose.prod.yml`만 쓰면 백업을 만들지 않습니다(`compose.cloud.yml`을 함께 쓰는 Google Cloud 배포에는 매일 백업이 있습니다). 사내 정책에 맞춰 `mysql-data` 볼륨이나 `mysqldump` 결과를 백업하세요.

  ```bash
  docker compose -f compose.prod.yml exec mysql sh -c 'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction meeting' > meeting-$(date +%F).sql
  ```

  덤프 파일에는 사내 대화가 들어 있으니 접근을 제한하고, 보관 기간 정책을 함께 지키세요.
