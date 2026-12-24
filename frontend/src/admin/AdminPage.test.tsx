import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import type { AccessLog, Candidate, Channel, JobRun, Role } from "../api";
import AdminPage from "./AdminPage";

const CHANNELS = "/api/admin/channels";
const RUNS = "/api/admin/runs";
const ROLES = "/api/admin/roles/search";
const IDENTITIES = "/api/admin/identities";
const LOGS = "/api/admin/logs";
const OPTIONS = "/api/search-options";
const CONFLICT = "다른 관리자가 먼저 바꿔서 적용하지 않았습니다. 최신 상태로 다시 표시합니다.";

const channel = (more: Partial<Channel> = {}): Channel => ({
  id: 1, platform: "slack", name: "dev", enabled: false, last_run_at: null, last_error: null, ...more,
});
const person = (role: Role, more = {}) => ({ id: 7, name: "김민수", email: "minsu@example.com", role, ...more });
const candidate = (more: Partial<Candidate> = {}): Candidate => ({
  identity_id: 3, platform: "discord", external_id: "9001", display_name: "minsu", person_id: 7, message_count: 12, ...more,
});
const log = (id: number, action: string, params: AccessLog["params"]): AccessLog => ({
  id, created_at: "2026-12-18T14:02:00+09:00", name: "김민수", action, params,
});
const run = (id: number, more: Partial<JobRun> = {}): JobRun => ({
  id, job: "daily", started_at: "2026-12-18T03:00:00+09:00", finished_at: "2026-12-18T03:05:00+09:00",
  status: "ok", summary: "", ...more,
});

type Reply = () => Response | Promise<Response>;
const json = (body: unknown): Reply => () => Response.json(body);
const fail = (status: number, detail = "x"): Reply => () => Response.json({ detail }, { status });
const done: Reply = () => new Response(null, { status: 204 });
const channels = (...rows: Channel[]) => json({ platforms: ["slack", "discord"], channels: rows });
const identities = (...candidates: Candidate[]) => json({
  people: [{ id: 7, name: "김민수", email: "minsu@example.com" }, { id: 8, name: "이영희", email: "young@example.com" }],
  candidates,
});
function later() {
  let reply!: (r: Response) => void;
  const promise = new Promise<Response>((resolve) => { reply = resolve; });
  return { reply: () => promise, answer: (r: Reply) => act(async () => reply(await r())) };
}

function Path() {
  return <p data-testid="path">{useLocation().pathname}</p>;
}

/** 주소마다 응답을 차례로 돌려주고, 마지막 응답은 반복한다. */
function open(tab: string, replies: Record<string, Reply[]> = {}) {
  const queues: Record<string, Reply[]> = {
    [CHANNELS]: [channels()],
    [RUNS]: [json({ warnings: [], runs: [] })],
    [ROLES]: [json([])],
    [IDENTITIES]: [identities()],
    [LOGS]: [json([])],
    [OPTIONS]: [json({ people: [{ id: 7, name: "김민수", email: "m" }], channels: [{ id: 1, platform: "slack", name: "dev" }] })],
    ...replies,
  };
  const fetch = vi.fn(async (url: string, _init: RequestInit) => {
    const queue = queues[url];
    return (queue.length > 1 ? queue.shift()! : queue[0])();
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter initialEntries={[`/admin/${tab}`]}>
      <Routes><Route path="/admin/:tab" element={<AdminPage />} /></Routes>
      <Path />
    </MemoryRouter>,
  );
  return {
    count: (url: string) => fetch.mock.calls.filter(([u]) => u === url).length,
    sent: (url: string) => fetch.mock.calls.filter(([u]) => u === url)
      .map(([, init]) => [init.method, init.body && JSON.parse(init.body as string)]),
  };
}

const optionTexts = (select: HTMLElement) => within(select).getAllByRole("option").map((o) => o.textContent);
/** 표의 본문을 칸의 글자로 읽는다. */
const cells = () => within(screen.getByRole("table")).getAllByRole("row").slice(1)
  .map((r) => within(r).getAllByRole("cell").map((c) => c.textContent));

const go = (name: string) => userEvent.click(screen.getByRole("link", { name }));

afterEach(() => vi.useRealTimers());

test("탭", async () => {
  open("channels");
  await screen.findByText(/등록된 채널이 없습니다/);
  const tabs = within(screen.getByRole("navigation", { name: "관리 메뉴" })).getAllByRole("link");
  expect(tabs.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
    ["수집 채널", "/admin/channels"], ["권한", "/admin/roles"], ["계정 연결", "/admin/identities"],
    ["조회 기록", "/admin/logs"], ["자동 실행", "/admin/runs"],
  ]);
  expect(tabs[0]).toHaveAttribute("aria-current", "page");
});

