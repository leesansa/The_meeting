# Oracle Cloud 배포 구현 계획

> **쓰지 않는 계획 (2026-12-22):** 싱가포르 리전에 무료 VM 자리가 없어 그만뒀습니다. `2026-12-22-google-cloud-deploy.md`가 이 계획을 대신합니다.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 조회 화면과 스케줄러를 Oracle Cloud VM에서, DB를 Oracle Cloud의 상시 무료 MySQL HeatWave에서 돌릴 수 있게 한다.

**Architecture:** VM과 DB를 같은 VCN에 두고 DB는 사설 주소로만 접속한다. 사내 LLM은 GPU 서버에 그대로 두고 WireGuard로 잇는다(GPU 서버가 VM으로 먼저 연결하므로 사내 방화벽에 들어오는 포트를 열지 않는다). 직원은 HTTPS(Caddy)로 접속하고, 443 포트는 회사 공인 IP에만 연다.

**Tech Stack:** 기존과 같음 + `compose.oracle.yml`, Caddy 2, `mysql:8.4` 이미지(백업용 `mysqldump`), WireGuard(호스트에 설치)

**Spec:** `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md` (3장, 6장에 2026-12-22 결정 반영)

```
직원 브라우저 ──HTTPS(회사 IP만)──▶ VM: caddy ─▶ webapp ─┐
                                      scheduler ────────┼─TLS, 사설 주소─▶ MySQL HeatWave
사내 GPU 서버(vLLM) ──WireGuard──▶ VM  ◀─ scheduler(요약)  └─ backup(매일 덤프)
```

## 계정 상태 (2026-12-22 사용자 확인)

- 무료 체험(Free Trial) 계정이고 홈 리전은 **싱가포르**다. VM과 DB를 모두 싱가포르에 둔다.
- 체험은 30일 또는 크레딧 $300 소진 중 먼저 오는 때에 끝난다. 끝난 뒤 유료 전환을 하지 않으면 **유료로 만든 자원과 그 데이터는 유예 기간 뒤 삭제**되고, Always Free로 표시된 자원만 남는다. 그래서 처음부터 Always Free 자원만 만든다.
- 직원 개인정보를 해외에 보관하게 되므로 개인정보 보호법 제28조의8(국외 이전) 검토가 필요하다. 승인 전에는 실제 사내 대화를 넣지 않고 시험용 Slack 워크스페이스로만 확인한다.

## 확인한 것과 확인하지 못한 것

| 내용 | 상태 |
|---|---|
| 무료 DB는 계정당 1개, 홈 리전에만, 50GB, 자동 백업 1일, 수동 백업·SLA 없음 | Oracle 문서(검색)로 확인 |
| DB는 사설 주소만 제공 | Oracle 문서(검색)로 확인 |
| 무료 VM(A1, arm64)은 2 OCPU/12GB, 7일간 CPU·네트워크·메모리가 모두 20% 미만이면 회수될 수 있음 | Oracle 문서(검색)로 확인 |
| PyMySQL은 설정이 없으면 서버가 TLS를 지원하지 않을 때 평문으로 접속 | 설치된 1.2.4 코드로 확인 |
| 싱가포르에서 지금 무료 DB와 A1 VM을 만들 수 있는지 | **확인 못 함**: 콘솔의 서비스 한도에서 `MySQL.Free`와 A1을 확인. 자리가 없으면 "out of capacity" 오류가 나고 며칠 걸릴 수 있음 |
| HeatWave에서 ngram 전문 검색이 되는지 | **확인 못 함**: Task 2의 `db-check`로 첫날 확인 |
| 유료(종량제) 계정으로 바꾸면 VM 회수 대상에서 빠지는지 | **확인 못 함**: 안내서에 Oracle에 확인하라고 적음 |

## Global Constraints

