# Google Cloud 배포 안내

서울 리전의 VM 한 대에서 조회 화면, 스케줄러, MySQL을 함께 돌리는 방법입니다. `compose.prod.yml`에 HTTPS와 매일 백업(`compose.cloud.yml`)을 더합니다.
토큰 발급과 화면 사용법은 [setup.md](setup.md)를 보세요. 사내 서버에 설치할 때는 setup.md 14절만 따르면 됩니다.

```
직원 브라우저 ──HTTPS(회사 IP만)──▶ caddy ─▶ webapp ─┐
                                    scheduler ────────┼─▶ mysql (밖으로 열지 않음)
사내 GPU 서버(vLLM) ──WireGuard──▶  scheduler(요약)   └─◀ backup(매일 02:30)
```

> 2026-12-23에 이전 화면으로 실제 VM에 설치해 HTTPS, Slack 로그인, 수집, 한국어 검색(MySQL 8.4), Slack 알림이 되는 것을 확인했습니다. 2026-12-28에는 React 화면으로 전환해 Slack 로그인, 관리 화면, 수집, VM 재시작 뒤 자동 실행을 확인하고 스냅샷 일정을 연결했습니다. 9절의 복구 연습도 해서 되살린 DB와 운영 DB의 건수가 같은 것을 확인했습니다. 이전 화면으로 되돌리기, 운영 DB를 실제로 되돌리기, 스냅샷으로 VM 되살리기, WireGuard와 사내 LLM 연결은 아직 해 보지 않았고, 확인하지 못한 내용은 **확인 필요**로 표시했습니다. 콘솔 메뉴 이름은 조금 다를 수 있습니다. 표에 없는 항목은 기본값 그대로 두세요.

**명령을 실행하는 곳이 두 군데입니다.** 줄 맨 앞을 보고 구분하세요. 둘을 헷갈리면 VM이 아니라 Cloud Shell에 설치하게 됩니다.

| 줄 앞 | 어디 | 실행하는 것 |
|---|---|---|
| `...@cloudshell` | Cloud Shell (내 컴퓨터 대신 쓰는 임시 터미널) | `gcloud`로 시작하는 명령 |
| `...@meeting-vm` | VM (시스템이 실제로 도는 서버) | `docker`, `/opt/the-meeting`이 들어간 명령 |

## 1. 시작 전 확인

- [ ] **보안·개인정보 담당자 승인.** 서울에 저장해도 회사 밖 클라우드입니다. **승인 전에는 시험용 Slack 워크스페이스만 연결하세요.**
- [ ] **회사 공인 IP.** 고정 IP여야 합니다. 회사 컴퓨터에서 [api.ipify.org](https://api.ipify.org)를 열면 IPv4 주소가 나옵니다. IP가 바뀌면 화면이 열리지 않으니 3절의 규칙을 고치세요.
- [ ] **도메인.** 조회 화면 주소(예: `meeting.example.com`)로 씁니다. Slack 로그인은 HTTPS 주소만 받습니다. 도메인이 아직 없으면 **시험할 때만** `<VM IP의 점을 -로 바꾼 값>.sslip.io`(예: `203-0-113-10.sslip.io`)를 쓸 수 있습니다. IP를 주소처럼 쓰게 해 주는 외부 무료 서비스이고 A 레코드가 필요 없습니다.
- [ ] **요금.** [요금 계산기](https://cloud.google.com/products/calculator)에서 서울, `e2-medium`, 디스크 30GB, 스냅샷을 넣어 확인합니다. 고정 외부 IP에도 요금이 붙습니다.

**체험은 $300 또는 90일 중 먼저 오는 때 끝납니다.** 그때까지 유료 계정으로 전환하지 않으면 VM이 멈추고, 30일 유예 뒤 **데이터가 삭제됩니다.** 가입한 날 달력에 두 가지를 적어 두세요.

- 80일째: 계속 쓸지 정하고, 쓴다면 콘솔 위쪽의 **업그레이드**를 누릅니다.
- 그만둔다면: 9절의 **백업을 사내로 옮기기**대로 파일을 받아 열리는지 확인한 뒤에 프로젝트를 삭제합니다.

**결제 → 예산 및 알림 → 예산 만들기**에서 월 예산(예: $50)을 만들어 두면 넘기 전에 메일이 옵니다. 예산은 알려 주기만 하고 사용을 막지는 않습니다.

## 2. 프로젝트와 고정 IP

1. 콘솔 맨 위의 프로젝트 이름을 눌러 **새 프로젝트**를 만듭니다. 이름은 `the-meeting`으로 합니다.
2. **☰ → Compute Engine**을 열고 **Compute Engine API 사용**을 누릅니다.
3. **☰ → VPC 네트워크 → IP 주소 → 외부 고정 IP 주소 예약**

| 항목 | 값 |
|---|---|
| 이름 | `meeting-ip` |
| 네트워크 서비스 등급 | 프리미엄 |
| IP 버전 / 유형 | IPv4 / 리전 |
| 리전 | **asia-northeast3 (서울)** |

4. 도메인의 **A 레코드**를 이 IP로 지정합니다.

**이후 모든 화면과 명령에서 같은 프로젝트를 고르세요.** 콘솔 맨 위의 프로젝트와 Cloud Shell의 프로젝트가 다를 수 있습니다. `gcloud` 명령에는 `--project=<프로젝트 ID>`를 붙이면 안전합니다. ID는 `gcloud projects list`의 맨 왼쪽 값입니다.

**외부 IP를 고를 수 없다면** 조직 정책이 막고 있는 것입니다. 조직 관리자가 **IAM 및 관리자 → 조직 정책**에서 **이 프로젝트를 고른 채** `constraints/compute.vmExternalIpAccess`를 재정의해 허용해야 합니다. 조직을 고른 채로 바꾸면 회사 전체에 적용됩니다.

## 3. 방화벽

**☰ → VPC 네트워크 → 방화벽**에서 진행합니다.

**1) 먼저 지울 규칙:** `default-allow-ssh`, `default-allow-rdp`. 둘 다 인터넷 전체에 열려 있습니다.

**2) 만들 규칙:** **방화벽 규칙 만들기**를 네 번 합니다. 네 규칙 모두 네트워크는 `default`, 방향은 **수신**, 작업은 **허용**, 대상은 **지정된 대상 태그** `meeting`입니다.

