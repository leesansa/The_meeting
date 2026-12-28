import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { api, type Me } from "./api";
import App from "./App";

const viewer: Me = { email: "lead@example.com", role: "viewer", can_logout: true };
const admin: Me = { ...viewer, role: "admin" };
const none: Me = { ...viewer, role: "none" };
const fail = (status: number) => Response.json({ detail: "x" }, { status });

function Path() {
  return <output data-testid="path">{useLocation().pathname}</output>;
}

/** /api/me는 me를 차례로 돌려주고(마지막 값은 반복), 선택 목록과 관리 화면의 공통 요청은 비어 있고, 그 밖의 요청은 other를 돌려준다. */
function open(path: string, me: (Me | number | Promise<Me>)[], other: (url: string) => Response | Promise<Response> = () => Response.json([])) {
  const queue = [...me];
  const fetch = vi.fn(async (url: string) => {
    if (url === "/api/search-options") return Response.json({ people: [], channels: [] });
    if (url === "/api/admin/channels") return Response.json({ platforms: [], channels: [] });
    if (url === "/api/admin/runs") return Response.json({ warnings: [], runs: [] });
    if (url !== "/api/me") return other(url);
    const next = await (queue.length > 1 ? queue.shift()! : queue[0]);
    if (next === 0) throw new TypeError("Failed to fetch");
    return typeof next === "number" ? fail(next) : Response.json(next);
  });
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter initialEntries={[path]}><App /><Path /></MemoryRouter>);
  return { meCalls: () => fetch.mock.calls.filter(([url]) => url === "/api/me").length };
}

const callApi = () => act(async () => { await api.get("/api/digests").catch(() => {}); });
const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const loginLink = () => screen.findByRole("link", { name: "Slack으로 로그인" });

test("로그인 전에는 로그인 화면", async () => {
  open("/", [401]);
  expect(await loginLink()).toHaveAttribute("href", "/login");
  expect(screen.getByText("팀장과 회의 담당자만 사용할 수 있습니다.")).toBeVisible();
});

test("다른 워크스페이스 오류 안내", async () => {
  open("/?login_error=workspace", [401]);
  expect(await screen.findByRole("alert")).toHaveTextContent("회사 Slack 워크스페이스 계정으로만 로그인할 수 있습니다.");
});

test("그 밖의 로그인 실패 안내", async () => {
  open("/?login_error=failed", [401]);
  expect(await screen.findByRole("alert")).toHaveTextContent("로그인하지 못했습니다. 다시 시도하세요.");
});

test("권한 없는 사람", async () => {
  open("/", [none]);
  expect(await screen.findByText("권한이 없습니다. 관리자에게 문의하세요.")).toBeVisible();
  expect(screen.getByText(/lead@example\.com/)).toBeVisible();
  expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
});

test("조회자에게 관리 메뉴가 없음", async () => {
  open("/admin/channels", [viewer]);
  await heading("발언 조회");
  expect(screen.getByTestId("path")).toHaveTextContent(/^\/$/);
  expect(screen.queryByRole("link", { name: "관리" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "발언 조회" })).toHaveAttribute("aria-current", "page");
});

test("관리자는 /admin에서 채널 탭으로 이동", async () => {
  open("/admin", [admin]);
  await heading("관리");
  await waitFor(() => expect(screen.getByTestId("path")).toHaveTextContent("/admin/channels"));
  expect(screen.getByRole("link", { name: "관리" })).toHaveAttribute("aria-current", "page");
  expect(await screen.findByText(/등록된 채널이 없습니다/)).toBeVisible();
});

/** 관리자가 자기 권한을 바꾼다. 바꾼 뒤의 관리 요청은 403이다. */
async function demoteSelf(after: Me, label: string) {
  let demoted = false;
  open("/admin/roles", [admin, after], (url) => {
    if (url === "/api/admin/people/1/role") {
      demoted = true;
      return new Response(null, { status: 204 });
    }
    return demoted ? fail(403) : Response.json([{ id: 1, name: "팀장", email: admin.email, role: "admin" }]);
  });
  await userEvent.selectOptions(await screen.findByRole("combobox", { name: /팀장/ }), label);
}

test("자기 권한을 조회자로 낮추면 발언 조회로 이동", async () => {
  await demoteSelf(viewer, "조회자");
  await heading("발언 조회");
  expect(screen.getByTestId("path")).toHaveTextContent(/^\/$/);
  expect(screen.queryByRole("link", { name: "관리" })).not.toBeInTheDocument();
});

test("자기 권한을 없애면 권한 없음 화면", async () => {
  await demoteSelf(none, "권한 없음");
  expect(await screen.findByText("권한이 없습니다. 관리자에게 문의하세요.")).toBeVisible();
  expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
});

