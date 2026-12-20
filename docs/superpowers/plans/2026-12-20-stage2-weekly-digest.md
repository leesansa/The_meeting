# 2단계: 사내 LLM 주간 회의 자료 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 한 주의 수집 메시지를 사내 LLM으로 요약해, 설계 5.4 형식의 주간 회의 자료를 만들고 Notion에 게시(같은 주는 갱신)하며, 조회 화면에서도 지난 자료를 볼 수 있게 한다.

**Architecture:** `src/meeting/digest/` 패키지. 메시지를 스레드 단위로 묶고(길면 나눔) → LLM이 스레드마다 근거 메시지 ID가 달린 JSON 요약 → 근거 검증으로 환각 항목 제거 → LLM이 스레드 요약을 주제로 묶음 → **최종 정리는 Python이 결정적으로** Markdown(DB·조회 화면용)과 Notion 블록(게시용)을 만든다. LLM은 OpenAI 호환 API(사내 vLLM)로만 부르고, 외부 LLM 주소는 코드에서 거부한다.

**Tech Stack:** 1단계 스택 + `openai>=1.0` (사내 vLLM 호출용, 외부 전송 없음), `notion-client>=2.2`.

**Spec:** `docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md` (5.3 `digests`, 5.4, 5.4.1, 5.5 "지난 주간 자료 목록", 5.5.1 Notion 권한, 7장 2단계)

## Global Constraints

- **사내 설치 모델만 사용.** 대화 내용은 사내 서버 밖으로 나가지 않는다. 외부 LLM API(OpenAI, Anthropic 등)는 쓰지 않으며, 사내 모델 서버가 꺼져 있어도 외부 API로 대신 보내지 않는다.
- LLM 호출은 OpenAI 호환 `/v1/chat/completions`, `openai` 패키지에 `base_url`만 사내 주소로 지정.
- 처리 단계: 스레드별 요약 → 주제별 합치기 → 최종 정리. 작은 모델을 고려해 한 번에 넣는 입력을 제한한다(`digest_max_chars=6000`).
- 환각 방지: 프롬프트에 메시지 ID(`m<id>`)를 넣고, 결과 항목마다 근거 ID를 받는다. 근거 ID가 없거나 그 스레드에 없는 ID면 그 항목은 버린다.
- 자료 형식(설계 5.4): `# 주간 회의 자료 (YYYY-MM-DD ~ MM-DD)` / `## 1. 주요 논의` / `## 2. 결정된 사항` / `## 3. 미해결 이슈 / 확인 필요` / `## 4. 담당자별 할 일` (표: `| 담당자 | 할 일 | 출처 |`) / `## 5. 채널별 활동 요약`. 각 항목 끝에 원문 링크.
- 주 단위: 월 00:00 ~ 일 24:00 KST. 같은 주를 다시 실행하면 새 페이지를 만들지 않고 기존 Notion 페이지와 `digests` 행을 갱신한다.
- 삭제 표시(`deleted=TRUE`)된 메시지는 자료에 넣지 않는다.
- Notion: API 초당 약 3건 제한. "주간 회의 자료" 데이터베이스는 팀장·회의 담당자만 접근하는 공간에 둔다(운영 안내에 명시).
- 조회 화면의 주간 자료 목록은 viewer 이상만 보고, 열람은 `access_log`에 남긴다.
- 1단계 규칙 유지: utf8mb4, UTC 저장/KST 표시, 비밀값 커밋 금지.
- 비목표: 스케줄러(금요일 16:00 자동 실행), 실패 시 Slack 운영 채널 알림 → 5단계. 이번 단계는 CLI 종료 코드로 실패를 알린다.

## Review Focus

1. **LLM이 JSON이 아닌 답을 줌** (설명 문장을 붙이거나 형식이 깨짐): 작은 모델에서 흔하다. 한 번 다시 요청하고, 그래도 안 되면 그 스레드만 빼고 자료는 만들어야 하며, 자료 끝에 "요약 실패 N건"이 보여야 한다. → Task 3 테스트
2. **근거 ID를 지어내거나 빠뜨림**: 그 항목은 자료에 나오면 안 된다. 정상 항목은 남아야 한다. → Task 3 테스트
3. **아주 긴 스레드** (수백 개 답글): 모델 입력 한도를 넘기지 않도록 나눠 요약하고, 나눈 결과가 한 스레드 요약으로 합쳐져야 한다. → Task 2·3 테스트
4. **같은 주 재실행 / Notion에서 페이지를 지운 뒤 재실행**: 재실행은 같은 페이지를 갱신하고(중복 페이지 없음), 지워진(archived) 페이지면 새로 만든다. → Task 5 테스트
5. **Notion 한도**: 텍스트 조각 2000자, 한 번에 블록 100개. 긴 요약이나 많은 항목에서도 게시가 실패하지 않아야 한다. → Task 5 테스트

(LLM 서버 다운 시 외부로 대체하지 않고 실패 종료하는 것, 메시지가 없는 주의 처리는 Task 6 테스트가 다룬다.)

---

## 파일 구조

```
src/meeting/
  config.py                       # (수정) LLM·Notion 설정 추가
  db/tables.py                    # (수정) digests 테이블
  db/migrations/versions/0002_digests.py
  llm.py                          # LLMClient, OpenAICompatibleClient, assert_internal_llm_url, LLMUnavailable
  digest/
    __init__.py
    threads.py                    # ThreadMessage, Thread, load_threads, chunk_thread
    summarize.py                  # Item, Todo, ThreadSummary, summarize_thread
    topics.py                     # Topic, group_topics
    render.py                     # Digest, render_markdown, render_notion_blocks
    notion.py                     # NotionPublisher
    runner.py                     # week_bounds, generate_digest, run_digest, DigestResult
    evaluate.py                   # 모델 비교 보고서 (llm-eval)
  webapp/views.py                 # (수정) digests_view
  webapp/app.py                   # (수정) "주간 자료" 메뉴
  __main__.py                     # (수정) digest, llm-eval 명령
tests/
  fakes.py                        # FakeLLM (순서대로 응답, 호출 기록)
  test_llm.py test_threads.py test_summarize.py test_topics.py
  test_render.py test_notion.py test_digest_runner.py test_evaluate.py
docs/setup.md                     # (수정) vLLM, Notion 준비, digest 실행
```

