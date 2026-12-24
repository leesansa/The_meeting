# React 조회 화면 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Streamlit 화면의 모든 기능을 React + TypeScript 화면과 FastAPI로 옮기고 Streamlit을 제거한다.

**Architecture:** FastAPI 서버 하나가 Slack 로그인, `/api`, 빌드된 React 파일을 함께 제공한다. API는 기존 `meeting` 함수를 얇게 감싸고, 권한은 요청마다 DB에서 다시 읽는다. 새 서버는 `server.py`로 만들어 마지막 작업까지 Streamlit의 `app.py`와 함께 둔다.

**Tech Stack:** Python 3.11+, FastAPI, Uvicorn, Authlib, Starlette SessionMiddleware, React, TypeScript, Vite, React Router, react-markdown + remark-gfm, Pretendard, Vitest + Testing Library

**Spec:** `docs/superpowers/specs/2026-12-24-react-frontend-design.md`

## Global Constraints

- 브랜치는 `feature/react-frontend`. 커밋 작성자는 저장소 주인으로 하고, Claude 표시를 넣지 않는다.
- 색은 스펙 6절의 변수만 쓴다. 파란색과 초록색 계열은 쓰지 않는다.
- 화면은 외부 서버에 요청하지 않는다. 글꼴도 앱에 포함한다.
- GET이 아닌 모든 `/api` 요청에는 `X-Meeting-Request: 1` 헤더가 필요하다.
- 검색어, 이름, 이메일을 URL에 넣지 않는다.
- 모든 시각은 한국 시간이고, API에서는 `+09:00`이 붙은 ISO 8601 문자열로 보낸다.
- DB 구조와 수집, 요약 코드는 바꾸지 않는다.
- pytest에는 MySQL이 필요하다: `MEETING_TEST_DATABASE_URL` (이름은 `_test` 또는 `_ci`로 끝남).

## Review Focus

1. 검색 도중 조건을 바꿔 다시 검색함 → 늦게 온 이전 결과가 새 결과를 덮지 않는다. (Task 5)
2. 화면을 열어 둔 채 로그인이 만료되거나 권한이 회수됨 → 다음 요청에서 로그인 또는 권한 없음 화면으로 바뀐다. (Task 4)
3. 검색 뒤 조건만 바꾸고 CSV를 받음 → 화면에 보이는 결과의 조건으로 받는다. (Task 5)
4. 키워드에 `(`, `*`, `+` 같은 정규식 문자가 있음 → 화면이 깨지지 않고 글자 그대로 강조한다. (Task 5)
5. 없는 `/api` 주소를 부름 → React HTML이 아니라 JSON 404가 온다. (Task 8)

## 파일 구조

| 파일 | 역할 |
|---|---|
| `src/meeting/webapp/server.py` | `create_app`, 미들웨어, 라우터 연결, 정적 파일 |
| `src/meeting/webapp/login.py` | `/login`, `/oauth2callback`, `/api/me`, `/api/logout` |
| `src/meeting/webapp/deps.py` | DB 세션, 현재 사용자, 권한, CSRF 헤더 확인 |
| `src/meeting/webapp/viewer_api.py` | 검색, CSV, 주간 자료 API |
| `src/meeting/webapp/admin_api.py` | 관리 API |
| `src/meeting/webapp/csv_export.py` | `views.py`에서 옮긴 `rows_to_csv` |
| `src/meeting/webapp/digest_list.py` | `views.py`에서 옮긴 `DigestRow`, `list_digests` |
| `frontend/src/api.ts` | 요청 함수와 API 타입 |
| `frontend/src/{App,Shell}.tsx`, `styles.css` | 인증 상태, 메뉴, 색과 공통 스타일 |
| `frontend/src/{search,digests,admin}/` | 화면별 컴포넌트와 테스트 |
| `tests/webapp_client.py` | API 테스트용 앱과 로그인 도우미 |

---

### Task 1: 서버 뼈대와 Slack 로그인

