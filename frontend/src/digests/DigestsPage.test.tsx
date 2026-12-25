import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Digest } from "../api";
import DigestsPage from "./DigestsPage";

const digest = (id: number, more: Partial<Digest> = {}): Digest => ({
  id, week_start: "2026-12-14", period_end: "2026-12-21T00:00:00+09:00", model: "m",
  notion_url: null, content_md: `# 주간 회의 자료 ${id}\n\n본문 ${id}\n`, ...more,
});

/** 응답을 차례로 돌려준다. */
function open(...replies: (() => Response)[]) {
  const fetch = vi.fn(async (_url: string) => replies.shift()!());
  vi.stubGlobal("fetch", fetch);
  render(<DigestsPage />);
  return fetch;
}
const show = (...rows: Digest[]) => open(() => Response.json(rows));
const weeks = () => within(screen.getByRole("navigation", { name: "주차" })).getAllByRole("button");

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

test("최신 자료를 먼저 표시", async () => {
  const fetch = show(digest(2), digest(1, { week_start: "2026-12-07" }));
  expect(screen.getByRole("status")).toHaveTextContent("불러오는 중입니다.");
  expect(await screen.findByText("본문 2")).toBeVisible();
  expect(screen.queryByText("본문 1")).not.toBeInTheDocument();
  expect(weeks().map((b) => [b.textContent, b.getAttribute("aria-current")]))
    .toEqual([["2026년 12월 14일 주", "true"], ["2026년 12월 7일 주", null]]);
  expect(fetch).toHaveBeenCalledWith("/api/digests", expect.anything());
});

test("연말연시 주차를 연도로 구분", async () => {
  show(digest(2, { week_start: "2027-01-04" }), digest(1, { week_start: "2026-12-28" }));
  await screen.findByText("본문 2");
  expect(weeks().map((b) => b.textContent)).toEqual(["2027년 1월 4일 주", "2026년 12월 28일 주"]);
});

test("주차 선택", async () => {
  const fetch = show(digest(2), digest(1, { week_start: "2026-12-07" }));
  await screen.findByText("본문 2");
  document.documentElement.scrollTop = 500;
  const focus = vi.spyOn(HTMLElement.prototype, "focus");
  await userEvent.click(screen.getByRole("button", { name: "2026년 12월 7일 주" }));
  expect(screen.getByText("본문 1")).toBeVisible();
  expect(screen.queryByText("본문 2")).not.toBeInTheDocument();
  expect(weeks().map((b) => b.getAttribute("aria-current"))).toEqual([null, "true"]);
  expect(document.documentElement.scrollTop).toBe(0);
  // 나머지 주차 버튼을 지나지 않고 바로 새 본문을 읽을 수 있어야 한다.
  expect(screen.getByRole("article")).toHaveFocus();
  expect(focus).toHaveBeenLastCalledWith({ preventScroll: true });
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("브라우저 시간대와 무관한 날짜와 시각", async () => {
  vi.stubEnv("TZ", "America/New_York");
  expect(new Date("2026-12-14").getDate()).toBe(13);
  show(digest(1, { period_end: "2026-12-21T00:30:00+09:00" }));
  expect(await screen.findByRole("button", { name: "2026년 12월 14일 주" })).toBeVisible();
  expect(screen.getByText("2026-12-21 00:30")).toHaveAttribute("datetime", "2026-12-21T00:30:00+09:00");
});

test("제목 단계", async () => {
  show(digest(1, { content_md: "# 주간 회의 자료\n\n## 1. 주요 논의\n\n### 결제\n\n#### 일정\n\n##### 배포\n\n###### 담당\n" }));
  await screen.findByText("결제");
  expect(screen.getAllByRole("heading").map((h) => `${h.tagName} ${h.textContent}`))
    .toEqual(["H1 주간 자료", "H2 주간 회의 자료", "H3 1. 주요 논의", "H4 결제", "H5 일정", "H6 배포", "H6 담당"]);
});

test("본문으로 건너뛰기", async () => {
  show(digest(2, { notion_url: "https://www.notion.so/abc" }), digest(1, { week_start: "2026-12-07" }));
  await screen.findByText("본문 2");
  const before = [location.href, history.length];
  await userEvent.tab();
  expect(screen.getByRole("button", { name: "본문으로 건너뛰기" })).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(screen.getByRole("article")).toHaveFocus();
  expect([location.href, history.length]).toEqual(before);
  await userEvent.tab();
  expect(screen.getByRole("link", { name: /Notion에서 열기/ })).toHaveFocus();
});

test("할 일 표", async () => {
  show(digest(1, { content_md: "## 4. 담당자별 할 일\n| 담당자 | 할 일 | 출처 |\n|---|---|---|\n| 김민수 | 배포 \\| 확인 | [원문](https://example.com/p) |\n" }));
  const table = await screen.findByRole("table");
  expect(within(table).getAllByRole("cell").map((c) => c.textContent)).toEqual(["김민수", "배포 | 확인", "원문"]);
  expect(table.parentElement).toHaveClass("table-wrap");
});

test("HTML과 이미지 차단", async () => {
  show(digest(1, { content_md: "앞 <img src=x> ![x](http://x) 뒤\n\n<script>alert(1)</script>\n" }));
  expect(await screen.findByText(/앞 .* 뒤/)).toBeVisible();
  expect(document.querySelector("img, script")).toBeNull();
});

test("http와 https 링크만 새 탭으로 엶", async () => {
  show(digest(1, { content_md: "[가](https://a.example) [나](http://b.example) [다](javascript:alert(1)) [라](mailto:a@b.example) [마](/admin) c@d.example" }));
  await screen.findByRole("link", { name: "가" });
  const links = screen.getAllByRole("link");
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["https://a.example", "http://b.example"]);
  for (const a of links) {
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noreferrer");
  }
  expect(screen.getByText(/다 라 마 c@d\.example/)).toBeVisible();
});

test("범위를 나타내는 물결표는 취소선이 아님", async () => {
  show(digest(1, { content_md: "- 회의는 10~12시, 배포는 14~16시\n" }));
  expect(await screen.findByText("회의는 10~12시, 배포는 14~16시")).toBeVisible();
});

test("Notion 링크", async () => {
  show(digest(2, { notion_url: "https://www.notion.so/abc" }), digest(1, { week_start: "2026-12-07" }));
  const link = await screen.findByRole("link", { name: /Notion에서 열기/ });
  expect(link).toHaveAttribute("href", "https://www.notion.so/abc");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noreferrer");
  await userEvent.click(screen.getByRole("button", { name: "2026년 12월 7일 주" }));
  expect(screen.queryByRole("link", { name: /Notion에서 열기/ })).not.toBeInTheDocument();
});

test("자료 없음", async () => {
  show();
  expect(await screen.findByText("아직 만들어진 주간 자료가 없습니다.")).toBeVisible();
  expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
});

test("불러오기 실패 뒤 다시 시도", async () => {
  open(() => Response.json({ detail: "x" }, { status: 500 }), () => Response.json([digest(1)]));
  expect(await screen.findByRole("alert")).toHaveTextContent("서버에서 오류가 발생했습니다.");
  await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
  expect(await screen.findByText("본문 1")).toBeVisible();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
