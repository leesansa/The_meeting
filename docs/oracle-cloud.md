# Oracle Cloud 배포 안내

조회 화면과 스케줄러를 Oracle Cloud VM에서, DB를 상시 무료(Always Free) MySQL HeatWave에서 돌리는 방법입니다.
사내 서버 한 대에 MySQL까지 함께 띄우는 방법은 [setup.md](setup.md) 14절에 있습니다. 토큰 발급과 화면 사용법도 setup.md를 보세요.

```
직원 브라우저 ──HTTPS(회사 IP만)──▶ VM: caddy ─▶ webapp ─┐
                                      scheduler ────────┼─암호화, 사설 주소─▶ MySQL HeatWave
사내 GPU 서버(vLLM) ──WireGuard──▶ VM ◀─ scheduler(요약)  └─ backup(매일 02:30)
```

> 이 안내는 실제 Oracle 계정에서 돌려 보지 않고 작성했습니다. 콘솔 메뉴 이름은 다를 수 있고, 확인하지 못한 내용은 **확인 필요**로 표시했습니다.

## 1. 시작 전 확인

- [ ] **보안·개인정보 담당자 승인.** 직원 대화 원문과 백업이 해외(싱가포르)에 저장됩니다. 개인정보 보호법 제28조의8(국외 이전)에 따라 무엇이 필요한지 담당자나 법무팀에 확인하세요. **승인 전에는 시험용 Slack 워크스페이스만 연결하세요.**
- [ ] **자리 확인.** 콘솔의 **Governance → Limits, Quotas and Usage**에서 싱가포르의 `MySQL.Free`와 Ampere A1 한도를 봅니다. 만들 때 "out of capacity"가 나오면 다른 가용성 도메인을 고르거나 며칠 뒤 다시 시도하세요.
- [ ] **회사 공인 IP.** 고정 IP여야 합니다. 바뀌는 IP라면 바뀔 때마다 보안 규칙을 고쳐야 합니다.
- [ ] **도메인.** 조회 화면 주소(예: `meeting.example.com`)로 쓸 도메인이 필요합니다. Slack 로그인은 HTTPS 주소만 받습니다.

**체험 기간이 끝나기 전에** (30일 또는 크레딧 소진 중 먼저 오는 때)

- [ ] VM과 DB의 상세 화면에 **Always Free** 표시가 있는지 확인합니다. 표시가 없는 자원은 유료로 전환하지 않으면 데이터와 함께 삭제됩니다.
- [ ] A1 VM이 **모두 합쳐 2 OCPU, 메모리 12GB 이하**인지 확인합니다. 넘으면 A1 VM이 전부 정지되고 나중에 삭제될 수 있습니다.

## 2. 네트워크

**Networking → Virtual cloud networks → Start VCN Wizard → Create VCN with Internet Connectivity**로 공용 서브넷과 사설 서브넷을 함께 만듭니다. 예시 주소는 VCN `10.0.0.0/16`, 공용 `10.0.0.0/24`(VM), 사설 `10.0.1.0/24`(DB)입니다.

들어오는 규칙(Ingress)은 아래만 둡니다. 마법사가 만든 "22번을 전체(`0.0.0.0/0`)에 허용"은 관리자 IP로 바꾸세요.

| 서브넷 | 포트 | 허용할 곳 | 용도 |
|---|---|---|---|
| 공용 | TCP 443 | 회사 공인 IP | 조회 화면 |
| 공용 | TCP 80 | 전체 | HTTPS 인증서 발급. 화면은 나오지 않고 443으로 넘기기만 합니다 |
| 공용 | TCP 22 | 관리자 IP, 백업을 가져갈 사내 서버의 공인 IP | SSH |
| 공용 | UDP 51820 | 회사 공인 IP | 사내 GPU 서버와 잇는 WireGuard |
| 사설 | TCP 3306 | `10.0.0.0/24` | VM에서 DB로 |

**DB 포트(3306)와 8501은 인터넷에 열지 마세요.**

## 3. DB 만들기

1. **Databases → HeatWave MySQL → DB Systems → Create DB system**에서 **Always Free**를 고릅니다. 버전은 **8.4**, 네트워크는 2절의 **사설** 서브넷입니다.
2. 관리자 이름과 비밀번호를 정합니다. 이 계정은 아래 앱 계정을 만들 때만 쓰고, `.env`에는 넣지 않습니다.
3. 만들어지면 상세 화면의 **Private IP address**를 적어 둡니다.

## 4. VM 만들기