**Files:**
- Create: `src/meeting/webapp/server.py`, `src/meeting/webapp/login.py`, `src/meeting/webapp/deps.py`, `tests/webapp_client.py`, `tests/test_webapp_login.py`
- Modify: `pyproject.toml`, `src/meeting/config.py`, `.env.example`, `tests/test_config.py`

**Interfaces:**
- Consumes: `login_email`, `resolve_role`, `can_view`, `oidc_identity_ok`, `Role` (`meeting.auth`)
- Produces:
  - `create_app(settings: Settings | None = None, sessions: sessionmaker | None = None) -> FastAPI`
  - `deps.User(person_id: int | None, email: str, role: Role)` (frozen dataclass)
  - `deps.db_session(request) -> Iterator[Session]`, `deps.current_user(...) -> User` (없으면 401)
  - `deps.require_viewer(...) -> User`, `deps.require_admin_user(...) -> User` (아니면 403)
  - `deps.require_request_header(request) -> None`: GET, HEAD가 아니고 헤더가 없으면 403. `/api` 라우터 전체에 건다.
  - `tests.webapp_client.make_client(sessions, email: str | None, **settings) -> TestClient`: dev 로그인으로 앱을 띄우고 `X-Meeting-Request: 1`을 기본 헤더로 넣는다.
  - `GET /api/me` → `{"email": str, "role": "none"|"viewer"|"admin", "can_logout": bool}`

- [ ] **Step 1: 의존성과 설정 추가**

`pyproject.toml`에 `fastapi`, `uvicorn`, `itsdangerous`를 추가하고 `pip install -e '.[dev]'`로 설치한다. 하한은 설치된 버전의 `major.minor`로 적는다. `streamlit`은 Task 8까지 둔다. `Settings`에 `slack_client_id`, `slack_client_secret`, `session_secret`, `public_url`을 빈 문자열 기본값으로 추가한다. `public_url`은 끝의 `/`를 뗀다. `.env.example`에도 네 항목을 넣는다.

- [ ] **Step 2: 실패하는 테스트 작성** (`tests/test_webapp_login.py`)

```python
def test_me_requires_login(sessions):
    assert make_client(sessions, None).get("/api/me").status_code == 401

def test_dev_login_reports_role(sessions):
    r = make_client(sessions, "boss@x.com", admin_emails=frozenset({"boss@x.com"})).get("/api/me")
    assert r.json() == {"email": "boss@x.com", "role": "admin", "can_logout": False}
    assert r.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in r.headers["content-security-policy"]

def test_unknown_person_has_no_role(sessions):
    assert make_client(sessions, "new@x.com").get("/api/me").json()["role"] == "none"

def test_write_without_header_is_rejected(sessions):
    c = make_client(sessions, "boss@x.com")
    del c.headers["X-Meeting-Request"]
    assert c.post("/api/logout").status_code == 403

@pytest.mark.parametrize("missing", ["slack_client_id", "slack_client_secret", "session_secret", "public_url", "slack_team_id"])
def test_prod_refuses_to_start_without_login_settings(sessions, missing):
    with pytest.raises(ValueError, match=f"MEETING_{missing.upper()}"):
        create_app(prod_settings(**{missing: ""}), sessions)
```

운영 로그인 흐름은 `login.py`의 OAuth 클라이언트에서 `authorize_access_token`만 가짜로 바꿔 시험한다.

| 테스트 | 확인 |
|---|---|
| `test_callback_logs_in_company_user` | `/`로 이동하고 `/api/me`가 200. 쿠키에 `httponly`, `secure`, `samesite=lax` |
| `test_callback_rejects_other_workspace` | `/?login_error=workspace`로 이동하고 `/api/me`가 401 |
| `test_callback_failure_returns_to_login` | `OAuthError`이면 `/?login_error=failed`로 이동 |
| `test_session_expires_after_12_hours` | 로그인 시각이 12시간을 넘으면 401 |
| `test_logout_clears_session` | 로그아웃 뒤 `/api/me`가 401 |
| `test_redirect_uri_uses_public_url` | `/login`의 `redirect_uri`가 `<public_url>/oauth2callback` |
| `test_short_session_secret_is_rejected` | 운영에서 32자 미만이면 `ValueError` |

