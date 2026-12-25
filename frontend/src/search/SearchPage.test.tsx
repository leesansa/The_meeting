import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { MessageRow } from "../api";
import SearchPage from "./SearchPage";

const options = {
  people: [{ id: 7, name: "김민수", email: "minsu@example.com" }],
  channels: [
    { id: 1, platform: "slack", name: "dev" },
    { id: 2, platform: "discord", name: "general" },
  ],
};
const row = (id: number, more: Partial<MessageRow> = {}): MessageRow => ({
  id, created_at: "2026-12-18T14:02:00+09:00", platform: "slack", channel_name: "dev",
  author_name: "김민수", body: `본문 ${id}`, permalink: "https://example.com/p", ...more,
});
const found = (...rows: MessageRow[]) => Response.json({ rows, limit: 500 });
const fail = () => Response.json({ detail: "x" }, { status: 500 });

type Reply = () => Response | Promise<Response>;

/** 주소마다 응답을 차례로 돌려주고, 마지막 응답은 반복한다. */
function open(replies: Record<string, Reply[]> = {}) {
  const queues: Record<string, Reply[]> = { "/api/search-options": [() => Response.json(options)], ...replies };
  const fetch = vi.fn(async (url: string, _init: RequestInit) => {
    const queue = queues[url];
    return (queue.length > 1 ? queue.shift()! : queue[0])();
  });
  vi.stubGlobal("fetch", fetch);
  render(<SearchPage />);
  return {
    urls: () => fetch.mock.calls.map(([url]) => url),
    bodies: (url: string) => fetch.mock.calls.filter(([u]) => u === url).map(([, init]) => JSON.parse(init.body as string)),
  };
}

const SEARCH = "/api/messages/search";
const EXPORT = "/api/messages/export";
const keyword = () => screen.getByRole("textbox", { name: "키워드" });
const searchButton = () => screen.getByRole("button", { name: /^검색/ });
const search = () => userEvent.click(searchButton());
const ready = () => screen.findByRole("option", { name: "김민수 (minsu@example.com)" });
/** 여는 버튼(summary)은 jsdom에서 역할이 없어 라벨로 찾는다. */
const picker = (name: string) => screen.getByLabelText(new RegExp(`^${name}`), { selector: "summary" });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-20T16:00:00Z") });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

test("검색 전에는 요청하지 않음", async () => {
  const { urls } = open();
  await ready();
  expect(urls()).toEqual(["/api/search-options"]);
  expect(screen.getByLabelText("시작일")).toHaveValue("2026-12-15");
  expect(screen.getByLabelText("종료일")).toHaveValue("2026-12-21");
  expect(screen.queryByRole("button", { name: /CSV/ })).not.toBeInTheDocument();
});

test("고른 조건을 모두 보내고 결과를 보여줌", async () => {
  const { bodies } = open({ [SEARCH]: [() => found(
    row(2, { body: "결제 배포는\n수요일" }),
    row(1, { created_at: "2026-12-17T09:00:00+09:00", platform: "discord", channel_name: "general", permalink: "javascript:alert(1)" }),
  )] });
  await ready();
  await search();
  expect(await screen.findByText("2건")).toBeVisible();
  await userEvent.type(keyword(), "배포");
  await userEvent.selectOptions(screen.getByLabelText("사람"), "7");
  await userEvent.click(picker("플랫폼"));
  await userEvent.click(screen.getByRole("checkbox", { name: "Slack" }));
  await userEvent.click(picker("채널"));
  await userEvent.click(screen.getByRole("checkbox", { name: "Slack #dev" }));
  await userEvent.type(keyword(), "{Enter}");
  expect(await screen.findByText("배포", { selector: "mark" })).toBeVisible();

  const period = { start: "2026-12-15", end: "2026-12-21" };
  expect(bodies(SEARCH)).toEqual([
    { person_id: null, ...period, platforms: [], channel_ids: [], keyword: "" },
    { person_id: 7, ...period, platforms: ["slack"], channel_ids: [1], keyword: "배포" },
  ]);
  expect(screen.getByRole("status")).toHaveTextContent("2건");
  expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["2026년 12월 18일 금", "2026년 12월 17일 목"]);
  const [first, second] = screen.getAllByRole("article");
  expect(first).toHaveTextContent("14:02김민수Slack #dev");
  expect(within(first).getByRole("link")).toHaveAttribute("href", "https://example.com/p");
  expect(within(first).getByRole("link")).toHaveAttribute("rel", "noreferrer");
  expect(second).toHaveTextContent("Discord #general");
  expect(within(second).queryByRole("link")).not.toBeInTheDocument();
});