| 이름 | 소스 IPv4 범위 | 프로토콜과 포트 | 용도 |
|---|---|---|---|
| `meeting-https` | `<회사 공인 IP>/32` | TCP `443` | 조회 화면 |
| `meeting-http` | `0.0.0.0/0` | TCP `80` | 인증서 발급. 화면은 나오지 않고 443으로 넘기기만 합니다 |
| `meeting-ssh-iap` | `35.235.240.0/20` | TCP `22` | 콘솔을 거친 SSH. Google의 IAP 주소입니다 |
| `meeting-wireguard` | `<회사 공인 IP>/32` | UDP `51820` | 사내 LLM 연결 |

**3306과 8501은 열지 마세요.**

## 4. VM 만들기

**☰ → Compute Engine → VM 인스턴스 → 인스턴스 만들기.** 왼쪽 메뉴 순서대로 적었습니다.

| 메뉴 | 항목 | 값 |
|---|---|---|
| 머신 구성 | 이름 | `meeting-vm` |
| | 리전 / 영역 | **asia-northeast3 (서울)** / 아무거나 |
| | 시리즈 / 머신 유형 | **E2** / **공유 코어 → e2-medium** (vCPU 2개, 4GB) |
| OS 및 스토리지 | 운영체제 (**변경**을 누름) | **Ubuntu** / **Ubuntu 24.04 LTS** 중 **x86/64**. 기본으로 더 새 버전이 골라져 있을 수 있습니다. Minimal과 Pro는 아님 |
| | 부팅 디스크 | **균형 있는 영구 디스크**, **30GB** |
| 데이터 보호 | 백업 | 스냅샷 일정은 9절에서 만드니 **백업 없음** |
| 네트워킹 | 방화벽의 **HTTP / HTTPS 트래픽 허용** | **둘 다 체크하지 않음** |
| | 네트워크 태그 | `meeting` |
| | 네트워크 인터페이스 → 외부 IPv4 주소 | **meeting-ip** |
| 보안 | 서비스 계정 | **서비스 계정 없음** |
| 고급 | 삭제 보호 | **체크** |
| | VM 프로비저닝 모델 (보이면) | **표준**(기본값). 스팟은 Google이 도중에 끌 수 있습니다 |

**"HTTPS 트래픽 허용"을 체크하면 조회 화면이 회사 밖에도 열립니다.** 방화벽은 3절의 규칙만 씁니다.

**만들기**를 누르고 상태가 초록색 체크가 되면 끝입니다.

## 5. 접속과 준비