- [ ] **Step 3: 실패 확인** — `pytest tests/test_webapp_login.py -v` → import 오류로 FAIL

- [ ] **Step 4: 구현**

- 세션에는 `{"email": str, "at": int}`만 넣고, 로그인할 때 기존 세션을 먼저 비운다. 만료는 `at` 기준으로 서버가 판단한다.
- Authlib 등록: `server_metadata_url="https://slack.com/.well-known/openid-configuration"`, `scope="openid profile email"`.
- dev에서 `session_secret`이 비어 있으면 실행할 때마다 임의 값을 만든다.
- CSP: `default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'`. `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`도 붙인다.
- FastAPI의 `/docs`, `/redoc`, `/openapi.json`은 끈다. `GET /api/health`는 로그인 없이 `{"ok": true}`를 준다.

- [ ] **Step 5: 통과 확인** — `pytest tests/test_webapp_login.py tests/test_config.py tests/test_auth.py -v` → PASS

- [ ] **Step 6: 커밋** — `조회 화면용 FastAPI 서버와 Slack 로그인 추가`

---

### Task 2: 조회와 주간 자료 API

**Files:**
- Create: `src/meeting/webapp/viewer_api.py`, `src/meeting/webapp/csv_export.py`, `src/meeting/webapp/digest_list.py`, `tests/test_webapp_viewer_api.py`
- Modify: `src/meeting/webapp/server.py`, `src/meeting/webapp/views.py`(옮긴 함수를 import), `tests/test_webapp.py`(import 경로)

**Interfaces:**
- Consumes: Task 1의 `require_viewer`, `db_session`, `make_client`. `search_messages`, `log_access`
- Produces:
  - `GET /api/search-options` → `{"people": [{"id","name","email"}], "channels": [{"id","platform","name"}]}`
  - `POST /api/messages/search`, 본문 `SearchRequest` → `{"rows": [{"id","created_at","platform","channel_name","author_name","body","permalink"}], "limit": 500}`
  - `POST /api/messages/export`, 본문 `SearchRequest` → `text/csv`, 파일 이름 `messages.csv`
  - `GET /api/digests` → `[{"id","week_start","period_end","model","notion_url","content_md"}]`
  - `SearchRequest`: `person_id: int | None`, `start: date`, `end: date`, `platforms: list["slack"|"discord"|"notion"]`, `channel_ids: list[int]`, `keyword: str` (최대 200자)

- [ ] **Step 1: 실패하는 테스트 작성**

```python
BODY = {"person_id": None, "start": "2026-12-14", "end": "2026-12-20",
        "platforms": [], "channel_ids": [], "keyword": "배포"}

def test_search_returns_kst_and_is_logged(viewer_client, session, seeded_message):
    r = viewer_client.post("/api/messages/search", json=BODY).json()
    assert r["limit"] == 500
    assert r["rows"][0]["created_at"].endswith("+09:00")
    assert last_log(session) == ("search", BODY)

def test_export_is_csv_and_logged(viewer_client, session, seeded_message):
    r = viewer_client.post("/api/messages/export", json=BODY)
    assert r.content.startswith("\ufeff".encode())
    assert "attachment" in r.headers["content-disposition"]
    assert last_log(session) == ("export_csv", BODY)

def test_reversed_period_is_rejected(viewer_client):
    assert viewer_client.post("/api/messages/search", json=BODY | {"start": "2026-12-21"}).status_code == 422

@pytest.mark.parametrize("method,path", [("GET", "/api/search-options"), ("POST", "/api/messages/search"),
                                         ("POST", "/api/messages/export"), ("GET", "/api/digests")])
def test_no_role_is_forbidden(none_client, method, path):
    assert none_client.request(method, path, json=BODY if method == "POST" else None).status_code == 403
```