**설계와 다르게 정한 것 (근거)**
- 설계 5.4.1의 3단계 중 "최종 정리"는 LLM이 아니라 Python이 결정적으로 만든다. 마지막 단계에서 LLM이 문장을 다시 쓰면 근거 검증을 통과한 내용이 바뀔 수 있기 때문이다 (설계상 [제안] 항목).
- 설계 5.4의 "지난 7일(월~일)"과 5.6의 "금요일 16:00 실행"이 맞지 않는다. 금요일에 실행하면 지난주가 아니라 **이번 주 월요일 00:00부터 실행 시점까지**를 다루고, 같은 주에 다시 실행하면 같은 페이지를 갱신한다. 지난주 전체를 만들고 싶으면 `--week`로 그 주 월요일을 지정한다.
- Notion 게시용 블록은 Markdown을 다시 파싱하지 않고 같은 `Digest` 데이터에서 바로 만든다.

---

### Task 1: 설정, digests 테이블, 사내 LLM 클라이언트

**Files:**
- Modify: `pyproject.toml` (의존성 `openai>=1.0`, `notion-client>=2.2`), `src/meeting/config.py`, `src/meeting/db/tables.py`, `.env.example`
- Create: `src/meeting/db/migrations/versions/0002_digests.py`, `src/meeting/llm.py`, `tests/fakes.py`
- Test: `tests/test_llm.py`

**Interfaces:**
- Produces:
  - `Settings`에 추가: `llm_base_url: str = "http://localhost:8000/v1"`, `llm_model: str = ""`, `llm_api_key: str = "EMPTY"`, `llm_timeout_s: float = 300`, `notion_token: str = ""`, `notion_digest_database_id: str = ""`, `digest_max_chars: int = 6000`
  - `digests` 테이블 (설계 5.3 + 두 컬럼): `id`, `week_start DATE UNIQUE`, `period_end DATETIME(6)`(UTC, 자료가 다룬 마지막 시각), `content_md MEDIUMTEXT`, `model VARCHAR(200)`, `notion_page_id VARCHAR(100) NULL`, `created_at DATETIME(6)`, `updated_at DATETIME(6)`
  - ```python
    class LLMUnavailable(RuntimeError): ...

    class LLMClient(Protocol):
        model: str
        def complete(self, system: str, user: str) -> str: ...
        def check(self) -> None: ...        # 서버에 닿지 않으면 LLMUnavailable

    def assert_internal_llm_url(url: str) -> None   # 외부 LLM 호스트면 ValueError
    class OpenAICompatibleClient:                    # implements LLMClient
        def __init__(self, base_url: str, model: str, api_key: str = "EMPTY", timeout_s: float = 300, client=None): ...
        @classmethod
        def from_settings(cls, s: Settings) -> "OpenAICompatibleClient": ...
    ```
  - `tests/fakes.py`: `FakeLLM(responses: list[str | Exception], model="fake")` — `complete` 호출마다 다음 응답을 돌려주거나 예외를 던지고, `calls: list[tuple[str, str]]`에 (system, user)를 기록. `check()`는 `unavailable=True`면 `LLMUnavailable`.

**규칙:**
- `assert_internal_llm_url`: 호스트(소문자)가 다음 중 하나이거나 그 하위 도메인이면 거부한다: `openai.com`, `openai.azure.com`, `anthropic.com`, `googleapis.com`, `mistral.ai`, `cohere.ai`, `cohere.com`, `groq.com`, `together.xyz`, `together.ai`, `openrouter.ai`, `deepseek.com`, `x.ai`. 오류 메시지: `"외부 LLM 주소는 사용할 수 없습니다 (사내 모델만 사용): <host>"`. `__init__`과 `from_settings`에서 호출한다.
- `complete`: `chat.completions.create(model, messages=[system, user], temperature=0)`의 첫 choice content. 연결 실패나 시간 초과(`openai.APIConnectionError`, `openai.APITimeoutError`)는 `LLMUnavailable`로 바꾼다.
- `check`: `models.list()`를 호출하고, 연결 실패는 `LLMUnavailable`로 바꾼다. `llm_model`이 비어 있으면 `ValueError("MEETING_LLM_MODEL을 설정하세요")`.

- [ ] **Step 1: 실패하는 테스트 작성** (`tests/test_llm.py`)

```python
@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "https://API.Anthropic.com",
                                 "https://x.openai.azure.com/v1", "https://openrouter.ai/api/v1"])
def test_external_llm_urls_are_rejected(url):
    with pytest.raises(ValueError, match="사내 모델만"):
        assert_internal_llm_url(url)

@pytest.mark.parametrize("url", ["http://localhost:8000/v1", "http://10.0.3.7:8000/v1",
                                 "http://llm.corp.internal/v1"])
def test_internal_urls_are_allowed(url):
    assert_internal_llm_url(url)

def test_complete_returns_first_choice_with_temperature_zero():
    fake_sdk = FakeOpenAISDK(content="요약")
    c = OpenAICompatibleClient("http://localhost:8000/v1", "m", client=fake_sdk)
    assert c.complete("sys", "user") == "요약"
    assert fake_sdk.last_kwargs["temperature"] == 0
    assert [m["role"] for m in fake_sdk.last_kwargs["messages"]] == ["system", "user"]

def test_connection_error_becomes_llm_unavailable():
    c = OpenAICompatibleClient("http://localhost:8000/v1", "m",
                               client=FakeOpenAISDK(error=openai.APIConnectionError(request=httpx.Request("POST", "http://x"))))
    with pytest.raises(LLMUnavailable):
        c.complete("s", "u")

def test_digests_table_exists(engine):
    with engine.connect() as c:
        ddl = c.exec_driver_sql("SHOW CREATE TABLE digests").one()[1]
    assert "UNIQUE KEY" in ddl and "week_start" in ddl
```
(`FakeOpenAISDK`는 테스트 파일 안에 둔다: `.chat.completions.create(**kw)`와 `.models.list()`를 흉내 낸다.)