1. VM 목록에서 `meeting-vm` 오른쪽의 **SSH** 버튼을 누릅니다. 브라우저에 터미널이 열립니다.

   열리지 않으면 콘솔 오른쪽 위의 **Cloud Shell**에서 아래를 실행합니다. 공인 IP가 있는 VM은 SSH 버튼이 IAP를 거치지 않아 막힐 수 있습니다.

   ```bash
   gcloud compute ssh meeting-vm --project=<프로젝트 ID> --zone=<VM 영역> --tunnel-through-iap
   ```

   줄 앞이 `...@meeting-vm`으로 바뀌어야 VM에 들어간 것입니다. **아래부터는 모두 VM 안에서** 실행합니다.

2. [Docker 공식 안내](https://docs.docker.com/engine/install/ubuntu/)의 **Install using the apt repository**대로 Docker Engine과 Compose를 설치합니다.
3. 저장소를 `/opt/the-meeting`에 받습니다. 백업 타이머가 이 경로를 씁니다. **이후 명령은 모두 이 폴더에서 실행합니다.**

   ```bash
   sudo git clone https://github.com/leesansa/The_meeting.git /opt/the-meeting
   ```

   ```bash
   cd /opt/the-meeting
   ```

4. `.env`를 만들고 채웁니다. 토큰은 setup.md 1~13절을 따릅니다.

   ```bash
   sudo cp .env.example .env && sudo chmod 600 .env && sudo nano .env
   ```

   **아래 항목은 파일에 이미 있습니다. 새로 붙여넣지 말고 그 줄을 찾아 고치세요.** 같은 이름이 두 번 있으면 뒤의 빈 값이 쓰여서, 오류 없이 알림이 꺼질 수 있습니다. 줄 앞에 `#`이 있으면 `# `까지 지웁니다. nano에서 찾기는 `Ctrl+W`, 저장은 `Ctrl+O` → `Enter`, 나가기는 `Ctrl+X`입니다.

   ```
   COMPOSE_FILE=compose.prod.yml:compose.cloud.yml
   MEETING_PUBLIC_HOST=meeting.example.com
   MEETING_PUBLIC_URL=https://meeting.example.com
   MEETING_SLACK_CLIENT_ID=<Slack Client ID>
   MEETING_SLACK_CLIENT_SECRET='<Slack Client Secret>'
   MEETING_SESSION_SECRET='<openssl rand -hex 32 결과>'
   MEETING_SLACK_BOT_TOKEN=<xoxb-로 시작하는 토큰>
   MEETING_SLACK_WORKSPACE_DOMAIN=<회사 Slack 주소의 .slack.com 앞부분>
   MEETING_SLACK_TEAM_ID=<T로 시작하는 워크스페이스 ID만. 뒤의 /C...는 채널 ID>
   MEETING_ADMIN_EMAILS='["<본인 회사 이메일>"]'
   MEETING_OPS_SLACK_CHANNEL=<운영 채널 ID>
   MYSQL_ROOT_PASSWORD='<DB 관리자 비밀번호>'
   MYSQL_APP_PASSWORD='<DB 앱 비밀번호>'
   ```

   - **관리자 이메일이 틀리면 아무도 관리 화면에 들어갈 수 없습니다.** Slack 계정의 이메일과 같아야 합니다.
   - **Slack 주소**가 `https://acme.slack.com`이면 `acme`만 넣습니다. 틀려도 오류가 나지 않고, 모은 메시지의 원문 링크가 모두 엉뚱한 곳을 가리킵니다.
   - nano에서 붙여넣기가 안 되면 아래처럼 넣을 수 있습니다. 토큰은 화면에 보이지 않는 것이 정상입니다.

     ```bash
     read -rsp "Slack 토큰: " V; echo; sudo sed -i "s|^MEETING_SLACK_BOT_TOKEN=.*|MEETING_SLACK_BOT_TOKEN=$V|" .env; unset V
     ```

   - `key cannot contain a space` 오류는 설명 줄 앞의 `#`이 지워진 것입니다.
   - 비밀번호와 로그인 설정 등 값에 `$`나 `#`가 있으면 작은따옴표로 감쌉니다. 비밀번호 안에 작은따옴표(`'`)는 쓰지 마세요. 두 비밀번호는 서로 다르게 하고, **처음 실행한 뒤에는 `.env`만 고쳐서는 바뀌지 않습니다.**
   - 운영 채널은 setup.md 14절 2번대로 준비합니다(`chat:write` 권한과 봇 초대). 비워 두면 수집 실패와 백업 경고가 Slack으로 오지 않습니다.
   - 같은 이름이 두 번 있는지 확인합니다. 아무것도 나오지 않아야 합니다.

     ```bash
     sudo grep -oE '^[A-Z_]+=' .env | sort | uniq -d
     ```

   - 나중에 `.env`를 고치면 `sudo docker compose up -d`를 다시 실행해야 적용됩니다.

5. Slack 앱의 **Basic Information**에서 Client ID(`숫자.숫자`)와 Client Secret을 확인해 위의 `.env`에 넣습니다. `MEETING_SESSION_SECRET`은 `openssl rand -hex 32`로 만든 32자 이상의 난수를 씁니다. `MEETING_PUBLIC_URL`에는 실제 HTTPS 주소만 넣습니다. Slack 앱의 **OAuth & Permissions → Redirect URLs**에는 이 주소 뒤에 `/oauth2callback`을 붙여 등록하고 **Save URLs**를 누릅니다.

## 6. DB 점검

이미지를 만들고 MySQL을 켭니다. 처음에는 몇 분 걸립니다.

```bash
sudo docker compose build && sudo docker compose up -d mysql
```

```bash
sudo docker compose --profile tools run --rm migrate python -m meeting db-check
```

```
[확인] 접속: MySQL 8.4.x
[확인] 암호화: TLS_AES_256_GCM_SHA384
[확인] 테이블 만들기: 만들고 지울 수 있습니다
[확인] 한국어 검색: ngram으로 단어 일부를 찾았습니다
```

네 줄이 모두 `[확인]`이면 다음으로 갑니다.

## 7. 실행

```bash
sudo docker compose --profile tools run --rm migrate
```

```bash
sudo docker compose up -d
```

1. 회사에서 `https://<MEETING_PUBLIC_HOST>`를 열어 로그인합니다.
2. **휴대전화 데이터처럼 회사 밖 네트워크에서는 열리지 않아야 합니다.** 꼭 확인하세요.
3. 인증서 오류가 나면 `sudo docker compose logs caddy`를 봅니다. 대개 A 레코드가 다르거나 80 포트가 막힌 경우입니다.
4. 수집할 Slack 채널에 봇을 초대하고, 관리 화면에서 **Slack 채널 목록 새로고침**을 누른 뒤 채널을 켭니다.
5. 9절의 **DB 백업 켜기**를 먼저 하고, 한 번 직접 수집해 봅니다. 백업이 없으면 `warning`과 함께 "DB 백업 파일이 없습니다"가 나옵니다.

   ```bash
   sudo docker compose exec scheduler python -m meeting daily
   ```

**화면이 열리지 않거나 로그인이 안 되면**

| 보이는 것 | 원인 |
|---|---|
| 연결 시간 초과 | 지금 인터넷의 IP가 `meeting-https` 규칙의 IP와 다르거나, 규칙이 다른 프로젝트에 있음 |
| Slack의 "결함이 있습니다" 화면 | `MEETING_SLACK_CLIENT_ID`에 App ID를 넣음 |
| `redirect_uri did not match` | Slack 앱에 저장한 Redirect URL이 `MEETING_PUBLIC_URL`에 `/oauth2callback`을 붙인 주소와 다름 |
| "회사 Slack 워크스페이스 계정으로만…" | `MEETING_SLACK_TEAM_ID`가 다름 |
| "권한이 없습니다" | `MEETING_ADMIN_EMAILS`가 Slack 계정의 이메일과 다름 |

`.env`의 로그인 설정을 고친 뒤에는 `sudo docker compose up -d --force-recreate webapp`을 실행해야 적용됩니다.

**사내 LLM이 아직 없으면** `.env`의 `MEETING_SCHEDULE_DIGEST_CRON=`을 비우고 `sudo docker compose up -d`를 실행하세요. 수집과 조회만 쓰고, 금요일마다 실패 알림이 오지 않습니다.

일정, 알림, 자동 실행 기록, 2주 확인은 setup.md 14절과 같습니다. 명령에서 `-f compose.prod.yml`은 빼고, 앞에 `sudo`를 붙여 쓰세요.

### 기존 운영 서버의 조회 화면 전환

Streamlit 화면을 쓰던 서버를 React 화면으로 바꿀 때 한 번만 합니다. DB 마이그레이션은 없습니다. 전환 후 모든 사용자가 다시 로그인해야 합니다. **모두 VM 안(`...@meeting-vm`)에서 실행하고, 실패하면 다음 단계로 넘어가지 마세요.**

1. 백업하고, 지금 버전에 `before-react`라는 표시를 남깁니다. 되돌릴 때 씁니다.

   ```bash
   cd /opt/the-meeting && sudo systemctl start meeting-backup.service && sudo git tag before-react && sudo git log -1 --oneline before-react && sudo ls -l backups | tail -1
   ```

   `tag 'before-react' already exists`가 나오면 이미 남긴 것이니 그대로 2번으로 갑니다.

2. 기존 로그인 설정을 `.env`로 옮깁니다. 아래를 통째로 붙여넣습니다. 비밀값은 화면에 나오지 않고, 여러 번 실행해도 됩니다.

   ```bash
   sudo python3 - <<'EOF'
   import re, secrets, tomllib
   auth = tomllib.load(open(".streamlit/secrets.toml", "rb"))["auth"]
   cookie = auth["cookie_secret"]
   new = {
       "MEETING_SLACK_CLIENT_ID": auth["slack"]["client_id"],
       "MEETING_SLACK_CLIENT_SECRET": auth["slack"]["client_secret"],
       "MEETING_SESSION_SECRET": cookie if len(cookie) >= 32 else secrets.token_hex(32),
       "MEETING_PUBLIC_URL": auth["redirect_uri"].removesuffix("/oauth2callback"),
   }
   if any("'" in v for v in new.values()):
       raise SystemExit("값에 작은따옴표가 있어 옮기지 않았습니다. .env에 직접 넣으세요")
   lines = open(".env", encoding="utf-8").read().splitlines()
   lines = [l for l in lines if l.split("=")[0].strip() not in new]
   lines += [f"{k}='{v}'" for k, v in new.items()]
   open(".env", "w", encoding="utf-8").write("\n".join(lines) + "\n")
   ok = re.fullmatch(r"\d+\.\d+", new["MEETING_SLACK_CLIENT_ID"])
   print("옮겼습니다:", new["MEETING_PUBLIC_URL"], "" if ok else "/ Client ID가 숫자.숫자 모양이 아닙니다. 확인하세요")
   EOF
   ```

   | 기존 값 | 새 설정 |
   |---|---|
   | `auth.slack.client_id` | `MEETING_SLACK_CLIENT_ID` |
   | `auth.slack.client_secret` | `MEETING_SLACK_CLIENT_SECRET` |
   | `auth.cookie_secret` | `MEETING_SESSION_SECRET` (32자보다 짧으면 새로 만듭니다) |
   | `auth.redirect_uri`에서 `/oauth2callback`을 뺀 주소 | `MEETING_PUBLIC_URL` |

3. 새 코드를 받습니다. **이번에는 `git pull`을 쓰지 않습니다.** 2026-12-24에 `main`의 커밋 기록을 새로 써서, 그 전에 받은 서버에서는 `divergent branches`나 `unrelated histories` 오류로 실패합니다. `.env`, `.streamlit/secrets.toml`, `backups`는 그대로 남습니다.

   ```bash
   sudo git fetch origin && sudo git switch -C main origin/main && grep 'FROM node:24-slim' Dockerfile && grep 'uvicorn' compose.prod.yml
   ```

   마지막에 `FROM node...`와 `uvicorn...` 두 줄이 보여야 합니다. `local changes ... would be overwritten`이 나오면 서버에서 직접 고친 파일이 있는 것입니다. `sudo git status --short`로 어떤 파일인지 확인하고, 필요한 내용을 따로 적어 두세요.

4. 이미지를 만들고 **조회 화면만** 먼저 바꿉니다. 몇 분 걸립니다.

   ```bash
   sudo docker compose build webapp && sudo docker compose up -d --no-deps --force-recreate --wait webapp && curl -fsS http://127.0.0.1:8501/api/health
   ```

   `{"ok":true}`가 나와야 합니다. 나오지 않으면 `sudo docker compose logs --tail 30 webapp`을 봅니다. 빠진 설정의 이름이 나옵니다.

5. 회사에서 HTTPS 주소를 열고 관리자 계정으로 Slack에 다시 로그인합니다. 발언 조회, 주간 자료, 관리가 모두 열리는지 확인합니다. 이전 화면이 보이면 새로고침합니다.
6. **스케줄러도 새 버전으로 바꿉니다.** 하지 않으면 매일 수집이 이전 코드로 계속 돕니다. 수집이 도는 03:00 무렵은 피하세요.

   ```bash
   sudo docker compose up -d && sudo docker compose exec scheduler python -m meeting daily
   ```

   `ok:`로 시작하면 정상입니다. `warning:`이면 뒤에 이유가 나옵니다.

7. 며칠 써 보고 문제가 없으면 `.streamlit/secrets.toml`을 삭제합니다. 되돌릴 때 이전 화면이 이 파일을 읽으므로 그 전에는 지우지 마세요. 다음부터는 10절의 **새 버전 올리기**대로 `git pull`을 쓰면 됩니다.

**문제가 생기면 복구하기**

1번에서 표시한 버전으로 돌아갑니다. 이전 버전은 모르는 설정을 무시하므로 `.env`에 추가한 네 값은 그대로 둡니다. 단, `MEETING_SCHEDULE_DIGEST_CRON=`을 비워 두었다면 먼저 `0 16 * * fri`로 바꿉니다. PR #7 이전 버전은 빈 값을 받지 않아 시작하지 못합니다. 화면과 스케줄러가 같은 이미지를 쓰므로 함께 되돌립니다.

```bash
sudo git switch --detach before-react && sudo docker compose build webapp && sudo docker compose up -d --force-recreate webapp scheduler
```

HTTPS 주소에서 이전 화면이 열리는지 확인하고 Slack으로 로그인해 조회와 관리 기능을 확인합니다. 다시 전환할 때는 3번부터 합니다.

## 8. 사내 LLM 연결 (WireGuard)

GPU 서버가 VM으로 먼저 연결하므로 사내 방화벽에 들어오는 포트를 열 필요가 없습니다. 나가는 UDP 51820이 막혀 있으면 네트워크 담당자에게 요청하세요.

1. VM과 GPU 서버 **양쪽에서** 설치하고 키를 만듭니다(Ubuntu 기준). 두 번째 명령이 보여주는 값이 그 서버의 **공개 키**입니다. 상대 서버 설정에 넣으니 적어 두세요.

   ```bash
   sudo apt-get update && sudo apt-get install -y wireguard
   ```

   ```bash
   wg genkey | sudo tee /etc/wireguard/private.key | wg pubkey && sudo chmod 600 /etc/wireguard/private.key
   ```

   **개인 키**는 아래로 봅니다. 그 서버의 설정 파일에만 넣고 밖으로 옮기지 않습니다.

   ```bash
   sudo cat /etc/wireguard/private.key
   ```

2. VM에서 `sudo nano /etc/wireguard/wg0.conf`로 아래 내용을 넣습니다.

   ```ini
   [Interface]
   Address = 10.66.0.1/24
   ListenPort = 51820
   PrivateKey = <VM 개인 키>

   [Peer]
   PublicKey = <GPU 서버 공개 키>
   AllowedIPs = 10.66.0.2/32
   ```

3. GPU 서버에서도 `sudo nano /etc/wireguard/wg0.conf`로 아래 내용을 넣습니다.

   ```ini
   [Interface]
   Address = 10.66.0.2/24
   MTU = 1380
   PrivateKey = <GPU 서버 개인 키>

   [Peer]
   PublicKey = <VM 공개 키>
   Endpoint = <VM 공인 IP>:51820
   AllowedIPs = 10.66.0.1/32
   PersistentKeepalive = 25
   ```

4. 양쪽에서 `sudo chmod 600 /etc/wireguard/wg0.conf` 뒤 `sudo systemctl enable --now wg-quick@wg0`을 실행합니다. `10.66.0.x`가 사내에서 이미 쓰는 대역이면 다른 사설 대역으로 바꾸세요.
5. GPU 서버의 방화벽에서 `10.66.0.1`은 vLLM 포트(8000)에만 접속하게 합니다. VM이 뚫려도 사내의 다른 곳으로 가지 못하게 하기 위해서입니다. vLLM은 `--api-key`를 켜 둡니다.
6. `.env`의 아래 줄을 고칩니다. 모델 이름과 키는 GPU 서버의 vLLM 설정과 같아야 합니다(setup.md 7절).

   ```
   MEETING_LLM_BASE_URL=http://10.66.0.2:8000/v1
   MEETING_LLM_MODEL=<vLLM에 올린 모델 이름>
   MEETING_LLM_API_KEY=<vLLM --api-key 값>
   ```

   ```bash
   sudo docker compose up -d
   ```

   ```bash
   sudo docker compose exec scheduler python -m meeting digest --no-publish
   ```

**연결이 끊기면** 수집과 조회는 그대로 되고, 주간 자료만 1시간 간격으로 최대 3번 다시 시도한 뒤 운영 채널로 알립니다. 외부 LLM으로 대신 보내지 않습니다.

## 9. 백업과 복구

두 가지를 함께 씁니다. 둘 다 대화 원문이 들어 있습니다.

| | DB 백업 | 디스크 스냅샷 |
|---|---|---|
| 대비하는 것 | 잘못 지운 데이터, DB 고장 | VM이나 디스크가 통째로 사라짐 |
| 언제 / 보관 | 매일 02:30 (한국 시간) / 14일 | 매일 / 14일 |
| 위치 | VM의 `/opt/the-meeting/backups` | Google Cloud 서울 |

### DB 백업 켜기

```bash
sudo cp deploy/meeting-backup.* /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now meeting-backup.timer
```

```bash
sudo systemctl start meeting-backup.service && sudo ls -l backups
```

실패하면 `sudo journalctl -u meeting-backup.service`를 봅니다. 최근 24시간 안에 만든 백업이 없으면 매일 작업이 운영 채널로 알립니다.

### 백업을 사내로 옮기기

서비스를 그만두거나 체험이 끝나기 전에 합니다. 백업 파일은 root만 읽을 수 있어서 먼저 내 폴더로 복사합니다.

```bash
sudo systemctl start meeting-backup.service && sudo sh -c 'cp "$(ls -t backups/meeting-*.sql.gz | head -1)" /tmp/meeting-export.sql.gz' && sudo mv /tmp/meeting-export.sql.gz ~/ && sudo chown "$USER" ~/meeting-export.sql.gz && gunzip -t ~/meeting-export.sql.gz && echo OK
```

`OK`가 나오면 SSH 창 위쪽의 **파일 다운로드**에 `meeting-export.sql.gz`를 입력해 받습니다. Cloud Shell로 접속했다면 Cloud Shell에서 아래를 실행한 뒤 Cloud Shell의 **다운로드** 메뉴로 받습니다.

```bash
gcloud compute scp meeting-vm:meeting-export.sql.gz . --zone=<VM 영역> --tunnel-through-iap
```

받은 파일이 열리는지 확인한 뒤 VM과 Cloud Shell의 사본을 지웁니다. 받은 파일은 접근이 제한된 곳에 두세요.

```bash
rm ~/meeting-export.sql.gz
```

### 스냅샷 켜기

1. **☰ → Compute Engine → 스냅샷 → 스냅샷 일정 → 스냅샷 일정 만들기**

| 항목 | 값 |
|---|---|
| 이름 | `meeting-daily` |
| 리전 | **asia-northeast3 (서울)** |
| 스냅샷 위치 | **리전 → asia-northeast3**. 멀티 리전은 해외에도 저장될 수 있어 고르지 않습니다 |
| 빈도 / 시작 시간 | 매일 / 04:00~05:00 (시간대가 UTC라면 19:00~20:00) |
| 다음 이후 자동 삭제 | 14일 |
| 삭제 규칙 | 소스 디스크를 삭제해도 **스냅샷 유지** |

2. **Compute Engine → 디스크 → meeting-vm → 수정**에서 **스냅샷 일정**을 `meeting-daily`로 고르고 저장합니다.
3. 다음 날 **스냅샷** 목록에 하나가 생겼는지 확인합니다.

1번과 2번은 Cloud Shell에서 아래 명령으로 대신할 수 있습니다(`19:00`은 UTC, 한국 시간 04:00).

```bash
gcloud compute resource-policies create snapshot-schedule meeting-daily --project=<프로젝트 ID> --region=asia-northeast3 --daily-schedule --start-time=19:00 --max-retention-days=14 --on-source-disk-delete=keep-auto-snapshots --storage-location=asia-northeast3 && gcloud compute disks add-resource-policies meeting-vm --project=<프로젝트 ID> --zone=<VM 영역> --resource-policies=meeting-daily
```

소스 디스크를 지우면 남은 스냅샷이 자동으로 지워지지 않을 수 있습니다(**확인 필요**). 그만 쓸 때는 직접 지우세요.

### 복구 연습 (운영 시작 때 한 번, 이후 분기마다)

운영 DB는 건드리지 않습니다.

```bash
sudo docker run -d --name restore-test -e MYSQL_ROOT_PASSWORD=restore-test -e MYSQL_DATABASE=meeting mysql:8.4
```

켜질 때까지 기다립니다. 1분쯤 걸립니다.

```bash
until sudo docker exec -e MYSQL_PWD=restore-test restore-test mysql -h127.0.0.1 -uroot -e "SELECT 1" >/dev/null 2>&1; do sleep 2; done; echo "준비됐습니다"
```

가장 최근 백업을 넣습니다.

```bash
sudo sh -c 'gunzip -c "$(ls -t backups/meeting-*.sql.gz | head -1)" | docker exec -i -e MYSQL_PWD=restore-test restore-test mysql -uroot meeting'
```

운영 DB와 건수를 비교합니다. 백업 뒤에 수집이나 화면 변경이 있었다면 그만큼 다를 수 있습니다. 비교하기 전에 `sudo systemctl start meeting-backup.service`로 백업을 새로 만들면 같아야 합니다.

```bash
Q="SELECT (SELECT COUNT(*) FROM messages) AS 메시지, (SELECT COUNT(*) FROM people) AS 사람, (SELECT COUNT(*) FROM channels) AS 채널, (SELECT MAX(created_at) FROM messages) AS 마지막글"
echo "[운영 DB]"; sudo docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -t --default-character-set=utf8mb4 -umeeting meeting' <<< "$Q"
echo "[되살린 DB]"; sudo docker exec -i -e MYSQL_PWD=restore-test restore-test mysql -t --default-character-set=utf8mb4 -uroot meeting <<< "$Q"
```

확인이 끝나면 지웁니다. 대화 원문이 들어 있으니 남겨 두지 마세요.

```bash
sudo docker rm -fv restore-test
```

### 데이터를 되돌릴 때 (VM은 멀쩡함)

백업을 만든 뒤의 데이터는 사라집니다. 최근 7일의 대화는 다음 수집에서 다시 채워지지만, 그 뒤에 바꾼 권한이나 계정 연결은 다시 해야 합니다.

1. 앱과 **백업 타이머**를 멈춥니다. 타이머를 그대로 두면 덜 채워진 DB가 최신 백업으로 저장될 수 있습니다.

   ```bash
   sudo systemctl stop meeting-backup.timer && sudo docker compose stop scheduler webapp
   ```

2. 지금 상태도 한 번 백업해 둡니다: `sudo systemctl start meeting-backup.service`. DB가 고장 나 실패하면 건너뜁니다.
3. 되돌릴 파일이 온전한지 확인합니다. **`OK`가 나오지 않으면 멈추고** 다른 백업을 고르세요.

   ```bash
   sudo gunzip -t backups/<백업 파일> && echo OK
   ```

4. **지금 DB를 비웁니다. 되돌릴 수 없습니다.** 비우지 않으면 백업 뒤에 새 버전이 만든 표가 남아 6번이 실패할 수 있습니다.

   ```bash
   sudo docker compose exec mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -umeeting -e "DROP DATABASE meeting; CREATE DATABASE meeting"'
   ```

5. 백업을 넣습니다.

   ```bash
   sudo sh -c 'gunzip -c backups/<백업 파일> | docker compose exec -T mysql sh -c "MYSQL_PWD=\$MYSQL_PASSWORD mysql -umeeting meeting"'
   ```

6. 스키마를 맞추고 다시 켭니다.

   ```bash
   sudo docker compose --profile tools run --rm migrate && sudo docker compose up -d && sudo systemctl start meeting-backup.timer
   ```

### VM이 사라졌을 때

1. **Compute Engine → 스냅샷**에서 가장 최근 것을 열고 **인스턴스 만들기**를 누릅니다.
2. 4절의 표와 똑같이 맞춥니다. 부팅 디스크는 스냅샷 그대로 두고, 외부 IP는 `meeting-ip`, 태그는 `meeting`입니다.
3. 켜지면 컨테이너와 WireGuard도 함께 뜹니다. `sudo docker compose ps`로 확인하고, 새 디스크에 스냅샷 일정을 다시 연결합니다.

## 10. 운영 중 확인

**VM이 멈추면 Slack 알림도 멈춥니다.** Google이 밖에서 확인하게 해 두세요.

1. **☰ → Monitoring → 업타임 체크 → 업타임 체크 만들기**
2. 프로토콜 **TCP**, 리소스 유형 **URL**, 호스트 이름 `<MEETING_PUBLIC_HOST>`, 포트 **80**, 확인 주기 **5분**
3. 알림 채널에 담당자 **이메일**을 넣습니다. HTTPS는 회사 IP에만 열려 있어 80 포트로 확인합니다.

**메모리가 부족한지 보기**

```bash
free -h && sudo docker stats --no-stream
```

`available`이 300MB 아래로 자주 내려가거나 컨테이너가 자꾸 다시 시작하면, VM을 **중지 → 수정 → 머신 유형**에서 `e2-standard-2`(8GB)로 올리고 다시 시작합니다. 요금이 올라갑니다. 4GB로 충분한지는 **확인 필요**입니다.

**새 버전 올리기** (먼저 백업하고, 실패하면 거기서 멈춥니다)

Streamlit 화면을 쓰던 서버라면 7절의 **기존 운영 서버의 조회 화면 전환**을 먼저 하세요. 이 명령은 `git pull`에서 멈춥니다.

```bash
sudo systemctl start meeting-backup.service && sudo git pull && sudo docker compose build && sudo docker compose --profile tools run --rm migrate && sudo docker compose up -d
```