추가로 `test_revoked_viewer_is_blocked_on_next_request`(같은 클라이언트에서 `people.role`을 `none`으로 바꾼 뒤 403)와 `test_digests_are_logged`(`view_digests` 기록)를 작성한다. 위에서 쓴 픽스처와 `last_log(session) -> tuple[str, dict]`는 이 테스트 파일에 만든다.

- [ ] **Step 2: 실패 확인** — `pytest tests/test_webapp_viewer_api.py -v` → 404로 FAIL
- [ ] **Step 3: 구현** — `views.py`의 세 정의와 CSV 보조 함수를 새 파일로 그대로 옮긴다. 조회와 기록은 한 트랜잭션에서 커밋하고, 기록에 실패하면 결과도 주지 않는다.
- [ ] **Step 4: 통과 확인** — `pytest tests/test_webapp_viewer_api.py tests/test_webapp.py -v` → PASS
- [ ] **Step 5: 커밋** — `발언 조회, CSV, 주간 자료 API 추가`

---

### Task 3: 관리 API

**Files:**
- Create: `src/meeting/webapp/admin_api.py`, `tests/test_webapp_admin_api.py`
- Modify: `src/meeting/webapp/server.py`

**Interfaces:**
- Consumes: `require_admin_user`, `apply_channel_toggle`, `apply_role_change`, `apply_identity_link`, `role_list`, `link_candidates`, `sync_channels`, `recent_runs`, `job_health_warnings`, `configured_platforms`, `make_collector`
- Produces (모두 `/api/admin` 아래, 관리자만):

| 요청 | 본문 | 응답 |
|---|---|---|
| `GET /channels` | | `{"platforms": [str], "channels": [{"id","platform","name","enabled","last_run_at","last_error"}]}` |
| `POST /channels/sync/{platform}` | | 204, 토큰이 없는 플랫폼은 404, 수집기 오류는 502 |
| `PATCH /channels/{id}` | `{"expected": bool, "enabled": bool}` | 204 |
| `POST /roles/search` | `{"query": str}` | `[{"id","name","email","role"}]` |
| `PATCH /people/{id}/role` | `{"expected": Role, "role": Role}` | 204 |
| `GET /identities` | | `{"people": [{"id","name","email"}], "candidates": [{"identity_id","platform","external_id","display_name","person_id","message_count"}]}` |
| `PATCH /identities/{id}` | `{"expected_person_id": int\|null, "person_id": int\|null}` | 204, 없는 사람은 404 |
| `GET /logs` | | 최근 100건 `[{"id","created_at","name","action","params"}]` |
| `GET /runs` | | `{"warnings": [str], "runs": [{"id","job","started_at","finished_at","status","summary"}]}` (20건) |

변경 함수가 `False`를 돌려주면 409, `PermissionError`는 403이다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_toggle_channel_then_conflict(admin_client, channel_id):
    url, body = f"/api/admin/channels/{channel_id}", {"expected": False, "enabled": True}
    assert admin_client.patch(url, json=body).status_code == 204
    assert admin_client.patch(url, json=body).status_code == 409

def test_role_change_is_logged(admin_client, session, viewer_id):
    r = admin_client.patch(f"/api/admin/people/{viewer_id}/role", json={"expected": "viewer", "role": "none"})
    assert r.status_code == 204
    assert last_log(session) == ("set_role", {"target_person_id": viewer_id, "role": "none"})

@pytest.mark.parametrize("path", ["channels", "identities", "logs", "runs"])
def test_viewer_cannot_read_admin(viewer_client, path):
    assert viewer_client.get(f"/api/admin/{path}").status_code == 403