1. **Compute → Instances → Create instance**: 이미지 **Ubuntu 24.04**, 모양 **VM.Standard.A1.Flex**(2 OCPU, 12GB), 네트워크는 **공용** 서브넷, 공인 IP 할당.
2. 공인 IP를 **예약(Reserved)** IP로 바꾸고, 도메인의 A 레코드를 그 IP로 지정합니다.
3. SSH로 접속해 [Docker 공식 안내](https://docs.docker.com/engine/install/ubuntu/)대로 Docker Engine과 Compose를 설치합니다.
4. Oracle의 Ubuntu 이미지는 자체 방화벽(iptables)으로 SSH 말고는 막아 둡니다. WireGuard 포트를 엽니다. 80과 443은 Docker가 스스로 열어서 보통 필요 없습니다.

   ```bash
   sudo iptables -I INPUT -p udp --dport 51820 -j ACCEPT && sudo netfilter-persistent save
   ```

5. 저장소를 `/opt/the-meeting`에 받습니다. 백업 타이머가 이 경로를 씁니다. 이후 명령은 모두 이 폴더에서 실행합니다.

## 5. DB 계정과 점검

1. VM에서 관리자 계정으로 접속합니다. 비밀번호는 물어볼 때 입력합니다.

   ```bash
   sudo docker run --rm -it mysql:8.4 mysql --ssl-mode=REQUIRED -h <DB 사설 IP> -u <관리자 이름> -p
   ```

2. DB와 앱 전용 계정을 만듭니다. 앱 계정은 `meeting` DB만 쓸 수 있고, 암호화된 접속만 됩니다.

   ```sql
   CREATE DATABASE meeting CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
   CREATE USER 'meeting'@'%' IDENTIFIED BY '<앱 비밀번호>' REQUIRE SSL;
   GRANT ALL PRIVILEGES ON meeting.* TO 'meeting'@'%';
   ```

3. `.env.example`을 `.env`로 복사하고 아래를 채웁니다. 나머지 토큰은 setup.md 1~13절을 따릅니다.

   ```
   MEETING_DB_HOST=<DB 사설 IP>
   MEETING_DB_USER=meeting
   MEETING_DB_PASSWORD='<앱 비밀번호>'
   MEETING_PUBLIC_HOST=meeting.example.com
   MEETING_OPS_SLACK_CHANNEL=<운영 채널 ID>
   ```

   운영 채널은 setup.md 14절 2번대로 준비합니다(`chat:write` 권한과 봇 초대). **비워 두면 수집 실패와 백업 경고가 Slack으로 오지 않고** 컨테이너 로그에만 남습니다.

   비밀번호에 `$`가 있으면 Compose가 변수로 읽으니 작은따옴표로 감쌉니다. `sudo chown root:root .env && sudo chmod 600 .env`로 다른 계정이 읽지 못하게 하세요.

4. **다른 일을 하기 전에 DB를 점검합니다.**

   ```bash
   sudo docker compose -f compose.oracle.yml build
   ```

   ```bash
   sudo docker compose -f compose.oracle.yml --profile tools run --rm migrate python -m meeting db-check
   ```

   ```
   [확인] 접속: MySQL 8.4.x
   [확인] 암호화: TLS_AES_256_GCM_SHA384
   [확인] 테이블 만들기: 만들고 지울 수 있습니다
   [확인] 한국어 검색: ngram으로 단어 일부를 찾았습니다
   ```

   **"한국어 검색"이 실패하면 여기서 멈추세요.** 이 DB로는 조회 화면의 검색을 쓸 수 없습니다. HeatWave에서 ngram이 되는지는 **확인 필요**이며, 이 점검이 그 확인입니다.

> 앱은 암호화되지 않은 DB 접속을 거부합니다. 서버 인증서까지 검증하려면 인증서를 발급한 CA 파일을 컨테이너에 연결하고 `MEETING_DB_SSL_CA`에 경로를 넣습니다. DB가 같은 VCN의 사설 주소에 있어 기본 구성에서는 검증하지 않습니다.

## 6. 실행

1. `.streamlit/secrets.toml`을 만듭니다(setup.md 1절). `redirect_uri`와 Slack 앱의 Redirect URL은 `https://<MEETING_PUBLIC_HOST>/oauth2callback`입니다. 컨테이너의 앱 계정(UID 10001)만 읽게 합니다.

   ```bash
   sudo chown 10001 .streamlit/secrets.toml && sudo chmod 400 .streamlit/secrets.toml
   ```

2. DB 스키마를 올리고 실행합니다.

   ```bash
   sudo docker compose -f compose.oracle.yml --profile tools run --rm migrate
   ```

   ```bash
   sudo docker compose -f compose.oracle.yml up -d
   ```

3. 회사에서 `https://<MEETING_PUBLIC_HOST>`를 열어 로그인합니다. **휴대전화 데이터처럼 회사 밖 네트워크에서는 열리지 않아야 합니다.** 꼭 확인하세요.
4. 인증서 오류가 나면 `sudo docker compose -f compose.oracle.yml logs caddy`를 봅니다. 대개 A 레코드가 다르거나 80 포트가 막힌 경우입니다.

일정, 알림, 자동 실행 기록, 2주 확인은 setup.md 14절과 같습니다. 명령의 `compose.prod.yml`만 `compose.oracle.yml`로 바꾸세요.

## 7. 사내 LLM 연결 (WireGuard)

GPU 서버가 VM으로 먼저 연결하므로 사내 방화벽에 들어오는 포트를 열 필요가 없습니다. 나가는 UDP 51820이 막혀 있으면 네트워크 담당자에게 요청하세요.

1. 양쪽에 `wireguard`를 설치하고 각각 키를 만듭니다. 개인 키는 그 서버 밖으로 옮기지 않습니다.

   ```bash
   wg genkey | sudo tee /etc/wireguard/private.key | wg pubkey && sudo chmod 600 /etc/wireguard/private.key
   ```

2. VM의 `/etc/wireguard/wg0.conf`

   ```ini
   [Interface]
   Address = 10.66.0.1/24
   ListenPort = 51820
   PrivateKey = <VM 개인 키>

   [Peer]
   PublicKey = <GPU 서버 공개 키>
   AllowedIPs = 10.66.0.2/32
   ```

3. GPU 서버의 `/etc/wireguard/wg0.conf`

   ```ini
   [Interface]
   Address = 10.66.0.2/24
   PrivateKey = <GPU 서버 개인 키>

   [Peer]
   PublicKey = <VM 공개 키>
   Endpoint = <VM 공인 IP>:51820
   AllowedIPs = 10.66.0.1/32
   PersistentKeepalive = 25
   ```

4. 양쪽에서 `sudo chmod 600 /etc/wireguard/wg0.conf` 뒤 `sudo systemctl enable --now wg-quick@wg0`을 실행합니다. `10.66.0.x`가 사내에서 이미 쓰는 대역이면 다른 사설 대역으로 바꾸세요.
5. GPU 서버의 방화벽에서 `10.66.0.1`은 vLLM 포트(8000)에만 접속하게 합니다. VM이 뚫려도 사내의 다른 곳으로 가지 못하게 하기 위해서입니다. vLLM은 `--api-key`를 켜 둡니다.
6. `.env`에 `MEETING_LLM_BASE_URL=http://10.66.0.2:8000/v1`을 넣고 `up -d`를 다시 실행한 뒤 확인합니다.

   ```bash
   sudo docker compose -f compose.oracle.yml exec scheduler python -m meeting digest --no-publish
   ```

**연결이 끊기면** 수집과 조회는 그대로 되고, 주간 자료만 1시간 간격으로 최대 3번 다시 시도한 뒤 운영 채널로 알립니다. 외부 LLM으로 대신 보내지 않습니다.

## 8. 백업과 복구

무료 DB의 자동 백업은 1일치뿐이라, VM이 매일 02:30(한국 시간)에 따로 백업합니다. `/opt/the-meeting/backups`에 14일치(`BACKUP_KEEP_DAYS`)를 둡니다.

1. 타이머를 설치하고 한 번 직접 돌려 봅니다.

   ```bash
   sudo cp deploy/oracle/meeting-backup.* /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now meeting-backup.timer
   ```

   ```bash
   sudo systemctl start meeting-backup.service && sudo ls -l backups
   ```

   실패하면 `sudo journalctl -u meeting-backup.service`를 봅니다. 최근 24시간 안에 만든 백업이 없으면 매일 작업이 운영 채널로 알립니다.

2. **백업을 사내에도 한 벌 둡니다.** VM이 회수되면 VM 안의 백업도 함께 사라집니다. 사내 서버의 cron에서 매일 가져오세요. 백업 파일은 VM의 root만 읽을 수 있어서 `--rsync-path`가 필요합니다. 뒤의 `find`는 복사가 성공했을 때만 30일 지난 사본을 지웁니다.

   ```bash
   rsync -a --rsync-path="sudo rsync" ubuntu@<VM 공인 IP>:/opt/the-meeting/backups/ <사내 백업 폴더>/ && find <사내 백업 폴더> -name 'meeting-*.sql.gz' -mtime +30 -delete
   ```

   - 처음 한 번은 직접 실행해 파일이 도착했는지 확인하세요. **이 복사가 실패해도 시스템은 알려주지 않습니다.** cron 실패 메일 등을 켜 두세요.
   - 이 SSH 키로는 VM 전체를 관리할 수 있으니, 전용 키를 만들어 그 서버에만 두세요. 백업에는 대화 원문이 들어 있으니 폴더 접근도 제한합니다.

3. **복구 연습**을 운영 시작 때 한 번, 이후 분기마다 합니다. 운영 DB는 건드리지 않습니다.

   ```bash
   sudo docker run -d --name restore-test -e MYSQL_ROOT_PASSWORD=restore-test -e MYSQL_DATABASE=meeting mysql:8.4
   ```

   1분쯤 뒤에 가장 최근 백업을 넣고 건수를 봅니다.

   ```bash
   sudo sh -c 'gunzip -c "$(ls -t backups/meeting-*.sql.gz | head -1)" | docker exec -i -e MYSQL_PWD=restore-test restore-test mysql -uroot meeting'
   ```

   ```bash
   sudo docker exec -e MYSQL_PWD=restore-test restore-test mysql -uroot meeting -e "SELECT COUNT(*), MAX(created_at) FROM messages"
   ```

   확인이 끝나면 지웁니다. 대화 원문이 들어 있으니 남겨 두지 마세요.

   ```bash
   sudo docker rm -fv restore-test
   ```

### 실제로 복구할 때

1. 앱과 **백업 타이머**를 멈춥니다. 타이머를 그대로 두면 덜 채워진 DB가 최신 백업으로 저장될 수 있습니다.

   ```bash
   sudo systemctl stop meeting-backup.timer && sudo docker compose -f compose.oracle.yml stop scheduler webapp
   ```

2. 새 DB에 5절 1~2번대로 DB와 앱 계정을 만들고, `.env`의 `MEETING_DB_HOST`를 새 주소로 바꾼 뒤 `db-check`를 실행합니다.
3. 앱 비밀번호를 입력하고(화면에 보이지 않습니다) 백업을 넣습니다.

   ```bash
   read -rs MYSQL_PWD && export MYSQL_PWD
   ```

   ```bash
   sudo gunzip -c backups/<백업 파일> | sudo --preserve-env=MYSQL_PWD docker run --rm -i -e MYSQL_PWD mysql:8.4 mysql --ssl-mode=REQUIRED -h <새 DB 사설 IP> -u meeting meeting
   ```

   ```bash
   unset MYSQL_PWD
   ```

4. `migrate`와 `up -d`를 실행하고, 조회 화면에서 최근 메시지를 확인한 뒤 타이머를 다시 켭니다.

   ```bash
   sudo systemctl start meeting-backup.timer
   ```

## 9. VM이 멈추거나 회수될 때

- Oracle은 7일 동안 CPU(95번째 백분위), 네트워크, 메모리 사용률이 **모두 20% 미만**인 무료 A1 VM을 회수할 수 있습니다. 이 시스템은 하루 한 번만 바쁘므로 대상이 될 수 있습니다.
- VM이 멈추면 알림을 보낼 주체도 함께 멈춥니다. **외부에서 확인하는 습관이 필요합니다.** 매주 금요일 주간 자료가 올라오지 않으면 먼저 VM 상태를 보세요.
- 멈춰 있으면 콘솔에서 다시 켭니다. 컨테이너는 자동으로 뜨고, 다음 수집이 최근 7일을 다시 훑습니다.
- 삭제됐다면 4절부터 다시 만듭니다. DB는 따로 있어서 남습니다. `.env`, `secrets.toml`, WireGuard 설정은 회사의 비밀 관리 도구에 보관해 두세요.
- 종량제(Pay As You Go)로 바꾸면 회수 대상에서 빠지는지는 **확인 필요**입니다. Oracle에 문의하세요. 사용률을 올리려고 가짜 부하를 돌리지는 마세요.

## 10. 비용

- 이 안내의 VM 1대, DB 1개, VCN은 무료 한도 안에서 쓰는 구성입니다. 유료 자원을 만들거나 한도를 넘으면 체험 크레딧이 줄고, 종량제 계정에서는 요금이 나옵니다.
- 종량제로 바꿨다면 **Billing & Cost Management → Budgets**에서 적은 금액의 예산 알림을 만들어 두세요.