test("자기 권한을 낮추는 중에 다른 탭으로 옮겨도 관리 화면을 닫음", async () => {
  let answer!: () => void;
  const saved = new Promise<Response>((resolve) => { answer = () => resolve(new Response(null, { status: 204 })); });
  open("/admin/roles", [admin, viewer], (url) => (
    url === "/api/admin/people/1/role" ? saved : Response.json([{ id: 1, name: "팀장", email: admin.email, role: "admin" }])
  ));
  await userEvent.selectOptions(await screen.findByRole("combobox", { name: /팀장/ }), "조회자");
  await userEvent.click(screen.getByRole("link", { name: "자동 실행" }));
  await act(async () => answer());
  await heading("발언 조회");
  expect(screen.queryByRole("link", { name: "관리" })).not.toBeInTheDocument();
});

test("다른 사람의 권한을 바꾸면 화면과 안내를 유지", async () => {
  const people = [{ id: 1, name: "김민수", email: "m@example.com", role: "viewer" }, { id: 2, name: "이영희", email: "y@example.com", role: "viewer" }];
  const { meCalls } = open("/admin/roles", [admin], (url) => {
    if (url === "/api/admin/people/1/role") return fail(500);
    if (url === "/api/admin/people/2/role") return new Response(null, { status: 204 });
    return Response.json(people);
  });
  const title = await heading("관리");
  // 두 변경을 겹쳐 보내 실패 안내가 남아 있게 한다.
  const [first, second] = await screen.findAllByRole("combobox");
  fireEvent.change(first, { target: { value: "admin" } });
  fireEvent.change(second, { target: { value: "admin" } });
  await waitFor(() => expect(meCalls()).toBe(2));
  await waitFor(() => screen.getAllByRole("combobox").forEach((box) => expect(box).toBeEnabled()));
  expect(screen.getByRole("heading", { level: 1 })).toBe(title);
  expect(screen.getByText(/김민수 \(m@example\.com\): /)).toBeVisible();
  expect(screen.getByTestId("path")).toHaveTextContent("/admin/roles");
});

test("저장 중에 주 메뉴의 관리를 다시 눌러도 잠금과 안내를 유지", async () => {
  let answer!: () => void;
  const saved = new Promise<Response>((resolve) => { answer = () => resolve(fail(500)); });
  open("/admin/roles", [admin], (url) => (
    url === "/api/admin/people/1/role" ? saved : Response.json([{ id: 1, name: "김민수", email: "m@example.com", role: "viewer" }])
  ));
  await userEvent.selectOptions(await screen.findByRole("combobox"), "관리자");
  const menu = screen.getByRole("link", { name: "관리" });
  expect(menu).toHaveAttribute("aria-current", "page");
  await userEvent.click(menu);
  await waitFor(() => expect(screen.getByTestId("path")).toHaveTextContent("/admin/channels"));
  await userEvent.click(screen.getByRole("link", { name: "권한" }));
  expect(await screen.findByRole("combobox")).toBeDisabled();
  await act(async () => answer());
  expect(await screen.findByText(/김민수 \(m@example\.com\): /)).toBeVisible();
  await waitFor(() => expect(screen.getByRole("combobox")).toBeEnabled());
});

test("사용 중 만료", async () => {
  open("/", [viewer], () => fail(401));
  await heading("발언 조회");
  await callApi();
  expect(await loginLink()).toBeVisible();
});

test("사용 중 권한 회수", async () => {
  open("/", [viewer, none], () => fail(403));
  await heading("발언 조회");
  await callApi();
  expect(await screen.findByText("권한이 없습니다. 관리자에게 문의하세요.")).toBeVisible();
});

test("권한이 그대로인데 403이면 한 번만 확인하고 화면을 유지", async () => {
  let answer!: (me: Me) => void;
  const { meCalls } = open("/", [viewer, new Promise<Me>((resolve) => { answer = resolve; })], () => fail(403));
  const title = await heading("발언 조회");
  await callApi();
  expect(meCalls()).toBe(2);
  // 화면을 새로 만들면 첫 요청이 다시 나가 403이 반복된다.
  expect(screen.getByRole("heading", { level: 1 })).toBe(title);
  await act(async () => answer({ ...viewer, can_logout: false }));
  expect(screen.queryByRole("button", { name: "로그아웃" })).not.toBeInTheDocument();
  expect(meCalls()).toBe(2);
  expect(screen.getByRole("heading", { level: 1 })).toBe(title);
});

test("다른 계정으로 바뀌면 이전 계정의 검색 조건과 결과를 지움", async () => {
  open("/", [viewer, { ...viewer, email: "new@example.com" }], (url) => (
    url === "/api/messages/search" ? Response.json({ rows: [], limit: 500 }) : fail(403)
  ));
  await userEvent.type(await screen.findByRole("textbox", { name: "키워드" }), "연봉");
  await userEvent.click(screen.getByRole("button", { name: "검색" }));
  await screen.findByText("조건에 맞는 메시지가 없습니다.");
  await callApi();
  expect(await screen.findByText("new@example.com")).toBeVisible();
  expect(screen.getByRole("textbox", { name: "키워드" })).toHaveValue("");
  expect(screen.queryByText("조건에 맞는 메시지가 없습니다.")).not.toBeInTheDocument();
});