```

추가 테스트: 계정 연결 성공과 409, 없는 사람 404, 새 채널이 꺼진 상태로 들어옴, 수집기 오류 502, 토큰 없는 플랫폼 404, 시각의 `+09:00`, `schedule_digest_cron=""`이면 주간 자료 경고 없음, 조회자의 모든 변경 요청 403. 겹치는 픽스처와 `last_log`는 `tests/webapp_client.py`로 옮긴다.

- [ ] **Step 2: 실패 확인** — `pytest tests/test_webapp_admin_api.py -v` → 404로 FAIL
- [ ] **Step 3: 구현** — 채널 목록은 DB를 잠그기 전에 가져오고, 저장 직전에 `require_admin`을 다시 부른다.
- [ ] **Step 4: 통과 확인** — `pytest tests/test_webapp_admin_api.py -v` → PASS
- [ ] **Step 5: 커밋** — `관리 화면 API 추가`

---

### Task 4: React 뼈대, 디자인, 로그인 화면

**Files:**
- Create: `frontend/`(Vite `react-ts` 템플릿), `frontend/src/{api.ts,App.tsx,Shell.tsx,LoginPage.tsx,DeniedPage.tsx,styles.css,App.test.tsx,palette.test.ts}`
- Modify: `.gitignore`, `.dockerignore` (`frontend/node_modules`, `frontend/dist`)

**Interfaces:**
- Consumes: `/api/me`, `/api/logout`
- Produces:
  - `api.get<T>(path): Promise<T>`, `api.send<T>(method: "POST" | "PATCH", path, body?): Promise<T>`, `api.download(path, body, filename): Promise<void>`
  - `class ApiError extends Error { status: number }`: `message`는 서버의 `detail`, 연결 실패는 `status = 0`
  - `useLoad<T>(load: () => Promise<T>, deps): { data?: T; error?: ApiError; loading: boolean; reload(): void }`
  - `SearchRequest`, `MessageRow`, `Digest`, `Channel`, `Person`, `Candidate`, `AccessLog`, `JobRun`, `Me`: Task 1~3의 JSON과 같은 필드 이름
  - 라우트 `/`, `/digests`, `/admin/:tab`. `/admin`은 `/admin/channels`로 이동

- [ ] **Step 1: 프로젝트 생성** — `npm create vite@latest frontend -- --template react-ts`. `react-router-dom`, `react-markdown`, `remark-gfm`, `pretendard`, 개발용 `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom`을 설치하고 `package-lock.json`을 커밋한다. 템플릿 예시와 로고는 지운다. `index.html`은 `lang="ko"`, 제목 `회의 자료 · 발언 조회`. 개발 서버는 `/api`, `/login`, `/oauth2callback`을 `http://127.0.0.1:8501`로 넘긴다. CSP에 맞게 `build.assetsInlineLimit: 0`을 둔다.

- [ ] **Step 2: 실패하는 테스트 작성**

| 테스트 | 확인 |
|---|---|
| `로그인 전에는 로그인 화면` | `/api/me` 401 → `Slack으로 로그인` 링크의 `href`가 `/login` |
| `다른 워크스페이스 오류 안내` | `?login_error=workspace` → 스펙 5.4의 문구 |
| `권한 없는 사람` | `role: "none"` → `권한이 없습니다. 관리자에게 문의하세요.`와 이메일 |
| `조회자에게 관리 메뉴가 없음` | `관리` 링크가 없고, `/admin/channels`로 들어오면 `/`로 이동 |
| `사용 중 만료` | 화면이 열린 뒤 API가 401 → 로그인 화면 |
| `사용 중 권한 회수` | API가 403 → `/api/me`를 다시 읽어 권한 없음 화면 |
| `서버 연결 실패` | `/api/me` 실패 → `다시 시도` 버튼, 로그인 화면으로 바꾸지 않음 |
| `허용한 색만 사용` | `src/**/*.css`의 16진수 색이 모두 스펙 6절에 있고, `rgb(`, `hsl(`, `blue`, `green`이 없음 |