- [ ] **Step 2: 실패 확인** — Run: `.venv/bin/pip install -e '.[dev]' && .venv/bin/pytest tests/test_llm.py -v` / Expected: FAIL (ImportError: `meeting.llm`)
- [ ] **Step 3: 구현** — 위 Interfaces·규칙대로. 마이그레이션 0002는 0001처럼 `op.execute`로 DDL을 쓰고 `TABLE_OPTS`(utf8mb4)를 붙인다.
- [ ] **Step 4: 통과 확인** — Run: `.venv/bin/pytest tests/test_llm.py -v` / Expected: 10 passed (parametrize 7 + 3)
- [ ] **Step 5: Commit** — `git add pyproject.toml .env.example src/meeting/config.py src/meeting/db src/meeting/llm.py tests/fakes.py tests/test_llm.py && git commit -m "Add internal-only LLM client, LLM/Notion settings, digests table"`

---

### Task 2: 스레드 묶기와 나누기

**Files:**
- Create: `src/meeting/digest/__init__.py`, `src/meeting/digest/threads.py`
- Test: `tests/test_threads.py`

**Interfaces:**
- Consumes: 1단계 `messages`, `channels`, `identities`, `people` 테이블, `meeting.messages.KST`, `to_utc_naive`
- Produces:
  ```python
  @dataclass(frozen=True)
  class ThreadMessage:
      ref: str            # f"m{messages.id}"
      author: str         # people.name → identities.display_name → external_id
      at_kst: datetime
      body: str
      permalink: str

  @dataclass(frozen=True)
  class Thread:
      key: str            # f"{channel_id}:{thread_key}" (thread_key가 NULL이면 f"{channel_id}:m{id}")
      platform: str
      channel_name: str
      messages: list[ThreadMessage]   # 시간순

  def load_threads(session, start_utc: datetime, end_utc: datetime) -> list[Thread]
  def chunk_thread(thread: Thread, max_chars: int) -> list[Thread]
  def thread_text(thread: Thread) -> str
  ```

**규칙:**
- `load_threads`: `start_utc <= created_at < end_utc`이고 `deleted=FALSE`인 메시지를 `(channel_id, thread_key)`로 묶는다. 묶음에 부모 메시지(같은 thread_key의 `kind='message'`)가 기간 밖에 있으면 맥락을 위해 함께 넣는다(삭제되지 않은 경우만). 스레드 순서는 첫 메시지 시각순.
- `thread_text`: 한 줄에 메시지 하나씩, 형식 `[m12] 김민수 (12-18 14:02): 본문` (본문 안의 줄바꿈은 공백으로 바꿈).
- `chunk_thread`: `thread_text` 길이가 `max_chars` 이하면 `[thread]`. 넘으면 메시지 순서를 유지한 채 각 조각의 `thread_text`가 `max_chars` 이하가 되도록 나눈다(같은 `key`). 메시지 하나가 `max_chars`를 넘으면 그 본문을 `max_chars - 100`자로 자르고 끝에 ` …(생략)`을 붙인다.

- [ ] **Step 1: 실패하는 테스트 작성** — 1단계 `make_msg`와 같은 방식의 헬퍼로 DB에 넣는다(`tests/test_threads.py` 안에 정의).

```python
def test_groups_by_thread_and_orders_by_time(session, seeded_week):
    threads = load_threads(session, WEEK_START_UTC, WEEK_END_UTC)
    assert [len(t.messages) for t in threads] == [3, 1]       # 부모+답글2, 단독 메시지
    assert threads[0].messages[0].ref.startswith("m")
    assert threads[0].messages[0].author == "김민수"

def test_parent_outside_week_is_included_for_context(session, reply_to_old_parent):
    t = load_threads(session, WEEK_START_UTC, WEEK_END_UTC)[0]
    assert t.messages[0].body == "지난주에 올린 부모 글"

def test_deleted_messages_are_excluded(session, seeded_week_with_deleted):
    bodies = [m.body for t in load_threads(session, WEEK_START_UTC, WEEK_END_UTC) for m in t.messages]
    assert "삭제된 메시지" not in bodies

def test_thread_text_format():
    t = Thread("1:T", "slack", "dev", [ThreadMessage("m12", "김민수", datetime(2026,12,18,14,2,tzinfo=KST), "배포\n일정", "u")])
    assert thread_text(t) == "[m12] 김민수 (12-18 14:02): 배포 일정"

def test_long_thread_is_chunked_within_limit():
    t = Thread("1:T", "slack", "dev", [ThreadMessage(f"m{i}", "김", NOW_KST, "가" * 100, "u") for i in range(50)])
    chunks = chunk_thread(t, 1000)
    assert len(chunks) > 1
    assert all(len(thread_text(c)) <= 1000 for c in chunks)
    assert [m.ref for c in chunks for m in c.messages] == [f"m{i}" for i in range(50)]

def test_single_huge_message_is_truncated():
    t = Thread("1:T", "slack", "dev", [ThreadMessage("m1", "김", NOW_KST, "가" * 5000, "u")])
    [c] = chunk_thread(t, 1000)
    assert len(thread_text(c)) <= 1000 and c.messages[0].body.endswith("…(생략)")
```

