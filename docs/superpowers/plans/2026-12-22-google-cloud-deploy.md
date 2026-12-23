# Google Cloud 배포 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 서울 리전의 Google Cloud VM 한 대에서 조회 화면, 스케줄러, MySQL을 함께 돌리고, HTTPS와 매일 백업까지 갖춘다.

**Architecture:** 이미 있는 `compose.prod.yml`(mysql, webapp, scheduler, migrate)은 그대로 두고, HTTPS와 백업만 더하는 `compose.cloud.yml`을 겹쳐 쓴다. 사내 LLM은 GPU 서버에 두고 WireGuard로 잇는다. VM이 통째로 사라지는 경우는 Google의 예약 디스크 스냅샷으로 대비한다.

**Tech Stack:** Docker Compose, Caddy 2, `mysql:8.4`, systemd 타이머, WireGuard, Compute Engine

**Spec:** `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md` (3장, 6장에 2026-12-22 결정 반영)

**이전 계획:** Oracle Cloud 계획(지금은 지웠고 git 기록에 있음)을 대신한다. Oracle은 무료 VM 자리가 없어 그만뒀다. 그 계획으로 만든 [PR #7](https://github.com/leesansa/The_meeting/pull/7)은 아직 병합하지 않았으므로, 같은 PR을 이 계획의 내용으로 바꾼다.

```
직원 브라우저 ──HTTPS(회사 IP만)──▶ caddy ─▶ webapp ─┐
                                    scheduler ────────┼─▶ mysql (밖으로 열지 않음)
사내 GPU 서버(vLLM) ──WireGuard──▶  scheduler(요약)   └─◀ backup(매일 02:30)
                    [ 서울 VM 한 대, 디스크 전체를 매일 스냅샷 ]
```

## 확인한 것과 확인하지 못한 것

| 내용 | 상태 |
|---|---|
| 체험은 $300 또는 90일 중 먼저 오는 때 끝난다. 유료로 전환하지 않으면 VM이 멈추고 30일 유예 뒤 데이터가 삭제된다 | Google 문서(검색)로 확인 |
| e2-medium(메모리 4GB) 서울 요금은 월 약 $31, 디스크와 스냅샷은 별도 | 외부 사이트의 예전 값. **요금 계산기로 확인 필요** |
| MySQL 8.4 컨테이너에서 ngram 검색 | **확인 못 함**: `db-check`로 첫날 확인 (8.0에서는 확인) |
| 메모리 4GB로 충분한지 | **확인 못 함**: 안내서에 확인 방법과 크기를 올리는 방법을 적음 |

## Global Constraints

- `compose.prod.yml`만 쓰는 사내 서버 구성의 동작은 바꾸지 않는다.
- 요약은 사내 모델만 쓴다. LLM 주소 허용 규칙을 느슨하게 하지 않는다.
- 3306과 8501을 인터넷에 열지 않는다. SSH는 Google의 IAP(IP 범위 `35.235.240.0/20`)로만 받는다.
- VM, 디스크, 스냅샷은 모두 서울(`asia-northeast3`)에 둔다.
- 서울에 저장해도 회사 밖이므로 보안·개인정보 담당자의 승인 전에는 실제 대화를 넣지 않는다.
- 비밀번호는 명령줄 인자, 로그, 오류 문장에 나오지 않게 한다.
- PR 제목: `운영: Google Cloud 배포 구성`. 병합은 사용자가 요청할 때만 한다.

## PR #7에서 남기는 것과 빼는 것

- **그대로 남김:** `db-check`, 백업 점검(`MEETING_BACKUP_DIR`), DB 암호화 강제 설정(나중에 DB를 따로 뗄 때 쓴다. 기본값은 꺼짐)
- **옮김:** `deploy/oracle/`의 `backup.sh`, `Caddyfile`, 타이머 → `deploy/`
- **지움:** `compose.oracle.yml`, `docs/oracle-cloud.md`, `tests/test_compose_oracle.py`

## Review Focus

1. **`compose.cloud.yml` 없이 기존 구성을 띄움**: 결과가 지금과 완전히 같아야 한다. → Task 1
2. **비밀번호에 `$`, `"`, `#`가 있음**: 앱과 백업이 같은 값을 받아야 한다. → Task 1
3. **DB가 뜨기 전에 백업이 시작됨**(VM 재부팅 직후 밀린 타이머): 실패로 끝나고 알려야 하며, 예전 백업이 지워지면 안 된다. → Task 1은 `depends_on`의 `service_healthy`, 백업 보존은 기존 `test_failed_dump_leaves_no_file_and_keeps_old_backups`
4. **VM이 통째로 사라짐**: 스냅샷에서 새 VM을 만들어 되돌릴 수 있어야 한다. → Task 2 안내서
5. **체험 종료**: 데이터가 삭제되기 전에 할 일이 안내서 첫머리에 있어야 한다. → Task 2

---

### Task 1: HTTPS와 백업을 더하는 `compose.cloud.yml`

**Files:**
- Create: `compose.cloud.yml`, `tests/test_compose_cloud.py`
- Move: `deploy/oracle/{backup.sh,Caddyfile,meeting-backup.service,meeting-backup.timer}` → `deploy/`
- Modify: `tests/test_backup.py`(경로), `.env.example`
- Delete: `compose.oracle.yml`, `tests/test_compose_oracle.py`

**Interfaces:**
- Consumes: `compose.prod.yml`의 `mysql`(DB `meeting`, 앱 계정, `MYSQL_APP_PASSWORD`), `webapp`(8501), `scheduler`
- Produces:
  - `.env`의 `COMPOSE_FILE=compose.prod.yml:compose.cloud.yml`. 그래서 명령에 `-f`를 쓰지 않는다
  - `caddy`: 80과 443만 연다. `MEETING_PUBLIC_HOST`가 없으면 `:?`로 멈춘다
  - `backup`(profile `tools`): `mysql:8.4`, `depends_on: mysql: service_healthy`, DB 접속 정보만 받고 토큰은 받지 않는다
  - `scheduler`에 `MEETING_BACKUP_DIR=/backups`와 읽기 전용 `./backups`를 더한다
  - 타이머가 실행하는 명령: `docker compose --profile tools run --rm -T backup` (`WorkingDirectory=/opt/the-meeting`)

- [ ] **Step 1: 실패하는 테스트** — `docker compose config --format json`으로 확인
  - `test_base_config_is_unchanged_without_cloud_file`: 서비스가 `mysql, webapp, scheduler, migrate`뿐이고 백업 설정이 없음
  - `test_only_caddy_is_reachable_from_outside`: `caddy`의 80·443 말고는 `127.0.0.1`에만 열림
  - `test_backup_uses_same_account_as_app`: 비밀번호 `p@ss$x#1"q`가 앱과 백업에서 같음
  - `test_backup_gets_only_database_settings`, `test_backup_waits_for_healthy_mysql`
  - `test_backup_folder_is_read_only_for_scheduler`
  - `test_missing_public_host_stops_with_message`
- [ ] **Step 2: 실패 확인** — `.venv/bin/pytest tests/test_compose_cloud.py -q` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 전체 테스트** — `.venv/bin/pytest -q` → PASS, `caddy validate`와 `systemd-analyze verify` 통과
- [ ] **Step 5: 커밋** — `Replace the Oracle setup with a cloud overlay for a single VM`

### Task 2: 안내서

**Files:**
- Create: `docs/google-cloud.md`
- Modify: `docs/setup.md` 14절, `README.md`
- Delete: `docs/oracle-cloud.md`

**내용 (이 순서로, 콘솔에서 누를 항목은 한국어 메뉴 이름으로):**
1. 시작 전 확인: 담당자 승인, 회사 고정 공인 IP, 도메인, 요금 계산기, **체험 종료 전에 할 일**, 예산 알림
2. VM 만들기 표: 서울, e2-medium, Ubuntu 24.04 LTS(x86/64), 균형 있는 영구 디스크 30GB, 고정 외부 IP, 서비스 계정 없음, 삭제 방지
3. 방화벽 표: 443은 회사 IP, 80은 전체, 22는 IAP만, UDP 51820은 회사 IP. 기본으로 있는 `default-allow-ssh`와 `default-allow-rdp`는 지움
4. 접속: 콘솔의 **SSH** 버튼. 키 파일이 필요 없음
5. Docker 설치, 저장소를 `/opt/the-meeting`에 받기, `.env`와 `secrets.toml`
6. MySQL 실행 → `db-check` → `migrate` → 전체 실행, 회사 밖에서 열리지 않는지 확인
7. WireGuard (Oracle 안내서 7절에서 가져옴)
8. 백업: 타이머 설치, 복구 연습, 실제 복구, **예약 스냅샷**(매일, 14일 보관, 서울)과 스냅샷에서 VM 되살리기
9. 메모리가 부족할 때 확인하고 크기를 올리는 방법, VM이 멈췄을 때 알림(업타임 체크, TCP 80)

- [ ] **Step 1: 작성** — 확인하지 못한 내용은 "확인 필요"로 표시한다
- [ ] **Step 2: 명령 확인** — 이 환경에서 돌릴 수 있는 명령을 그대로 실행한다
- [ ] **Step 3: 커밋** — `Document deploying on a single Google Cloud VM`

마지막에 독립 검토를 받고 PR #7의 제목과 본문을 새 내용으로 바꾼다.

## 하지 않기로 한 것

- **Cloud SQL**: 이 규모에는 필요 없고 요금이 더 나온다. DB를 따로 떼야 할 때 `MEETING_DB_*` 설정으로 옮길 수 있다.
- **Cloud Run, GKE**: 스케줄러가 항상 켜져 있어야 하고 MySQL도 함께 두므로 맞지 않는다.
- **Terraform**: VM 한 대라 콘솔로 충분하다.