- 기존 사내 서버 구성(`compose.prod.yml`)과 개발 구성의 동작은 바꾸지 않는다.
- 요약은 사내 모델만 쓴다. LLM 주소 허용 규칙(`assert_internal_llm_url`)을 느슨하게 하지 않는다. WireGuard 주소는 사설 IP라 지금 규칙을 통과한다.
- DB 포트(3306)와 조회 화면 포트(8501)를 인터넷에 열지 않는다.
- 비밀번호는 명령줄 인자, 로그, 오류 문장에 나오지 않게 한다.
- 이미지는 arm64에서 돌아야 한다. 특정 CPU용 이미지를 지정하지 않는다.
- 새 설정은 `.env.example`과 안내서에 함께 적는다.
- PR 제목: `운영: Oracle Cloud 배포 구성`. 병합은 사용자가 요청할 때만 한다.

## Review Focus

1. **DB가 TLS를 지원하지 않거나 꺼져 있음**: 평문으로 넘어가지 않고 접속이 실패해야 한다. → Task 1
2. **ngram이 없는 MySQL**: 마이그레이션 도중이 아니라 `db-check`에서 알아보기 쉬운 문장으로 실패해야 한다. → Task 2
3. **덤프가 도중에 끊김**: 잘린 파일이 정상 백업으로 남거나, 그 때문에 예전 백업이 지워지면 안 된다. → Task 3
4. **백업이 며칠째 안 됨**: 매일 작업이 "경고"가 되고 운영 채널로 알림이 가야 한다. → Task 3
5. **VPN이 끊긴 금요일**: 수집과 조회는 계속되고 주간 자료만 기존 재시도 규칙대로 미뤄져야 한다. → 기존 `test_digest_job_llm_down_defers_then_fails`가 확인, 안내서에 설명

---

### Task 1: DB 연결 암호화 강제

**Files:**
- Modify: `src/meeting/config.py`, `src/meeting/db/engine.py`, `.env.example`
- Test: `tests/test_config.py`, `tests/test_engine.py`

**Interfaces:**
- Produces:
  - `Settings.db_require_tls: bool = False`, `Settings.db_ssl_ca: str = ""` (CA 인증서 파일 경로)
  - 두 값은 `database_url`의 쿼리 `require_tls=1`, `ssl_ca=<경로>`로 합친다. 그래야 앱, 명령어, Alembic이 모두 같은 규칙을 따른다. `MEETING_DATABASE_URL`을 직접 준 경우에도 합친다
  - `make_engine(url)`: 두 쿼리를 떼어 내고 `connect_args={"ssl": {...}}`로 넘긴다. `require_tls`만 있으면 `{"verify_mode": "none"}`(암호화 강제, 인증서 검증 없음), `ssl_ca`가 있으면 `{"ca": 경로, "check_hostname": False, "verify_mode": "required"}`

- [ ] **Step 1: 실패하는 테스트**
  - `test_require_tls_is_added_to_url`, `test_require_tls_applies_to_explicit_database_url`
  - `test_engine_without_tls_settings_keeps_connect_args_empty`
  - `test_engine_require_tls_passes_ssl_dict` / `test_engine_ssl_ca_verifies_certificate`: SQLAlchemy `do_connect` 이벤트로 받은 인자를 확인
  - `test_require_tls_connects_encrypted`: 로컬 MySQL에 접속해 `Ssl_cipher`가 비어 있지 않음
  - `test_require_tls_refuses_plaintext_server`: `CLIENT.SSL` 기능을 뺀 핸드셰이크를 보내는 소켓 서버 → `OperationalError`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_config.py tests/test_engine.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: 커밋** — `Allow requiring TLS for the database connection`

### Task 2: `db-check` 명령

**Files:**
- Create: `src/meeting/db/check.py`, `tests/test_db_check.py`
- Modify: `src/meeting/__main__.py`

**Interfaces:**
- Consumes: Task 1의 `make_engine`
- Produces:
  - `CheckResult(name: str, ok: bool, detail: str)`
  - `check_database(engine) -> list[CheckResult]`: 접속과 버전(8.0 이상), 암호화(`Ssl_cipher`, 비어 있으면 실패), 테이블 만들기 권한, ngram 검색. 앞 단계가 실패하면 뒤는 하지 않는다
  - ngram 확인: 표 `_meeting_check`(`FULLTEXT ... WITH PARSER ngram`)를 만들고 "내일 배포일정 공유"를 넣어 커밋한 뒤 `MATCH ... AGAINST('"배포"' IN BOOLEAN MODE)`로 1건이 나오는지 본다. 끝나면 실패했더라도 표를 지운다
  - `python -m meeting db-check`: 항목마다 `[확인]`/`[실패]` 한 줄, 하나라도 실패면 종료 코드 1