test("없는 탭은 채널 탭으로 이동", async () => {
  open("nothing");
  await screen.findByText(/등록된 채널이 없습니다/);
  expect(screen.getByTestId("path")).toHaveTextContent("/admin/channels");
});

test("경고는 모든 탭에 표시", async () => {
  open("logs", {
    [CHANNELS]: [channels(channel({ last_error: "invalid_auth" }), channel({ id: 2, name: "b", last_error: "x" }), channel({ id: 3, name: "c" }))],
    [RUNS]: [json({ warnings: ["주간 자료 작업이 8일 넘게 실행되지 않았습니다."], runs: [] })],
  });
  await screen.findByText("아직 조회 기록이 없습니다.");
  for (const name of ["조회 기록", "권한", "계정 연결", "자동 실행", "수집 채널"]) {
    await userEvent.click(screen.getByRole("link", { name }));
    expect(await screen.findByText("주간 자료 작업이 8일 넘게 실행되지 않았습니다.")).toBeVisible();
    expect(await screen.findByText("수집 오류 채널 2개")).toBeVisible();
  }
});

test("수집 오류가 없으면 개수를 표시하지 않음", async () => {
  open("channels", { [CHANNELS]: [channels(channel())] });
  await screen.findByRole("checkbox");
  expect(screen.queryByText(/수집 오류 채널/)).not.toBeInTheDocument();
});