test("늦게 온 이전 결과 무시", async () => {
  const answers: ((r: Response) => void)[] = [];
  const later = () => new Promise<Response>((resolve) => { answers.push(resolve); });
  open({ [SEARCH]: [later] });
  await ready();
  await search();
  expect(searchButton()).toHaveTextContent("검색 중");
  await search();
  await act(async () => answers[1](found(row(2))));
  expect(await screen.findByText("본문 2")).toBeVisible();
  await act(async () => answers[0](found(row(1))));
  expect(screen.getByText("본문 2")).toBeVisible();
  expect(screen.queryByText("본문 1")).not.toBeInTheDocument();
  expect(searchButton()).toHaveTextContent(/^검색$/);
});

test("CSV는 검색한 조건으로", async () => {
  let file = "";
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { file = this.download; });
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:x");
  vi.spyOn(URL, "revokeObjectURL").mockReturnValue();
  const { bodies } = open({ [SEARCH]: [() => found(row(1))], [EXPORT]: [() => new Response("csv")] });
  await ready();
  await userEvent.type(keyword(), "배포");
  await search();
  await screen.findByText("1건");
  await userEvent.type(keyword(), " 일정");
  await userEvent.click(screen.getByRole("button", { name: "CSV 받기" }));
  expect(await screen.findByRole("button", { name: "CSV 받기" })).toBeEnabled();
  expect(bodies(EXPORT)).toEqual(bodies(SEARCH));
  expect(bodies(EXPORT)[0].keyword).toBe("배포");
  expect(file).toBe("messages.csv");
});