- [ ] **Step 1: 실패하는 테스트**
  - `test_all_checks_pass_on_local_mysql`
  - `test_check_table_is_removed_even_when_search_fails`
  - `test_missing_ngram_is_a_readable_failure`: 표 만들기가 `Function 'ngram' is not defined`로 실패 → `detail`에 "ngram"과 "이 DB에서는 한국어 검색을 쓸 수 없습니다"
  - `test_connection_failure_stops_and_hides_password`
  - `test_cli_exit_code`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_db_check.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: 커밋** — `Add a db-check command for new database servers`

### Task 3: 매일 백업과 백업 점검

**Files:**
- Create: `deploy/oracle/backup.sh`, `src/meeting/backup_check.py`, `tests/test_backup.py`
- Modify: `src/meeting/config.py`, `src/meeting/jobs.py`, `.env.example`

**Interfaces:**
- Produces:
  - `backup.sh` (환경 변수 `MEETING_DB_HOST/PORT/USER/PASSWORD/NAME`, `BACKUP_DIR=/backups`, `BACKUP_KEEP_DAYS=14`)
    - 비밀번호는 권한 600인 임시 옵션 파일로 넘기고, 끝나면 지운다
    - `mysqldump --ssl-mode=REQUIRED --single-transaction --no-tablespaces --set-gtid-purged=OFF`를 `.partial` 파일에 쓴다
    - 덤프 종료 코드가 0이고 마지막 줄이 `-- Dump completed`일 때만 압축해 `meeting-YYYYmmdd-HHMMSS.sql.gz`로 이름을 바꾼다. 파일 권한은 600
    - 성공한 뒤에만 보관 일수가 지난 백업을 지운다. 실패하면 `.partial`을 지우고 종료 코드 1
  - `Settings.backup_dir: str = ""` (비어 있으면 점검하지 않음)
  - `backup_problem(directory: str, now: datetime, max_age_hours: int = 26) -> str | None`
  - `daily_job`: 문제가 있으면 `problems`에 넣는다. 다른 문제가 없어도 상태는 `warning`

- [ ] **Step 1: 실패하는 테스트**
  - `test_backup_restores_into_empty_database`: 한글·이모지 메시지가 든 DB를 덤프해 새 DB에 넣으면 같은 내용
  - `test_failed_dump_leaves_no_file_and_keeps_old_backups`: 틀린 비밀번호 → 종료 코드 1, 오래된 백업이 그대로 있음
  - `test_truncated_dump_is_rejected`: 도중에 끊기는 가짜 `mysqldump`를 `PATH` 앞에 둠
  - `test_old_backups_removed_only_after_success`
  - `test_password_not_in_process_arguments`: 가짜 `mysqldump`가 기록한 인자에 비밀번호가 없음
  - `test_backup_problem_missing_stale_fresh`
  - `test_daily_job_warns_when_backup_is_stale`, `test_daily_job_ignores_backup_when_not_configured`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_backup.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS
- [ ] **Step 5: 커밋** — `Back up the external database daily and warn when backups go stale`

### Task 4: Oracle용 Compose와 HTTPS

**Files:**
- Create: `compose.oracle.yml`, `deploy/oracle/Caddyfile`, `deploy/oracle/meeting-backup.service`, `deploy/oracle/meeting-backup.timer`, `tests/test_compose_oracle.py`
- Modify: `.gitignore`(`/backups/`), `.dockerignore`(`backups`)