/** 다른 탭이 계정을 알린 것처럼 보내고, 전달될 때까지 기다린다. */
async function announce(email: string) {
  const [tab, listener] = [new BroadcastChannel("meeting:account"), new BroadcastChannel("meeting:account")];
  await act(async () => {
    const delivered = new Promise((resolve) => { listener.onmessage = resolve; });
    tab.postMessage(email);
    await delivered;
  });
  tab.close();
  listener.close();
}

test("다른 탭에서 계정이 바뀌면 한 번만 다시 읽고 이전 검색 조건을 지움", async () => {
  const { meCalls } = open("/", [viewer, { ...viewer, email: "new@example.com" }]);
  await userEvent.type(await screen.findByRole("textbox", { name: "키워드" }), "연봉");
  await announce("new@example.com");
  expect(await screen.findByText("new@example.com")).toBeVisible();
  expect(screen.getByRole("textbox", { name: "키워드" })).toHaveValue("");
  await announce("new@example.com");
  expect(meCalls()).toBe(2);
});

test("계정을 처음 읽는 중에 온 알림도 놓치지 않고 옛 응답을 버림", async () => {
  let answer!: (me: Me) => void;
  const { meCalls } = open("/", [new Promise<Me>((resolve) => { answer = resolve; }), { ...viewer, email: "new@example.com" }]);
  await announce("new@example.com");
  expect(await screen.findByText("new@example.com")).toBeVisible();
  await act(async () => answer(viewer));
  expect(screen.getByText("new@example.com")).toBeVisible();
  expect(meCalls()).toBe(2);
});

test("계정이 바뀌어도 알림 채널을 다시 열지 않음", async () => {
  // 닫고 다시 여는 순간에 온 다른 탭의 알림은 사라진다.
  const opened = vi.fn();
  vi.stubGlobal("BroadcastChannel", class extends BroadcastChannel {
    constructor(name: string) {
      super(name);
      opened();
    }
  });
  open("/", [viewer, { ...viewer, email: "new@example.com" }], () => fail(403));
  await screen.findByText(viewer.email);
  await callApi();
  expect(await screen.findByText("new@example.com")).toBeVisible();
  expect(opened).toHaveBeenCalledTimes(1);
});

test("다른 탭이 같은 계정을 알리면 다시 읽지 않음", async () => {
  const { meCalls } = open("/", [viewer]);
  await userEvent.type(await screen.findByRole("textbox", { name: "키워드" }), "연봉");
  await announce(viewer.email);
  expect(meCalls()).toBe(1);
  expect(screen.getByRole("textbox", { name: "키워드" })).toHaveValue("연봉");
});

test("계정을 확인하면 다른 탭에 알림", async () => {
  const tab = new BroadcastChannel("meeting:account");
  const heard = new Promise<MessageEvent>((resolve) => { tab.onmessage = resolve; });
  open("/", [viewer]);
  expect((await heard).data).toBe(viewer.email);
  tab.close();
});

test.each([["연결 실패", 0], ["서버 오류", 500]])("권한을 다시 확인하다 %s가 나면 화면을 가림", async (_, status) => {
  open("/", [viewer, status, none], () => fail(403));
  await heading("발언 조회");
  await callApi();
  const retry = await screen.findByRole("button", { name: "다시 시도" });
  expect(screen.getByRole("alert")).not.toBeEmptyDOMElement();
  expect(screen.queryByRole("heading", { name: "발언 조회" })).not.toBeInTheDocument();
  expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  await userEvent.click(retry);
  expect(await screen.findByText("권한이 없습니다. 관리자에게 문의하세요.")).toBeVisible();
});

test("서버 연결 실패", async () => {
  open("/", [0, viewer]);
  const retry = await screen.findByRole("button", { name: "다시 시도" });
  expect(screen.queryByRole("link", { name: "Slack으로 로그인" })).not.toBeInTheDocument();
  await userEvent.click(retry);
  expect(await heading("발언 조회")).toBeVisible();
});

test("로그아웃하면 로그인 화면", async () => {
  open("/", [viewer], () => Response.json({ ok: true }));
  await userEvent.click(await screen.findByRole("button", { name: "로그아웃" }));
  expect(await loginLink()).toBeVisible();
});

test("로그아웃 실패 안내", async () => {
  open("/", [viewer], () => fail(500));
  await userEvent.click(await screen.findByRole("button", { name: "로그아웃" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("서버에서 오류가 발생했습니다.");
  expect(screen.getByRole("button", { name: "로그아웃" })).toBeEnabled();
});

test("개발용 로그인에서는 로그아웃 버튼이 없음", async () => {
  open("/", [{ ...viewer, can_logout: false }]);
  await heading("발언 조회");
  expect(screen.queryByRole("button", { name: "로그아웃" })).not.toBeInTheDocument();
});