test("경고를 읽지 못하면 오류와 다시 시도", async () => {
  open("logs", {
    [CHANNELS]: [fail(500), channels(channel({ last_error: "x" }))],
    [RUNS]: [fail(500), json({ warnings: ["경고"], runs: [] })],
  });
  await screen.findByText("아직 조회 기록이 없습니다.");
  expect(screen.getAllByRole("alert")).toHaveLength(2);
  await userEvent.click(screen.getAllByRole("button", { name: "다시 시도" })[0]);
  await userEvent.click(await screen.findByRole("button", { name: "다시 시도" }));
  expect(await screen.findByText("수집 오류 채널 1개")).toBeVisible();
  expect(await screen.findByText("경고")).toBeVisible();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("채널의 수집 상태", async () => {
  open("channels", {
    [CHANNELS]: [channels(channel(), channel({ id: 2, platform: "notion", name: "회의록", last_run_at: "2026-12-18T00:05:00+09:00", last_error: "invalid_auth" }))],
  });
  expect(await screen.findByRole("checkbox", { name: "Notion #회의록" })).toBeVisible();
  expect(screen.getByText("아직 수집 안 함")).toBeVisible();
  expect(screen.getByText("2026-12-18 00:05")).toBeVisible();
  expect(screen.getByText("invalid_auth")).toBeVisible();
  expect(screen.getByText(/한국 시간/)).toBeVisible();
});

test("채널 켜기", async () => {
  const { sent, count } = open("channels", {
    [CHANNELS]: [channels(channel()), channels(channel({ enabled: true }))],
    [`${CHANNELS}/1`]: [done],
  });
  await userEvent.click(await screen.findByRole("checkbox", { name: "Slack #dev" }));
  expect(await screen.findByRole("checkbox", { checked: true })).toBeEnabled();
  expect(sent(`${CHANNELS}/1`)).toEqual([["PATCH", { expected: false, enabled: true }]]);
  expect(count(CHANNELS)).toBe(2);
});

test("먼저 바뀐 경우", async () => {
  open("channels", {
    [CHANNELS]: [channels(channel()), channels(channel({ enabled: true }))],
    [`${CHANNELS}/1`]: [fail(409), done],
  });
  await userEvent.click(await screen.findByRole("checkbox"));
  expect(await screen.findByRole("alert")).toHaveTextContent(`Slack #dev: ${CONFLICT}`);
  expect(await screen.findByRole("checkbox", { checked: true })).toBeEnabled();
  // 다음 변경을 시작하면 이전 안내를 지운다.
  await userEvent.click(screen.getByRole("checkbox"));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  await vi.waitFor(() => expect(screen.getByRole("checkbox")).toBeEnabled());
});

test("저장 중 중복 클릭", async () => {
  const save = later();
  const reread = later();
  const { count } = open("channels", {
    [CHANNELS]: [channels(channel(), channel({ id: 2, name: "b" })), reread.reply],
    [`${CHANNELS}/1`]: [save.reply],
  });
  const box = await screen.findByRole("checkbox", { name: "Slack #dev" });
  await userEvent.click(box);
  expect(box).toBeDisabled();
  expect(screen.getByRole("checkbox", { name: "Slack #b" })).toBeEnabled();
  await userEvent.click(box);
  expect(count(`${CHANNELS}/1`)).toBe(1);
  // 저장이 끝나도 새 값을 읽기 전에는 옛 값으로 누를 수 없다.
  await save.answer(done);
  expect(count(CHANNELS)).toBe(2);
  expect(box).toBeDisabled();
  await reread.answer(channels(channel({ enabled: true }), channel({ id: 2, name: "b" })));
  expect(box).toBeEnabled();
  expect(box).toBeChecked();
});

test("변경 뒤 다시 읽지 못하면 읽을 때까지 잠금", async () => {
  open("channels", {
    [CHANNELS]: [channels(channel()), fail(500), channels(channel({ enabled: true }))],
    [`${CHANNELS}/1`]: [done],
  });
  await userEvent.click(await screen.findByRole("checkbox"));
  const retry = await screen.findByRole("button", { name: "다시 시도" });
  expect(screen.getByRole("checkbox")).toBeDisabled();
  await userEvent.click(retry);
  expect(await screen.findByRole("checkbox", { checked: true })).toBeEnabled();
});

test("채널 저장 중과 다시 읽는 중에 탭을 옮겼다 돌아와도 잠금", async () => {
  const save = later();
  const reread = later();
  open("channels", { [CHANNELS]: [channels(channel()), reread.reply], [`${CHANNELS}/1`]: [save.reply] });
  await userEvent.click(await screen.findByRole("checkbox"));
  await go("권한");
  await go("수집 채널");
  expect(screen.getByRole("checkbox")).toBeDisabled();
  await save.answer(done);
  await go("권한");
  await go("수집 채널");
  expect(screen.getByRole("checkbox")).toBeDisabled();
  await reread.answer(channels(channel({ enabled: true })));
  expect(screen.getByRole("checkbox")).toBeEnabled();
  expect(screen.getByRole("checkbox")).toBeChecked();
});

test("채널을 다시 읽지 못했을 때 탭을 옮겼다 돌아와도 잠금", async () => {
  open("channels", {
    [CHANNELS]: [channels(channel()), fail(500), channels(channel({ enabled: true }))],
    [`${CHANNELS}/1`]: [done],
  });
  await userEvent.click(await screen.findByRole("checkbox"));
  await screen.findByRole("button", { name: "다시 시도" });
  await go("권한");
  await go("수집 채널");
  expect(screen.getByRole("checkbox")).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
  expect(await screen.findByRole("checkbox", { checked: true })).toBeEnabled();
});

const selectTabs = [
  { tab: "roles", name: "권한", list: ROLES, path: "/api/admin/people/7/role", label: "김민수 (minsu@example.com)",
    before: json([person("viewer")]), after: json([person("admin")]), pick: "관리자", old: "viewer", now: "admin" },
  { tab: "identities", name: "계정 연결", list: IDENTITIES, path: `${IDENTITIES}/3`, label: "Discord minsu (9001)",
    before: identities(candidate()), after: identities(candidate({ person_id: 8 })), pick: "이영희 (young@example.com)", old: "7", now: "8" },
];

test.each(selectTabs)("$name 저장 중과 다시 읽는 중에 탭을 옮겼다 돌아와도 잠금", async ({ tab, name, list, path, before, after, pick, old, now }) => {
  const save = later();
  const reread = later();
  open(tab, { [list]: [before, before, reread.reply, after], [path]: [save.reply] });
  await userEvent.selectOptions(await screen.findByRole("combobox"), pick);
  await go("자동 실행");
  await go(name);
  const select = await screen.findByRole("combobox");
  expect(select).toBeDisabled();
  expect(select).toHaveValue(old);
  await save.answer(done);
  expect(select).toBeDisabled();
  // 다시 읽는 중에 떠났다 돌아오면 새로 읽은 값만 보인다.
  await go("자동 실행");
  await go(name);
  expect(await screen.findByRole("combobox")).toHaveValue(now);
  expect(screen.getByRole("combobox")).toBeEnabled();
  await reread.answer(before);
  expect(screen.getByRole("combobox")).toHaveValue(now);
});

test.each(selectTabs)("$name 다시 읽지 못했을 때 탭을 옮겼다 돌아오면 옛 값을 보여주지 않음", async ({ tab, name, list, path, before, after, pick, now }) => {
  open(tab, { [list]: [before, fail(500), fail(500), after], [path]: [done] });
  await userEvent.selectOptions(await screen.findByRole("combobox"), pick);
  await screen.findByRole("button", { name: "다시 시도" });
  expect(screen.getByRole("combobox")).toBeDisabled();
  await go("자동 실행");
  await go(name);
  const retry = await screen.findByRole("button", { name: "다시 시도" });
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  await userEvent.click(retry);
  expect(await screen.findByRole("combobox")).toHaveValue(now);
  expect(screen.getByRole("combobox")).toBeEnabled();
});

test.each(selectTabs)("$name 탭을 떠난 사이의 실패 안내와 새 값", async ({ tab, name, list, path, label, before, after, pick, now }) => {
  const save = later();
  open(tab, { [list]: [before, after], [path]: [save.reply] });
  await userEvent.selectOptions(await screen.findByRole("combobox"), pick);
  await go("자동 실행");
  await save.answer(fail(409));
  await go(name);
  expect(await screen.findByRole("combobox")).toHaveValue(now);
  expect(screen.getByRole("combobox")).toBeEnabled();
  expect(screen.getByRole("alert")).toHaveTextContent(`${label}: ${CONFLICT}`);
});

test("겹친 변경의 결과가 서로 덮지 않음", async () => {
  const [a, b, again] = [later(), later(), later()];
  open("channels", {
    [CHANNELS]: [channels(channel({ name: "a" }), channel({ id: 2, name: "b" }))],
    [`${CHANNELS}/1`]: [a.reply, done],
    [`${CHANNELS}/2`]: [b.reply, again.reply],
  });
  const box = (name: string) => screen.getByRole("checkbox", { name: `Slack #${name}` });
  const alerts = () => screen.queryAllByRole("alert").map((e) => e.textContent);
  await screen.findAllByRole("checkbox");
  await userEvent.click(box("a"));
  await userEvent.click(box("b"));
  await b.answer(fail(409));
  expect(alerts()).toEqual([`Slack #b: ${CONFLICT}`]);

  // 같은 항목을 다시 바꾸면 그 항목의 안내를 지운다.
  await userEvent.click(box("b"));
  expect(alerts()).toEqual([]);
  await again.answer(fail(409));
  await a.answer(fail(500, "저장하지 못했습니다."));
  expect(alerts()).toEqual([`Slack #b: ${CONFLICT}`, "Slack #a: 저장하지 못했습니다."]);

  // 진행 중인 변경이 없을 때 새로 바꾸면 끝난 안내를 모두 지운다.
  await userEvent.click(box("a"));
  expect(alerts()).toEqual([]);
  await vi.waitFor(() => expect(box("a")).toBeEnabled());
});

test("채널 목록 새로고침", async () => {
  const sync = later();
  const { sent } = open("channels", {
    [CHANNELS]: [channels(), channels(channel())],
    [`${CHANNELS}/sync/slack`]: [sync.reply],
  });
  const button = await screen.findByRole("button", { name: "Slack 채널 목록 새로고침" });
  expect(screen.getByRole("button", { name: "Discord 채널 목록 새로고침" })).toBeVisible();
  expect(screen.queryByRole("button", { name: /Notion/ })).not.toBeInTheDocument();
  await userEvent.click(button);
  expect(button).toBeDisabled();
  await sync.answer(done);
  expect(await screen.findByText("Slack: 채널 목록을 가져왔습니다. 새 채널은 꺼진 상태입니다.")).toBeVisible();
  expect(await screen.findByRole("checkbox", { name: "Slack #dev" })).toBeVisible();
  expect(sent(`${CHANNELS}/sync/slack`)).toEqual([["POST", undefined]]);
  expect(button).toBeEnabled();
});

test("채널 목록 새로고침 실패", async () => {
  open("channels", {
    [CHANNELS]: [channels(channel())],
    [`${CHANNELS}/sync/slack`]: [fail(502, "채널 목록을 가져오지 못했습니다: invalid_auth")],
  });
  await userEvent.click(await screen.findByRole("button", { name: "Slack 채널 목록 새로고침" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("채널 목록을 가져오지 못했습니다: invalid_auth");
  expect(screen.getByRole("checkbox", { name: "Slack #dev" })).toBeVisible();
  await vi.waitFor(() => expect(screen.getByRole("button", { name: "Slack 채널 목록 새로고침" })).toBeEnabled());
});

test("권한 변경", async () => {
  const { sent } = open("roles", {
    [ROLES]: [json([person("viewer")]), json([person("admin")])],
    "/api/admin/people/7/role": [done],
  });
  const select = await screen.findByRole("combobox", { name: "김민수 (minsu@example.com) 권한" });
  expect(optionTexts(select)).toEqual(["권한 없음", "조회자", "관리자"]);
  expect(screen.getByText("권한이 있는 사람만 보입니다. 새로 권한을 주려면 이름이나 이메일로 찾으세요.")).toBeVisible();
  await userEvent.selectOptions(select, "관리자");
  await vi.waitFor(() => expect(select).toHaveValue("admin"));
  expect(sent("/api/admin/people/7/role")).toEqual([["PATCH", { expected: "viewer", role: "admin" }]]);
  expect(sent(ROLES)).toEqual([["POST", { query: "" }], ["POST", { query: "" }]]);
});

test("권한 변경 실패는 서버의 값으로 되돌림", async () => {
  const { count } = open("roles", {
    [ROLES]: [json([person("viewer")]), json([person("none")])],
    "/api/admin/people/7/role": [fail(500)],
  });
  const select = await screen.findByRole("combobox");
  await userEvent.selectOptions(select, "관리자");
  expect(await screen.findByRole("alert")).toHaveTextContent("김민수 (minsu@example.com): 서버에서 오류가 발생했습니다.");
  await vi.waitFor(() => expect(select).toBeEnabled());
  expect(select).toHaveValue("none");
  expect(count(ROLES)).toBe(2);
});

test("권한 찾기는 입력이 멈춘 뒤 요청하고 이전 응답을 버림", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  const old = later();
  const latest = later();
  const { sent } = open("roles", { [ROLES]: [json([person("viewer")]), old.reply, latest.reply] });
  await wait(0);
  const input = screen.getByRole("textbox", { name: "이름 또는 이메일로 찾기" });
  const type = (value: string) => fireEvent.change(input, { target: { value } });
  const none = "찾는 사람이 없습니다. 한 번 이상 로그인했거나 Slack에서 수집된 사람만 나옵니다.";

  type("이");
  await wait(200);
  type("이영");
  await wait(299);
  expect(sent(ROLES)).toHaveLength(1);
  await wait(1);
  expect(sent(ROLES).slice(1)).toEqual([["POST", { query: "이영" }]]);
  expect(screen.queryByText(none)).not.toBeInTheDocument();

  type("없는사람");
  await old.answer(json([person("none", { id: 8, name: "이영희" })]));
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  await wait(300);
  expect(screen.queryByText(none)).not.toBeInTheDocument();
  await latest.answer(json([]));
  expect(screen.getByText(none)).toBeVisible();
});

test("늦게 온 이전 검색 응답이 최신 결과를 덮지 않음", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  const old = later();
  const latest = later();
  const { sent } = open("roles", { [ROLES]: [json([]), old.reply, latest.reply] });
  await wait(0);
  for (const value of ["김", "이"]) {
    fireEvent.change(screen.getByRole("textbox"), { target: { value } });
    await wait(300);
  }
  expect(sent(ROLES).slice(1)).toEqual([["POST", { query: "김" }], ["POST", { query: "이" }]]);
  await latest.answer(json([person("none", { id: 8, name: "이영희" })]));
  await old.answer(json([person("viewer")]));
  expect(cells().map(([name]) => name)).toEqual(["이영희"]);
});

test("계정 연결 해제", async () => {
  const { sent } = open("identities", {
    [IDENTITIES]: [identities(candidate()), identities(candidate({ person_id: null }))],
    [`${IDENTITIES}/3`]: [done],
  });
  const select = await screen.findByRole("combobox", { name: "Discord minsu (9001) 연결할 사람" });
  expect(cells()[0].slice(0, 4)).toEqual(["Discord", "minsu", "9001", "12"]);
  expect(optionTexts(select)).toEqual(["(연결 안 함)", "김민수 (minsu@example.com)", "이영희 (young@example.com)"]);
  expect(screen.getByText(/Discord 계정과 사내 이메일로 연결되지 않은 계정입니다\. .*바꾼 기록은 조회 기록에 남습니다\./)).toBeVisible();
  await userEvent.selectOptions(select, "(연결 안 함)");
  await vi.waitFor(() => expect(select).toHaveValue(""));
  expect(sent(`${IDENTITIES}/3`)).toEqual([["PATCH", { expected_person_id: 7, person_id: null }]]);
});

test("계정 연결", async () => {
  const { sent } = open("identities", {
    [IDENTITIES]: [identities(candidate({ person_id: null, display_name: null })), identities(candidate({ person_id: 8 }))],
    [`${IDENTITIES}/3`]: [done],
  });
  const select = await screen.findByRole("combobox", { name: "Discord 9001 (9001) 연결할 사람" });
  await userEvent.selectOptions(select, "이영희 (young@example.com)");
  await vi.waitFor(() => expect(select).toHaveValue("8"));
  expect(sent(`${IDENTITIES}/3`)).toEqual([["PATCH", { expected_person_id: null, person_id: 8 }]]);
});

const logs = [
  log(1, "search", { end: "2026-12-18", start: "2026-12-12", keyword: "배포", person_id: 7, platforms: ["slack", "notion"], channel_ids: [1, 99] }),
  log(2, "export_csv", { person_id: null, platforms: [], channel_ids: [], keyword: "" }),
  log(3, "view_digests", {}),
  log(4, "set_role", { role: "none", target_person_id: 55 }),
  log(5, "link_identity", { to: 7, from: null, identity_id: 3 }),
  log(6, "purge", { days: null, role: "owner", person_id: "7" }),
  log(7, "view_digests", null),
  log(8, "search", { platforms: [["slack"]] }),
];

test("조회 기록의 작업과 조건", async () => {
  open("logs", { [LOGS]: [json(logs)] });
  await screen.findByText(/사람: 김민수 · 시작일/);
  expect(cells().map((row) => row.slice(2))).toEqual([
    ["발언 조회", "사람: 김민수 · 시작일: 2026-12-12 · 종료일: 2026-12-18 · 플랫폼: Slack, Notion · 채널: Slack #dev, #99 · 키워드: 배포"],
    ["CSV 받기", ""],
    ["주간 자료 보기", ""],
    ["권한 변경", "대상: #55 · 권한: 권한 없음"],
    ["계정 연결 변경", "계정 #3 · 이전: (연결 안 함) · 이후: 김민수"],
    ["purge", 'person_id: "7" · role: "owner" · days: null'],
    ["주간 자료 보기", ""],
    ["발언 조회", 'platforms: [["slack"]]'],
  ]);
  expect(cells()[0].slice(0, 2)).toEqual(["2026-12-18 14:02", "김민수"]);
  expect(screen.getByRole("columnheader", { name: "시각 (한국 시간)" })).toBeVisible();
});

test("이름을 읽지 못해도 기록은 표시", async () => {
  open("logs", { [LOGS]: [json(logs)], [OPTIONS]: [fail(500), json({ people: [{ id: 7, name: "김민수" }], channels: [] })] });
  expect(await screen.findByText(/이름을 불러오지 못해 번호로 표시합니다\. 서버에서 오류가 발생했습니다/)).toBeVisible();
  expect(await screen.findByText(/사람: #7 .*채널: #1, #99/)).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
  expect(await screen.findByText(/사람: 김민수 .*채널: #1, #99/)).toBeVisible();
  expect(screen.queryByText(/번호로 표시합니다/)).not.toBeInTheDocument();
});

test("이름표", async () => {
  open("runs", {
    [RUNS]: [json({ warnings: [], runs: [
      run(1, { status: "running", finished_at: null }), run(2, { job: "digest", summary: "2건" }), run(3, { status: "warning" }),
      run(4, { status: "deferred" }), run(5, { status: "failed" }), run(6, { job: "purge" }),
    ] })],
  });
  await screen.findByRole("table");
  expect(cells()).toEqual([
    ["매일 수집", "2026-12-18 03:00", "", "실행 중", ""],
    ["주간 자료", "2026-12-18 03:00", "2026-12-18 03:05", "완료", "2건"],
    ["매일 수집", "2026-12-18 03:00", "2026-12-18 03:05", "주의", ""],
    ["매일 수집", "2026-12-18 03:00", "2026-12-18 03:05", "미뤄짐", ""],
    ["매일 수집", "2026-12-18 03:00", "2026-12-18 03:05", "실패", ""],
    ["purge", "2026-12-18 03:00", "2026-12-18 03:05", "완료", ""],
  ]);
  expect(screen.getByRole("columnheader", { name: "시작 (한국 시간)" })).toBeVisible();
});

test.each([
  ["runs", "아직 자동 실행 기록이 없습니다. 스케줄러를 띄우면 매일 작업과 주간 작업이 여기에 남습니다."],
  ["identities", "연결할 계정이 없습니다."],
])("%s 탭이 비어 있음", async (tab, text) => {
  open(tab);
  expect(screen.getByRole("status")).toHaveTextContent("불러오는 중입니다.");
  expect(await screen.findByText(text)).toBeVisible();
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});

test.each([
  ["roles", ROLES, json([person("viewer")])],
  ["identities", IDENTITIES, identities(candidate())],
  ["logs", LOGS, json([log(1, "search", {})])],
])("%s 탭 불러오기 실패 뒤 다시 시도", async (tab, url, reply) => {
  open(tab, { [url]: [fail(500), reply] });
  await userEvent.click(await screen.findByRole("button", { name: "다시 시도" }));
  const table = await screen.findByRole("table");
  expect(table.parentElement).toHaveClass("table-wrap");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