- [ ] **Step 2: 실패 확인** — Run: `.venv/bin/pytest tests/test_threads.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 규칙대로.
- [ ] **Step 4: 통과 확인** — Run: `.venv/bin/pytest tests/test_threads.py -v` / Expected: 6 passed
- [ ] **Step 5: Commit** — `git add src/meeting/digest tests/test_threads.py && git commit -m "Add thread loading and chunking for digests"`

---

### Task 3: 스레드별 요약과 근거 검증

**Files:**
- Create: `src/meeting/digest/summarize.py`
- Test: `tests/test_summarize.py`

**Interfaces:**
- Consumes: Task 1 `LLMClient`, Task 2 `Thread`, `chunk_thread`, `thread_text`
- Produces:
  ```python
  @dataclass(frozen=True)
  class Item:  text: str; refs: tuple[str, ...]
  @dataclass(frozen=True)
  class Todo:  owner: str; task: str; refs: tuple[str, ...]
  @dataclass(frozen=True)
  class ThreadSummary:
      thread_key: str; platform: str; channel_name: str
      summary: list[Item]          # 조각마다 하나 (나눠진 스레드는 여러 개)
      decisions: list[Item]; open_issues: list[Item]; todos: list[Todo]

  def summarize_thread_with_stats(llm: LLMClient, thread: Thread, max_chars: int) -> tuple[ThreadSummary | None, int]
      # (요약, 근거 검증으로 버린 항목 수). 모든 조각이 실패하면 요약은 None.
  def summarize_thread(llm: LLMClient, thread: Thread, max_chars: int) -> ThreadSummary | None
      # summarize_thread_with_stats(...)[0]
  def parse_json_object(text: str) -> dict          # 실패 시 ValueError
  SUMMARY_SYSTEM_PROMPT: str
  ```

**규칙:**
- 시스템 프롬프트(한국어)에 담을 것: 회의 자료 작성 보조라는 역할 / 주어진 메시지 밖의 내용을 지어내지 말 것 / 출력은 아래 JSON 객체 하나뿐 / 모든 항목에 근거 메시지 ID(`m숫자`)를 `refs`에 1개 이상 / 결정·미해결·할 일이 없으면 빈 배열 / 담당자는 메시지에 나온 이름 그대로, 모르면 `"미정"`.
  ```json
  {"summary": {"text": "...", "refs": ["m1"]},
   "decisions": [{"text": "...", "refs": ["m2"]}],
   "open_issues": [{"text": "...", "refs": ["m3"]}],
   "todos": [{"owner": "김민수", "task": "...", "refs": ["m4"]}]}
  ```
- 사용자 메시지: `채널: #{channel_name} ({platform})\n\n{thread_text(chunk)}`.
- `parse_json_object`: 응답에서 첫 `{`부터 마지막 `}`까지를 `json.loads`한다. 코드 펜스(```json) 안에 있어도 된다. 객체가 아니면 `ValueError`.
- 다시 요청: 파싱이 실패하거나 최상위 키가 빠졌으면, 같은 대화에 이어서가 아니라 사용자 메시지 끝에 `\n\n반드시 위 형식의 JSON 객체 하나만 출력하세요.`를 붙여 **한 번만** 다시 부른다. 그래도 실패하면 그 조각은 실패.
- 검증: 각 항목의 `refs`를 그 조각의 메시지 ref 집합과 비교한다. `refs`가 비었거나 하나라도 집합 밖이면 그 항목은 버린다. `text`/`task`가 빈 문자열인 항목도 버린다. `refs` 값은 `"m12"`, `"[m12]"`, `12`를 모두 `"m12"`로 맞춘다.
- `LLMUnavailable`은 잡지 않고 그대로 올린다(자료 생성 전체를 멈춰야 하므로).

- [ ] **Step 1: 실패하는 테스트 작성**

```python
GOOD = json.dumps({"summary": {"text": "배포를 수요일로 변경", "refs": ["m1", "m2"]},
                   "decisions": [{"text": "수요일 배포", "refs": ["m2"]}],
                   "open_issues": [], "todos": [{"owner": "김민수", "task": "배포 공지", "refs": ["m2"]}]}, ensure_ascii=False)

def test_valid_summary_is_parsed(thread_m1_m2):
    s = summarize_thread(FakeLLM([GOOD]), thread_m1_m2, 6000)
    assert s.summary[0].text == "배포를 수요일로 변경"
    assert s.decisions[0].refs == ("m2",) and s.todos[0].owner == "김민수"

def test_items_with_unknown_or_missing_refs_are_dropped(thread_m1_m2):
    bad = json.dumps({"summary": {"text": "요약", "refs": ["m1"]},
                      "decisions": [{"text": "지어낸 결정", "refs": ["m999"]}, {"text": "근거 없음", "refs": []},
                                    {"text": "정상 결정", "refs": ["[m2]"]}],
                      "open_issues": [], "todos": []}, ensure_ascii=False)
    s, dropped = summarize_thread_with_stats(FakeLLM([bad]), thread_m1_m2, 6000)
    assert [d.text for d in s.decisions] == ["정상 결정"] and dropped == 2

def test_prose_wrapped_json_and_code_fence_are_accepted(thread_m1_m2):
    s = summarize_thread(FakeLLM([f"다음은 요약입니다.\n```json\n{GOOD}\n```"]), thread_m1_m2, 6000)
    assert s is not None

def test_invalid_json_is_retried_once_then_succeeds(thread_m1_m2):
    llm = FakeLLM(["요약할 수 없습니다", GOOD])
    assert summarize_thread(llm, thread_m1_m2, 6000) is not None
    assert len(llm.calls) == 2 and "JSON 객체 하나만" in llm.calls[1][1]

def test_invalid_json_twice_returns_none(thread_m1_m2):
    llm = FakeLLM(["아니요", "{깨진"])
    assert summarize_thread(llm, thread_m1_m2, 6000) is None
    assert len(llm.calls) == 2

def test_long_thread_summarized_per_chunk_and_merged(long_thread):   # 2조각으로 나뉘는 스레드
    r1 = json.dumps({"summary": {"text": "앞부분", "refs": ["m0"]}, "decisions": [], "open_issues": [], "todos": []}, ensure_ascii=False)
    r2 = json.dumps({"summary": {"text": "뒷부분", "refs": ["m49"]}, "decisions": [], "open_issues": [], "todos": []}, ensure_ascii=False)
    s = summarize_thread(FakeLLM([r1, r2]), long_thread, 1000)
    assert [i.text for i in s.summary] == ["앞부분", "뒷부분"]

def test_llm_unavailable_propagates(thread_m1_m2):
    with pytest.raises(LLMUnavailable):
        summarize_thread(FakeLLM([LLMUnavailable("down")]), thread_m1_m2, 6000)
```

- [ ] **Step 2: 실패 확인** — Run: `.venv/bin/pytest tests/test_summarize.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 규칙대로.
- [ ] **Step 4: 통과 확인** — Run: `.venv/bin/pytest tests/test_summarize.py -v` / Expected: 7 passed
- [ ] **Step 5: Commit** — `git add src/meeting/digest/summarize.py tests/test_summarize.py && git commit -m "Add per-thread LLM summaries with evidence validation and retry"`

---

### Task 4: 주제 묶기와 자료 만들기 (Markdown, Notion 블록)

**Files:**
- Create: `src/meeting/digest/topics.py`, `src/meeting/digest/render.py`
- Test: `tests/test_topics.py`, `tests/test_render.py`

**Interfaces:**
- Consumes: Task 3 `ThreadSummary`, `Item`, `Todo`, `parse_json_object`; Task 1 `LLMClient`
- Produces:
  ```python
  @dataclass(frozen=True)
  class Topic:  title: str; summary: str; thread_keys: tuple[str, ...]

  def group_topics(llm: LLMClient, summaries: list[ThreadSummary]) -> list[Topic]

  @dataclass(frozen=True)
  class ChannelActivity:  platform: str; channel_name: str; messages: int; participants: int

  @dataclass(frozen=True)
  class Digest:
      week_start: date
      period_start_kst: datetime
      period_end_kst: datetime
      topics: list[Topic]
      summaries: list[ThreadSummary]
      activity: list[ChannelActivity]
      failed_threads: int
      model: str

  def digest_title(d: Digest) -> str                          # "주간 회의 자료 (2026-12-14 ~ 12-20)"
  def render_markdown(d: Digest, links: dict[str, str]) -> str
  def render_notion_blocks(d: Digest, links: dict[str, str]) -> list[dict]
  ```
  `links`는 ref(`m12`) → 원문 permalink.

**주제 묶기 규칙:**
- 스레드 요약이 0~1개면 LLM을 부르지 않는다(1개면 그 스레드 하나로 된 주제).
- 입력: 스레드마다 `T{n}: [#채널] 요약문들` 한 줄. 출력 JSON: `{"topics": [{"title": "...", "summary": "...", "threads": ["T1", "T3"]}]}`. 프롬프트: 비슷한 논의끼리 묶고, 제목은 20자 안팎, 요약은 한두 문장, 입력에 없는 내용은 쓰지 말 것.
- 입력이 `digest_max_chars`를 넘으면 앞에서부터 그 길이까지 끊어 여러 번 부르고 결과 주제를 이어 붙인다.
- 검증: 없는 `T` 번호는 무시한다. 어느 주제에도 들어가지 않은 스레드는 각자 주제 하나가 된다(제목 = `#채널` + 첫 요약문 앞 20자). 한 스레드가 여러 주제에 나오면 처음 나온 주제에만 둔다. 파싱 실패 시 한 번 다시 요청하고, 그래도 실패하면 모든 스레드를 각자 주제로 한다(자료 생성은 계속된다).

**렌더링 규칙 (Markdown과 Notion이 같은 내용):**
- 제목: `주간 회의 자료 (YYYY-MM-DD ~ MM-DD)` — 기간 끝은 `period_end_kst`의 날짜. 단, 정각 자정이면 그 전날.
- `## 1. 주요 논의`: 주제마다 `### {title}`, 다음 줄에 주제 요약, 그 아래 그 주제의 스레드 요약 항목마다 `- {text} (#{channel}) [원문](링크)`. 링크는 항목 `refs`의 첫 ref.
- `## 2. 결정된 사항` / `## 3. 미해결 이슈 / 확인 필요`: `- {text} (#{channel}) [원문](링크)`. 없으면 `- 없음`.
- `## 4. 담당자별 할 일`: Markdown은 표 `| 담당자 | 할 일 | 출처 |`(담당자 가나다순, 셀 안의 `|`는 `\|`로), Notion은 `- {owner}: {task} [원문]` 목록. 없으면 `- 없음`.
- `## 5. 채널별 활동 요약`: `- {platform} #{channel}: 메시지 {n}건, 참여 {m}명` (메시지 수 내림차순).
- 끝에 구분선과 `_생성: {YYYY-MM-DD HH:MM} KST · 모델: {model} · 대상 기간: {start} ~ {end} KST_`. `failed_threads > 0`이면 그 위에 `> ⚠️ 요약하지 못한 스레드 {n}건이 있습니다. 조회 화면에서 원문을 확인하세요.`
- 스레드 요약이 하나도 없으면 1~4절 대신 `이번 주에는 수집된 논의가 없습니다.` 한 줄(5절은 그대로).
- Notion 블록: `heading_1`(제목은 페이지 제목으로 가므로 본문에는 넣지 않음), `heading_2`, `heading_3`, `paragraph`, `bulleted_list_item`, `quote`, `divider`. `[원문]`은 `rich_text`의 `text.link.url`. **하나의 텍스트 조각은 2000자 이하**로 나눈다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
# test_topics.py
def test_single_summary_needs_no_llm_call(one_summary):
    llm = FakeLLM([])
    assert [t.thread_keys for t in group_topics(llm, [one_summary])] == [(one_summary.thread_key,)]
    assert llm.calls == []

def test_unassigned_and_unknown_threads_are_handled(three_summaries):
    llm = FakeLLM([json.dumps({"topics": [{"title": "배포", "summary": "배포 논의", "threads": ["T1", "T9", "T1"]}]}, ensure_ascii=False)])
    topics = group_topics(llm, three_summaries)
    assert topics[0].thread_keys == (three_summaries[0].thread_key,)
    assert sorted(k for t in topics for k in t.thread_keys) == sorted(s.thread_key for s in three_summaries)

def test_topic_failure_falls_back_to_one_topic_per_thread(three_summaries):
    topics = group_topics(FakeLLM(["모르겠어요", "여전히 아님"]), three_summaries)
    assert len(topics) == 3

# test_render.py
def test_markdown_has_spec_sections_and_links(sample_digest, links):
    md = render_markdown(sample_digest, links)
    assert md.startswith("# 주간 회의 자료 (2026-12-14 ~ 12-20)")
    for h in ["## 1. 주요 논의", "## 2. 결정된 사항", "## 3. 미해결 이슈 / 확인 필요",
              "## 4. 담당자별 할 일", "## 5. 채널별 활동 요약"]:
        assert h in md
    assert "| 담당자 | 할 일 | 출처 |" in md
    assert "[원문](https://acme.slack.com/archives/C1/p2)" in md

def test_failed_threads_warning(sample_digest, links):
    md = render_markdown(replace(sample_digest, failed_threads=2), links)
    assert "요약하지 못한 스레드 2건" in md

def test_empty_week(empty_digest):
    md = render_markdown(empty_digest, {})
    assert "이번 주에는 수집된 논의가 없습니다." in md and "## 5. 채널별 활동 요약" in md

def test_pipe_in_todo_is_escaped(sample_digest_with_pipe_todo, links):
    assert "a \\| b" in render_markdown(sample_digest_with_pipe_todo, links)

def test_notion_blocks_have_links_and_respect_2000_chars(long_text_digest, links):
    blocks = render_notion_blocks(long_text_digest, links)
    texts = [rt for b in blocks for rt in b[b["type"]].get("rich_text", [])]
    assert all(len(rt["text"]["content"]) <= 2000 for rt in texts)
    assert any((rt["text"].get("link") or {}).get("url", "").startswith("https://") for rt in texts)
```

- [ ] **Step 2: 실패 확인** — Run: `.venv/bin/pytest tests/test_topics.py tests/test_render.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 규칙대로.
- [ ] **Step 4: 통과 확인** — Run: 위와 같음 / Expected: 8 passed
- [ ] **Step 5: Commit** — `git add src/meeting/digest/topics.py src/meeting/digest/render.py tests/test_topics.py tests/test_render.py && git commit -m "Add topic grouping and deterministic digest rendering"`

---

### Task 5: Notion 게시 (생성·갱신)

**Files:**
- Create: `src/meeting/digest/notion.py`
- Modify: `tests/fakes.py` (`FakeNotion` 추가 — Task 6도 쓴다)
- Test: `tests/test_notion.py`

**Interfaces:**
- Consumes: Task 4 블록 목록
- Produces:
  ```python
  TITLE_PROPERTY = "이름"
  WEEK_PROPERTY = "주 시작"

  class NotionPublisher:
      def __init__(self, client, database_id: str, sleep=time.sleep, min_interval_s: float = 0.35): ...
      @classmethod
      def from_settings(cls, s: Settings) -> "NotionPublisher": ...   # notion_client.Client(auth=s.notion_token)
      def publish(self, title: str, week_start: date, blocks: list[dict], page_id: str | None) -> str
  ```

**규칙:**
- `page_id`가 있으면 `pages.retrieve`. 찾을 수 없거나(`APIResponseError` code `object_not_found`) `archived`/`in_trash`면 새로 만든다. 살아 있으면 제목·주 시작 속성을 `pages.update`로 갱신하고, `blocks.children.list`의 모든 페이지를 읽어 기존 블록을 `blocks.delete`로 지운 뒤 새 블록을 붙인다.
- 새로 만들기: `pages.create(parent={"database_id": ...}, properties={"이름": title, "주 시작": date})`에 블록 앞 100개를 `children`으로 넣고, 나머지는 `blocks.children.append`로 **100개씩** 붙인다.
- 모든 API 호출 사이에 `min_interval_s` 이상 간격을 둔다(초당 약 3건). `rate_limited`나 5xx 응답은 1초, 2초, 4초를 기다리며 최대 3번 다시 시도한다.
- 반환값: 게시된 페이지 id.

- [ ] **Step 1: 실패하는 테스트 작성** — `tests/fakes.py`의 `FakeNotion(fail_first_create_with: str | None = None, always_fail: str | None = None)`이 `pages.create/retrieve/update`, `blocks.children.list/append`, `blocks.delete`를 메모리로 흉내 내고, 지정한 code의 `notion_client.APIResponseError`를 던진다. 도우미: `pages`(dict), `children(page_id)`, `append_batches(page_id)`(create의 children 포함 배치 크기 목록).

```python
def test_create_new_page_in_batches_of_100():
    fake = FakeNotion(); pub = NotionPublisher(fake, "db1", sleep=lambda s: None)
    pid = pub.publish("주간 회의 자료 (2026-12-14 ~ 12-20)", date(2026,12,14), blocks(250), None)
    assert fake.pages[pid]["parent"] == {"database_id": "db1"}
    assert [len(c) for c in fake.append_batches(pid)] == [100, 100, 50]   # create의 children 포함

def test_republish_same_week_replaces_blocks_on_same_page():
    fake = FakeNotion(); pub = NotionPublisher(fake, "db1", sleep=lambda s: None)
    pid = pub.publish("t", date(2026,12,14), blocks(3), None)
    pid2 = pub.publish("t2", date(2026,12,14), blocks(2), pid)
    assert pid2 == pid and len(fake.children(pid)) == 2 and len(fake.pages) == 1

def test_archived_page_is_recreated():
    fake = FakeNotion(); pub = NotionPublisher(fake, "db1", sleep=lambda s: None)
    pid = pub.publish("t", date(2026,12,14), blocks(1), None)
    fake.pages[pid]["archived"] = True
    assert pub.publish("t", date(2026,12,14), blocks(1), pid) != pid

def test_missing_page_is_recreated():
    fake = FakeNotion(); pub = NotionPublisher(fake, "db1", sleep=lambda s: None)
    assert pub.publish("t", date(2026,12,14), blocks(1), "gone") in fake.pages

def test_rate_limited_is_retried():
    fake = FakeNotion(fail_first_create_with="rate_limited"); slept = []
    NotionPublisher(fake, "db1", sleep=slept.append).publish("t", date(2026,12,14), blocks(1), None)
    assert 1 in slept
```

- [ ] **Step 2: 실패 확인** — Run: `.venv/bin/pytest tests/test_notion.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 규칙대로.
- [ ] **Step 4: 통과 확인** — Run: `.venv/bin/pytest tests/test_notion.py -v` / Expected: 5 passed
- [ ] **Step 5: Commit** — `git add src/meeting/digest/notion.py tests/test_notion.py && git commit -m "Add Notion publisher with create/update and rate limiting"`

---

### Task 6: 자료 생성 실행기, CLI, 모델 비교 도구

**Files:**
- Create: `src/meeting/digest/runner.py`, `src/meeting/digest/evaluate.py`
- Modify: `src/meeting/__main__.py`
- Test: `tests/test_digest_runner.py`, `tests/test_evaluate.py`, `tests/test_cli.py` (`digest`가 LLM 다운 시 종료 코드 1)

**Interfaces:**
- Consumes: Task 1~5 전부
- Produces:
  ```python
  def week_bounds(now: datetime, week_start: date | None = None) -> tuple[date, datetime, datetime]
      # (주 시작 월요일, 시작 UTC, 끝 UTC). week_start가 없으면 now가 속한 주(KST)이며 끝 = min(now, 다음 월요일 00:00 KST).
      # week_start가 있으면 끝 = min(now, week_start+7일 00:00 KST). 월요일이 아니면 ValueError.

  def generate_digest(session, llm: LLMClient, *, week_start: date | None, now: datetime,
                      max_chars: int) -> tuple[Digest, dict[str, str]]

  @dataclass
  class DigestResult:  week_start: date; digest_id: int; notion_page_id: str | None; failed_threads: int

  def run_digest(sessions, llm: LLMClient, publisher: NotionPublisher | None, *, now: datetime,
                 week_start: date | None, max_chars: int) -> DigestResult

  def evaluate_models(session, clients: list[LLMClient], *, week_start: date | None, now: datetime,
                      max_threads: int, max_chars: int, clock=time.monotonic) -> str   # Markdown 보고서
  ```
  - CLI: `python -m meeting digest [--week YYYY-MM-DD] [--no-publish]` → 결과 출력, 실패 시 종료 코드 1. `python -m meeting llm-eval --models m1,m2 [--week ...] [--threads 10] --out report.md`.

**규칙:**
- `run_digest` 순서: ① `llm.check()` (실패하면 `LLMUnavailable`을 그대로 올림 → **아무것도 쓰지 않음**, 외부 대체 없음) ② `generate_digest` ③ `render_markdown`을 `digests`에 week_start 기준 upsert(`model`, `period_end`, `updated_at` 갱신, 기존 `notion_page_id` 유지) 후 커밋 ④ publisher가 있으면 `render_notion_blocks` → `publish(..., page_id=기존 값)` → 받은 page_id 저장 후 커밋. Notion 오류는 DB 저장 뒤에 올라간다(자료는 DB와 조회 화면에 남음).
- `generate_digest`: `load_threads` → 스레드마다 `summarize_thread` (None이면 `failed_threads += 1`) → `group_topics` → 채널별 활동(기간 안 메시지 수, 서로 다른 identity 수) → `Digest`. `links`는 모든 스레드 메시지의 ref→permalink.
- CLI `digest`는 `LLMUnavailable`이면 `사내 LLM 서버에 연결할 수 없습니다 (<base_url>). 주간 자료 생성을 미룹니다.`를 출력하고 종료 코드 1. `--no-publish`이거나 `notion_token`/`notion_digest_database_id`가 비어 있으면 Notion 게시를 건너뛰고 그 사실을 출력한다.
- `evaluate_models`: 그 주 스레드 앞 `max_threads`개(메시지가 많은 순)를 각 모델로 `summarize_thread`해서 보고서를 만든다. 모델별 표: `| 모델 | 성공 스레드 | 실패(JSON) | 버린 항목(근거 불일치) | 평균 소요(초) |`, 그리고 스레드별로 모델들의 요약·결정·할 일을 나란히 적는다. 보고서는 로컬 파일로만 쓴다(첫 줄: `> 이 보고서에는 사내 대화가 담겨 있습니다. 커밋하거나 외부에 공유하지 마세요.`). "버린 항목"은 Task 3의 `summarize_thread_with_stats`로 센다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_week_bounds_friday_covers_monday_until_now():
    now = datetime(2026, 12, 18, 7, 0, tzinfo=UTC)          # 금 16:00 KST
    ws, start, end = week_bounds(now)
    assert ws == date(2026, 12, 14)
    assert start == datetime(2026, 12, 13, 15, 0, tzinfo=UTC) and end == now

def test_week_bounds_explicit_past_week_and_non_monday():
    ws, start, end = week_bounds(datetime(2026, 12, 20, 3, 0, tzinfo=UTC), date(2026, 12, 7))
    assert end == datetime(2026, 12, 13, 15, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        week_bounds(datetime(2026, 12, 20, tzinfo=UTC), date(2026, 12, 8))

def test_llm_down_writes_nothing_and_never_calls_complete(sessions, seeded_week):
    llm = FakeLLM([], unavailable=True)
    with pytest.raises(LLMUnavailable):
        run_digest(sessions, llm, None, now=NOW, week_start=None, max_chars=6000)
    assert count_digests(sessions) == 0 and llm.calls == []

def test_run_digest_saves_and_rerun_updates_same_row_and_page(sessions, seeded_week, scripted_llm_factory):
    fake_notion = FakeNotion(); pub = NotionPublisher(fake_notion, "db1", sleep=lambda s: None)
    r1 = run_digest(sessions, scripted_llm_factory(), pub, now=NOW, week_start=None, max_chars=6000)
    r2 = run_digest(sessions, scripted_llm_factory(), pub, now=NOW + timedelta(hours=1), week_start=None, max_chars=6000)
    assert r1.digest_id == r2.digest_id and r1.notion_page_id == r2.notion_page_id
    assert count_digests(sessions) == 1 and len(fake_notion.pages) == 1

def test_failed_thread_is_counted_and_digest_still_created(sessions, seeded_week):
    llm = FakeLLM(["깨짐", "또 깨짐", GOOD_FOR_SECOND_THREAD])   # 첫 스레드 실패, 두 번째 성공(주제 묶기 생략: 요약 1개)
    r = run_digest(sessions, llm, None, now=NOW, week_start=None, max_chars=6000)
    assert r.failed_threads == 1
    assert "요약하지 못한 스레드 1건" in content_of(sessions, r.digest_id)

def test_empty_week_creates_no_discussion_digest(sessions):
    r = run_digest(sessions, FakeLLM([]), None, now=NOW, week_start=None, max_chars=6000)
    assert "이번 주에는 수집된 논의가 없습니다." in content_of(sessions, r.digest_id)

def test_notion_failure_keeps_db_digest(sessions, seeded_week, scripted_llm_factory):
    pub = NotionPublisher(FakeNotion(always_fail="internal_server_error"), "db1", sleep=lambda s: None)
    with pytest.raises(Exception):
        run_digest(sessions, scripted_llm_factory(), pub, now=NOW, week_start=None, max_chars=6000)
    assert count_digests(sessions) == 1

# test_evaluate.py
def test_report_compares_models(session, seeded_week):
    a = FakeLLM([GOOD_T1, GOOD_T2], model="model-a"); b = FakeLLM(["깨짐", "깨짐", GOOD_T2], model="model-b")
    report = evaluate_models(session, [a, b], week_start=None, now=NOW, max_threads=2, max_chars=6000,
                             clock=iter(range(100)).__next__)
    assert report.splitlines()[0].startswith("> 이 보고서에는 사내 대화가 담겨")
    assert "| model-a | 2 | 0 |" in report and "| model-b | 1 | 1 |" in report
```
(`seeded_week`, `scripted_llm_factory`, `GOOD_*`, `count_digests`, `content_of`는 테스트 파일 안에 정의. `FakeNotion`은 Task 5의 `tests/fakes.py`.)

- [ ] **Step 2: 실패 확인** — Run: `.venv/bin/pytest tests/test_digest_runner.py tests/test_evaluate.py -v` / Expected: FAIL (ImportError)
- [ ] **Step 3: 구현** — 위 규칙대로. CLI 테스트는 1단계 `tests/test_cli.py` 방식으로 `digest`의 LLM 다운 종료 코드 1을 추가한다.
- [ ] **Step 4: 통과 확인** — Run: `.venv/bin/pytest tests/test_digest_runner.py tests/test_evaluate.py tests/test_cli.py -v` / Expected: 11 passed (runner 7 + evaluate 1 + cli 기존 2 + 신규 1)
- [ ] **Step 5: Commit** — `git add src/meeting/digest/runner.py src/meeting/digest/evaluate.py src/meeting/__main__.py tests && git commit -m "Add digest runner, CLI and model comparison report"`

---

### Task 7: 조회 화면의 주간 자료 목록과 운영 안내

**Files:**
- Modify: `src/meeting/webapp/views.py`, `src/meeting/webapp/app.py`, `docs/setup.md`, `README.md`
- Test: `tests/test_webapp.py`

**Interfaces:**
- Consumes: Task 1 `digests` 테이블; 1단계 `log_access`, `can_view`
- Produces:
  - `list_digests(session, limit: int = 52) -> list[DigestRow]` (최신 주부터). `DigestRow(id, week_start, period_end_kst, model, notion_url: str | None, content_md)`. `notion_url = f"https://www.notion.so/{page_id.replace('-', '')}"`.
  - `digests_view(session, viewer)`: 목록을 펼침(expander)으로 보여주고, 각 항목에 Notion 링크와 `st.markdown(content_md)`를 둔다. 화면을 열 때 `log_access(action="view_digests")`.
  - `app.py`: 사이드바 메뉴를 `["조회", "주간 자료"] + (["관리"] if admin)`로. "주간 자료"는 `can_view(role, "search")`와 같은 권한(viewer 이상).

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_list_digests_newest_first_with_notion_url(session):
    insert_digest(session, date(2026,12,7), page_id="1a2b-3c")
    insert_digest(session, date(2026,12,14), page_id=None)
    rows = list_digests(session)
    assert [r.week_start for r in rows] == [date(2026,12,14), date(2026,12,7)]
    assert rows[0].notion_url is None and rows[1].notion_url == "https://www.notion.so/1a2b3c"
```

- [ ] **Step 2: 실패 확인** — Run: `.venv/bin/pytest tests/test_webapp.py -v` / Expected: FAIL (ImportError: `list_digests`)
- [ ] **Step 3: 구현** — 위 Interfaces대로. `docs/setup.md`에 "2단계: 주간 회의 자료" 절을 추가한다:
  - 사내 GPU 서버에 vLLM 띄우기 예: `vllm serve <모델> --host 0.0.0.0 --port 8000 --api-key <사내용 임의 키>`. 모델 라이선스가 상업적 사용을 허용하는지 확인.
  - `.env`: `MEETING_LLM_BASE_URL`, `MEETING_LLM_MODEL`, `MEETING_LLM_API_KEY`. 외부 LLM 주소는 실행이 거부된다는 안내.
  - 모델 고르기: `python -m meeting llm-eval --models 후보1,후보2 --out /안전한/경로/report.md`. 보고서는 커밋하거나 외부에 공유하지 않는다.
  - Notion 준비:
    1. 팀장·회의 담당자만 들어 있는 팀스페이스에 "주간 회의 자료" 데이터베이스를 만든다. 속성은 `이름`(제목), `주 시작`(날짜).
    2. Notion 연동(integration)을 만들어 **그 데이터베이스에만** 연결한다.
    3. `.env`에 `MEETING_NOTION_TOKEN`, `MEETING_NOTION_DIGEST_DATABASE_ID`를 넣는다.
  - 실행: `python -m meeting digest` (이번 주), `--week 2026-12-07` (지난주 전체), `--no-publish` (Notion 없이 DB에만). 자동 실행(금요일 16:00)은 5단계에서 붙인다. 그 전에는 cron으로 실행한다.
  - README "현재 상태"에 2단계를 추가한다.

- [ ] **Step 4: 통과 확인** — Run: `.venv/bin/pytest -v` / Expected: 전체 통과 (1단계 45 + 2단계 신규 46 = 91 passed)

- [ ] **Step 5: 화면 직접 확인 (dev 모드)** — 1단계와 같은 방식으로 Streamlit을 띄우고 Playwright로 확인한다.
  - 이 환경에는 사내 LLM이 없으므로 `digests`에 테스트용 행을 직접 넣는다.
  - "주간 자료" 메뉴에 그 주가 보이고, 펼치면 `## 1. 주요 논의`가 렌더링되어야 한다.
  - 권한 없는 이메일로는 메뉴 자체가 보이지 않아야 한다.

- [ ] **Step 6: Commit** — `git add src/meeting/webapp docs/setup.md README.md tests/test_webapp.py && git commit -m "Add weekly digest list to the webapp and stage 2 setup guide"`

---

## 2단계 완료 기준 (설계 7장)

한 주치 자료가 Notion에 자동 게시됨. 이 환경에는 사내 GPU·vLLM·Notion 토큰이 없으므로, 자동 테스트는 가짜 LLM·가짜 Notion으로 검증한다. 실제 모델로 하는 품질 확인(`llm-eval`)과 실제 Notion 게시는 `docs/setup.md` 절차대로 운영자가 진행한다.