**Interfaces:**
- Consumes: Task 1 설정, Task 3 `backup.sh`와 `MEETING_BACKUP_DIR`
- Produces:
  - 서비스: `caddy`, `webapp`, `scheduler`, `migrate`(profile `tools`), `backup`(profile `tools`). `mysql` 서비스는 없다
  - 앱 공통: `MEETING_DATABASE_URL: ""`, `MEETING_DB_REQUIRE_TLS: "true"`, `MEETING_DB_HOST/USER/PASSWORD`는 `.env`에서 읽고 없으면 `:?`로 멈춘다
  - `webapp`은 포트를 열지 않는다. `caddy`만 80(인증서 발급과 HTTPS 이동)과 443을 연다
  - `scheduler`는 `./backups`를 읽기 전용으로, `backup`은 쓰기로 연결한다
  - Caddyfile: `{$MEETING_PUBLIC_HOST}`를 `webapp:8501`로 넘긴다
  - 타이머: 매일 02:30 한국 시간(`OnCalendar=*-*-* 02:30:00 Asia/Seoul`, `Persistent=true`), 작업은 `docker compose -f compose.oracle.yml --profile tools run --rm backup`

- [ ] **Step 1: 실패하는 테스트** — `docker compose config --format json` 결과로 확인하고, Docker CLI가 없으면 건너뛴다
  - `test_no_mysql_service_and_tls_required`
  - `test_only_caddy_publishes_ports`
  - `test_missing_db_host_stops_with_message`
  - `test_no_platform_pinned`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_compose_oracle.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS, 임시 `.env`는 지운다
- [ ] **Step 5: 커밋** — `Add Compose setup for Oracle Cloud with an external database`

### Task 5: 안내서

**Files:**
- Create: `docs/oracle-cloud.md`
- Modify: `docs/setup.md` 14절(두 배포 방식 안내), `README.md`

**내용 (이 순서로):**
1. 시작 전 확인: 보안·개인정보 담당자 승인(해외 보관 포함), 싱가포르 리전의 `MySQL.Free`·A1 서비스 한도, 체험이 끝나기 전 확인표(모든 자원에 Always Free 표시가 있는지, A1 합계가 2 OCPU/12GB 이하인지)
2. VCN, 공용 서브넷(VM)과 사설 서브넷(DB), 보안 규칙 표: 443은 회사 공인 IP만, 80은 전체(인증서 발급용), 22는 관리자 IP만, UDP 51820은 회사 공인 IP만, 3306은 VM 서브넷에서만
3. MySQL 만들기(Always Free 선택, 8.4)와 앱 계정: `CREATE USER ... REQUIRE SSL`, `GRANT ... ON meeting.*`
4. VM 만들기(A1, 2 OCPU/12GB), Docker 설치, VM 이미지의 기본 방화벽에서 포트 열기
5. **`db-check`를 먼저 실행한다. ngram이 실패하면 여기서 멈추고 다른 DB를 고른다**
6. `.env`, `secrets.toml`, 도메인(DNS A 레코드), 마이그레이션, 실행, Slack Redirect URL
7. WireGuard: 키 만들기, VM과 GPU 서버 설정 예시, `PersistentKeepalive = 25`, vLLM은 WireGuard 주소에서만 받기, 끊겼을 때 생기는 일
8. 백업 타이머 설치, 백업을 사내로 한 벌 더 복사하기, **복구 연습 절차**
9. VM 회수와 정지: 회수 조건, 조회 화면이 안 열릴 때 확인할 것, 종량제 전환은 Oracle에 확인
10. 비용이 생기는 경우와 예산 알림 설정

- [ ] **Step 1: 작성** — 콘솔 메뉴 이름은 바뀔 수 있다고 적고, 확인하지 못한 내용은 "확인 필요"로 표시한다
- [ ] **Step 2: 명령 확인** — 이 환경에서 돌릴 수 있는 명령(`db-check`, `migrate`, 복구 절차, `docker compose config`)을 그대로 실행한다
- [ ] **Step 3: 커밋** — `Document deploying on Oracle Cloud`

## 하지 않기로 한 것

- **DB를 인터넷에 여는 구성(Network Load Balancer)**: 직원 대화가 들어 있어 쓰지 않는다.
- **VM 회수를 피하려고 가짜 부하 만들기**: 서비스 약관에 어긋날 수 있어 하지 않는다.
- **Terraform 자동 구성**: DB 1개와 VM 1대라 콘솔로 충분하다. 필요해지면 따로 계획한다.

## 이 환경에서 확인할 수 없는 것

실제 Oracle DB·VM, arm64 이미지 빌드, WireGuard 연결, Let's Encrypt 인증서 발급. 안내서의 확인 절차로 사용자가 확인한다.