- [ ] **Step 3: 실패 확인** — `cd frontend && npx vitest run` → FAIL
- [ ] **Step 4: 구현** — 스펙 6절의 변수를 `:root`에 그대로 넣는다. 흰 글자는 `#FFFDF9`를 쓴다. `accent-color`, `a`, `:focus-visible`, `::selection`을 전역에서 지정한다. 날짜 선택은 `<input type="date">`, 메뉴의 현재 위치는 `NavLink`의 `aria-current`로 표시한다.
- [ ] **Step 5: 통과 확인** — `npx vitest run && npm run build` → PASS, `dist/index.html` 생성
- [ ] **Step 6: 커밋** — `React 화면 뼈대와 로그인 화면 추가`

---

### Task 5: 발언 조회 화면

**Files:**
- Create: `frontend/src/search/{SearchPage.tsx,Filters.tsx,MultiSelect.tsx,MessageList.tsx,text.ts,text.test.ts,SearchPage.test.tsx}`

**Interfaces:**
- Consumes: Task 4의 `api`, `useLoad`, 타입
- Produces:
  - `defaultPeriod(now: Date): { start: string; end: string }`
  - `splitByKeyword(body: string, keyword: string): { text: string; hit: boolean }[]`
  - `groupByDay(rows: MessageRow[]): { day: string; rows: MessageRow[] }[]`, `day`는 `12월 18일 금`

- [ ] **Step 1: 실패하는 테스트 작성**

```ts
test("한국 날짜로 오늘 포함 7일", () => {
  expect(defaultPeriod(new Date("2026-12-20T16:00:00Z"))).toEqual({ start: "2026-12-15", end: "2026-12-21" });
});
test("정규식 문자를 글자 그대로 강조", () => {
  expect(splitByKeyword("배포(1차) 완료", "(1차)")).toEqual([
    { text: "배포(", hit: false }, { text: "1차", hit: true }, { text: ") 완료", hit: false }]);
});
test("대소문자를 가리지 않고 여러 단어 강조", () => {
  expect(splitByKeyword("API 배포", "api 배포").filter((p) => p.hit).map((p) => p.text)).toEqual(["API", "배포"]);
});
test("빈 키워드는 나누지 않음", () => {
  expect(splitByKeyword("본문", " ")).toEqual([{ text: "본문", hit: false }]);
});
```

키워드는 서버의 `_BOOLEAN_OPERATORS`(`+-<>()~*"@`)와 공백에서 나눠, 실제로 검색한 단어만 강조한다.

| 화면 테스트 | 확인 |
|---|---|
| `검색 전에는 요청하지 않음` | 처음에는 `/api/search-options`만 부름 |
| `늦게 온 이전 결과 무시` | 두 번 검색하고 첫 응답이 나중에 와도 두 번째 결과가 남음 |
| `CSV는 검색한 조건으로` | 검색 뒤 키워드만 바꾸고 CSV를 받으면 본문이 검색 당시와 같음 |
| `500건 안내` | 결과가 `limit`와 같으면 스펙 5.1의 문구 |
| `결과 없음`, `오류 뒤 입력 유지` | 스펙 5.4의 문구, 키워드 입력값 유지 |
| `시작일이 종료일보다 늦음` | 요청하지 않고 `시작일이 종료일보다 늦습니다.` |

- [ ] **Step 2: 실패 확인** — `npx vitest run src/search` → FAIL
- [ ] **Step 3: 구현** — 요청 번호를 `useRef`에 두고 마지막 번호의 응답만 쓴다. `MultiSelect`는 `<details>` 안의 체크박스 목록과 찾기 입력으로 만들고, Escape와 바깥 클릭으로 닫는다. 사람은 `이름 (이메일)`이 나오는 `<select>`다. 원문 링크는 `http`, `https`일 때만 만들고 `target="_blank" rel="noreferrer"`를 붙인다. 6줄 넘는 본문은 `line-clamp`로 접고, 버튼은 실제로 잘렸을 때만 보인다.
- [ ] **Step 4: 통과 확인** — `npx vitest run src/search && npm run build` → PASS
- [ ] **Step 5: 커밋** — `발언 조회 화면 추가`

---

### Task 6: 주간 자료 화면