test("CSV 실패는 결과를 지우지 않음", async () => {
  open({ [SEARCH]: [() => found(row(1))], [EXPORT]: [fail] });
  await ready();
  await search();
  await userEvent.click(await screen.findByRole("button", { name: "CSV 받기" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("CSV를 받지 못했습니다.");
  expect(screen.getByText("본문 1")).toBeVisible();
  expect(screen.getByRole("button", { name: "CSV 받기" })).toBeEnabled();
});

test("500건 안내", async () => {
  open({ [SEARCH]: [() => Response.json({ rows: [row(1), row(2)], limit: 2 }), () => found(row(1))] });
  await ready();
  await search();
  expect(await screen.findByText("최신 2건만 보입니다. 기간이나 조건을 좁혀 보세요.")).toBeVisible();
  await search();
  await screen.findByText("1건");
  expect(screen.queryByText(/건만 보입니다/)).not.toBeInTheDocument();
});

test("결과 없음", async () => {
  open({ [SEARCH]: [() => found()] });
  await ready();
  await search();
  expect(await screen.findByText("조건에 맞는 메시지가 없습니다.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "CSV 받기" })).not.toBeInTheDocument();
});

test("오류 뒤 입력 유지", async () => {
  const { bodies } = open({ [SEARCH]: [() => found(row(1)), fail, () => found(row(2))] });
  await ready();
  await search();
  await screen.findByText("본문 1");
  await userEvent.type(keyword(), "배포");
  await search();
  expect(await screen.findByRole("alert")).toHaveTextContent("서버에서 오류가 발생했습니다.");
  expect(keyword()).toHaveValue("배포");
  expect(screen.queryByText("본문 1")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "CSV 받기" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
  expect(await screen.findByText("본문 2")).toBeVisible();
  expect(bodies(SEARCH)[2]).toEqual(bodies(SEARCH)[1]);
});

test("시작일이 종료일보다 늦음", async () => {
  const { bodies } = open();
  await ready();
  fireEvent.change(screen.getByLabelText("시작일"), { target: { value: "2026-12-22" } });
  await search();
  expect(screen.getByRole("alert")).toHaveTextContent("시작일이 종료일보다 늦습니다.");
  expect(bodies(SEARCH)).toEqual([]);
});

test.each([
  ["시작일을 비우면 종료일 하루", ["시작일"], "2026-12-21", "2026-12-21"],
  ["종료일을 비우면 시작일 하루", ["종료일"], "2026-12-15", "2026-12-15"],
  ["둘 다 비우면 기본 기간", ["시작일", "종료일"], "2026-12-15", "2026-12-21"],
])("%s: 검색, 입력칸, CSV가 같은 기간", async (_, empty, start, end) => {
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockReturnValue();
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:x");
  vi.spyOn(URL, "revokeObjectURL").mockReturnValue();
  const { bodies } = open({ [SEARCH]: [() => found(row(1))], [EXPORT]: [() => new Response("csv")] });
  await ready();
  for (const name of empty) fireEvent.change(screen.getByLabelText(name), { target: { value: "" } });
  await search();
  await userEvent.click(await screen.findByRole("button", { name: "CSV 받기" }));
  expect(await screen.findByRole("button", { name: "CSV 받기" })).toBeEnabled();
  expect(bodies(SEARCH)).toEqual([expect.objectContaining({ start, end })]);
  expect(bodies(EXPORT)).toEqual(bodies(SEARCH));
  expect(screen.getByLabelText("시작일")).toHaveValue(start);
  expect(screen.getByLabelText("종료일")).toHaveValue(end);
});

test.each(["시작일", "종료일"])("%s을 일부만 입력하면 요청하지 않고 입력을 그대로 둠", async (name) => {
  const { bodies } = open();
  await ready();
  const input = screen.getByLabelText(name);
  fireEvent.change(input, { target: { value: "" } });
  // jsdom에는 날짜 칸을 일부만 입력한 상태가 없다.
  Object.defineProperty(input, "validity", { value: { badInput: true } });
  await search();
  expect(screen.getByRole("alert")).toHaveTextContent("날짜를 끝까지 입력하세요.");
  expect(bodies(SEARCH)).toEqual([]);
  expect(input).toHaveValue("");
});

test("키워드는 200자까지", async () => {
  open();
  await ready();
  expect(keyword()).toHaveAttribute("maxlength", "200");
});

test("선택 목록을 못 읽으면 다시 시도", async () => {
  open({ "/api/search-options": [fail, () => Response.json(options)] });
  expect(await screen.findByRole("alert")).toHaveTextContent("사람과 채널 목록을 불러오지 못했습니다.");
  await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
  expect(await ready()).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("채널을 찾고, 고르고, 닫기", async () => {
  const { bodies } = open();
  await ready();
  const channel = picker("채널");
  expect(channel).toHaveTextContent("전체");
  await userEvent.click(channel);
  await userEvent.type(screen.getByRole("textbox", { name: "채널 찾기" }), "SLACK{Enter}");
  // 찾기에서 누른 Enter가 검색을 시작하면 안 된다.
  expect(bodies(SEARCH)).toEqual([]);
  expect(screen.queryByRole("checkbox", { name: "Discord #general" })).not.toBeInTheDocument();
  screen.getByRole("checkbox", { name: "Slack #dev" }).focus();
  await userEvent.keyboard(" ");
  expect(channel).toHaveTextContent("1개 선택");

  await userEvent.keyboard("{Escape}");
  expect(channel.parentElement).not.toHaveAttribute("open");
  expect(channel).toHaveFocus();

  await userEvent.click(channel);
  expect(channel.parentElement).toHaveAttribute("open");
  await userEvent.click(document.body);
  expect(channel.parentElement).not.toHaveAttribute("open");
});

test("잘린 본문에만 더 보기", async () => {
  // jsdom은 배치를 계산하지 않아 높이를 직접 정한다.
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(function (this: Element) {
    return this.textContent === "본문 1" ? 300 : 100;
  });
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(100);
  open({ [SEARCH]: [() => found(row(1), row(2))] });
  await ready();
  await search();
  const more = await screen.findByRole("button", { name: "더 보기" });
  expect(more.closest("article")).toHaveTextContent("본문 1");
  expect(screen.getByText("본문 1")).toHaveClass("clamped");
  await userEvent.click(more);
  expect(screen.getByText("본문 1")).not.toHaveClass("clamped");
  act(() => { window.dispatchEvent(new Event("resize")); });
  await userEvent.click(screen.getByRole("button", { name: "접기" }));
  expect(screen.getByText("본문 1")).toHaveClass("clamped");
  expect(screen.getByRole("button", { name: "더 보기" })).toHaveFocus();
});

test("펼친 뒤 창을 넓혀 잘리지 않게 되면 접을 때 버튼을 없앰", async () => {
  let height = 300;
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(() => height);
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(100);
  open({ [SEARCH]: [() => found(row(1))] });
  await ready();
  await search();
  await userEvent.click(await screen.findByRole("button", { name: "더 보기" }));
  height = 100;
  act(() => { window.dispatchEvent(new Event("resize")); });
  screen.getByRole("button", { name: "접기" }).focus();
  await userEvent.keyboard("{Enter}");
  expect(screen.queryByRole("button", { name: /더 보기|접기/ })).not.toBeInTheDocument();
  // 버튼이 사라져도 다음 Tab이 읽던 메시지에서 이어져야 한다.
  expect(screen.getByRole("article")).toHaveFocus();
});

test("창 크기 때문에 더 보기가 사라지면 포커스를 그 메시지로 옮김", async () => {
  let height = 300;
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(() => height);
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(100);
  const focus = vi.spyOn(HTMLElement.prototype, "focus");
  open({ [SEARCH]: [() => found(row(1), row(2))] });
  await ready();
  await search();
  const resize = (next: number) => {
    height = next;
    act(() => { window.dispatchEvent(new Event("resize")); });
  };
  (await screen.findAllByRole("button", { name: "더 보기" }))[1].focus();
  resize(100);
  expect(screen.queryByRole("button", { name: "더 보기" })).not.toBeInTheDocument();
  expect(screen.getAllByRole("article")[1]).toHaveFocus();
  expect(focus).toHaveBeenLastCalledWith({ preventScroll: true });

  resize(300);
  keyword().focus();
  resize(100);
  expect(keyword()).toHaveFocus();
});