**Files:**
- Create: `frontend/src/digests/{DigestsPage.tsx,DigestsPage.test.tsx}`

**Interfaces:**
- Consumes: `GET /api/digests`, `useLoad`, `Digest`

- [ ] **Step 1: 실패하는 테스트 작성**

| 테스트 | 확인 |
|---|---|
| `최신 자료를 먼저 표시` | 첫 항목이 `aria-current="true"`이고 본문이 보임 |
| `주차 선택` | 다른 주를 누르면 본문이 바뀌고 API를 다시 부르지 않음 |
| `할 일 표` | Markdown 표가 `role="table"`로 나옴 |
| `HTML과 이미지 차단` | `<img src=x>`와 `![x](http://x)`가 있어도 `img` 요소가 없음 |
| `Notion 링크` | `notion_url`이 있을 때만 `Notion에서 열기` |
| `자료 없음` | `아직 만들어진 주간 자료가 없습니다.` |

- [ ] **Step 2: 실패 확인** — `npx vitest run src/digests` → FAIL
- [ ] **Step 3: 구현** — `ReactMarkdown`에 `remarkGfm`과 `disallowedElements={["img"]}`를 쓴다. 링크는 새 탭에서 열고, 넓은 표는 표 안에서 가로로 움직이게 한다.
- [ ] **Step 4: 통과 확인** — `npx vitest run src/digests && npm run build` → PASS
- [ ] **Step 5: 커밋** — `주간 자료 화면 추가`

---

### Task 7: 관리 화면

**Files:**
- Create: `frontend/src/admin/{AdminPage,ChannelsTab,RolesTab,IdentitiesTab,LogsTab,RunsTab}.tsx`, `frontend/src/admin/AdminPage.test.tsx`

**Interfaces:**
- Consumes: Task 3의 관리 API, `useLoad`, `api.send`

- [ ] **Step 1: 실패하는 테스트 작성**

| 테스트 | 확인 |
|---|---|
| `경고는 모든 탭에 표시` | `/admin/logs`에서도 자동 실행 경고와 `수집 오류 채널 N개`가 보임 |
| `채널 켜기` | `{"expected": false, "enabled": true}`를 보내고 목록을 다시 읽음 |
| `먼저 바뀐 경우` | 409 → `다른 관리자가 먼저 바꿔서 적용하지 않았습니다. 최신 상태로 다시 표시합니다.`와 새 값 |
| `저장 중 중복 클릭` | 응답 전에는 그 항목이 비활성화됨 |
| `권한 변경` | `expected`에 화면에서 본 권한을 보냄 |
| `계정 연결 해제` | `(연결 안 함)`을 고르면 `person_id: null` |
| `채널 목록 새로고침 실패` | 서버의 이유를 보여주고 기존 목록 유지 |
| `이름표` | 권한은 `권한 없음/조회자/관리자`, 작업은 `매일 수집/주간 자료`, 상태는 `실행 중/완료/주의/미뤄짐/실패` |

- [ ] **Step 2: 실패 확인** — `npx vitest run src/admin` → FAIL
- [ ] **Step 3: 구현** — 탭은 `NavLink`로 만든다. 채널은 체크박스, 권한과 계정 연결은 `<select>`를 쓴다. 권한 찾기는 입력이 300ms 멈춘 뒤 요청하고 이전 응답은 버린다. 권한과 계정 연결의 안내 문구는 `views.py`의 문구를 그대로 쓴다.
- [ ] **Step 4: 통과 확인** — `npx vitest run && npm run build` → PASS
- [ ] **Step 5: 커밋** — `관리 화면 추가`

---

### Task 8: 배포 전환과 Streamlit 제거

**Files:**
- Modify: `src/meeting/webapp/server.py`, `Dockerfile`, `compose.prod.yml`, `deploy/Caddyfile`(웹소켓 주석), `.gitignore`, `.dockerignore`, `pyproject.toml`, `README.md`, `docs/setup.md`, `docs/google-cloud.md`, `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md`(5.5절에 새 스펙 링크), `tests/test_webapp.py`, `tests/test_compose_cloud.py`
- Delete: `src/meeting/webapp/app.py`, `src/meeting/webapp/views.py`, `.streamlit/config.toml`, `.streamlit/secrets.toml.example`
- Test: `tests/test_webapp_static.py`

**Interfaces:**
- Consumes: `create_app`, `frontend/dist`
- Produces: `create_app(..., frontend_dir: Path = ROOT / "frontend" / "dist")`

- [ ] **Step 1: 실패하는 테스트 작성** (`tmp_path`에 `index.html`과 `assets/a.js`를 만들어 사용)

```python
def test_client_routes_return_index(static_client):
    assert "<div id=\"root\">" in static_client.get("/admin/roles").text

def test_unknown_api_is_json_404(static_client):
    r = static_client.get("/api/nope")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")

def test_missing_asset_is_404(static_client):
    assert static_client.get("/assets/none.js").status_code == 404

def test_files_outside_dist_are_not_served(static_client):
    assert "SECRET" not in static_client.get("/..%2fsecret.txt").text
```

- [ ] **Step 2: 실패 확인** — `pytest tests/test_webapp_static.py -v` → FAIL
- [ ] **Step 3: 정적 파일 제공 구현** — `/assets`는 `StaticFiles`로 제공하고, 그 밖의 GET은 항상 `index.html`을 준다. 요청 경로로 파일을 찾지 않는다. `index.html`은 `Cache-Control: no-cache`. `dist`가 없으면 운영에서는 시작을 거부하고, dev에서는 API만 띄운다.
- [ ] **Step 4: 통과 확인** — `pytest tests/test_webapp_static.py -v` → PASS

- [ ] **Step 5: 배포 구성 변경** — Dockerfile에 `node:24-slim` 빌드 단계(`npm ci && npm run build`)를 넣고 `dist`를 `/app/frontend/dist`로 복사한다. `webapp` 명령은 `uvicorn meeting.webapp.server:create_app --factory --host 0.0.0.0 --port 8501`, 상태 확인은 `/api/health`로 바꾸고 `secrets.toml` 연결을 지운다. `.gitignore`와 `.dockerignore`의 `.streamlit/secrets.toml` 줄은 남긴다. 서버에 남은 비밀 파일이 이미지나 저장소에 들어가지 않게 하기 위해서다.

- [ ] **Step 6: Streamlit 제거** — 위의 파일과 `streamlit` 의존성을 지운다. `tests/test_webapp.py`에서 `default_period`, `resolve_period` 테스트를 지운다(Task 5의 테스트가 대신함). 확인: `git grep -il streamlit -- . ':!docs/superpowers'` 결과가 `.gitignore`, `.dockerignore`, `AGENTS.md`, `CLAUDE.md`와 전환 안내가 있는 문서뿐이다.

- [ ] **Step 7: 문서 변경** — 실행 방법, 개발용 실행(서버와 `npm run dev`), 새 설정 4개를 적는다. 운영 서버의 전환 순서도 적는다: `secrets.toml` 값을 `.env`로 옮기기 → 이미지 빌드 → `webapp` 재시작 → 로그인 확인 → `secrets.toml` 삭제. README의 기술 목록과 폴더 표를 고친다.

- [ ] **Step 8: 전체 확인**

`pytest`, `cd frontend && npx vitest run && npm run build` → 모두 PASS. dev 로그인으로 서버를 띄우고 브라우저에서 1280px, 768px, 375px 폭의 세 화면, 키보드 이동, 콘솔 오류, 외부 요청이 없는지 확인한다. Docker가 있는 환경에서 `docker compose -f compose.prod.yml build webapp`도 확인한다. 실제 Slack 로그인은 운영 주소가 필요하므로, 확인하지 못하면 PR의 "아직 확인하지 않은 것"에 적는다.

- [ ] **Step 9: 커밋** — `조회 화면을 React로 전환하고 Streamlit 제거`
