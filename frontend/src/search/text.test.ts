import type { MessageRow } from "../api";
import { clockTime, defaultPeriod, groupByDay, splitByKeyword } from "./text";

const row = (id: number, created_at: string): MessageRow => ({
  id, created_at, platform: "slack", channel_name: "dev", author_name: "김민수", body: "본문", permalink: "",
});
const hits = (body: string, keyword: string) =>
  splitByKeyword(body, keyword).filter((p) => p.hit).map((p) => p.text);

test("한국 날짜로 오늘 포함 7일", () => {
  expect(defaultPeriod(new Date("2026-12-20T16:00:00Z"))).toEqual({ start: "2026-12-15", end: "2026-12-21" });
  expect(defaultPeriod(new Date("2027-01-02T14:59:59Z"))).toEqual({ start: "2026-12-27", end: "2027-01-02" });
});

test("정규식 문자를 글자 그대로 강조", () => {
  expect(splitByKeyword("배포(1차) 완료", "(1차)")).toEqual([
    { text: "배포(", hit: false }, { text: "1차", hit: true }, { text: ") 완료", hit: false }]);
  expect(hits("v1.2 v1x2 [a|b] C:\\log $5?", "1.2 [a|b] \\log $5?")).toEqual(["1.2", "[a|b]", "\\log", "$5?"]);
});

test("대소문자를 가리지 않고 여러 단어 강조", () => {
  expect(hits("API 배포", "api 배포")).toEqual(["API", "배포"]);
});

test("빈 키워드는 나누지 않음", () => {
  expect(splitByKeyword("본문", " ")).toEqual([{ text: "본문", hit: false }]);
  expect(splitByKeyword("본문", '+-<>()~*"@')).toEqual([{ text: "본문", hit: false }]);
});

test("서버의 연산자 문자마다 단어를 나눔", () => {
  expect(hits("abcdefghijk", 'a+b-c<d>e(f)g~h*i"j@k')).toEqual([..."abcdefghijk"]);
});

test("겹치는 단어는 긴 단어를 먼저 강조", () => {
  expect(hits("배포일정과 배포", "배포 배포일정")).toEqual(["배포일정", "배포"]);
});

test("날짜별로 묶고 순서를 유지", () => {
  const rows = [row(3, "2026-12-18T14:02:00+09:00"), row(2, "2026-12-18T00:00:00+09:00"), row(1, "2026-12-17T23:59:00+09:00")];
  expect(groupByDay(rows)).toEqual([
    { day: "12월 18일 금", rows: [rows[0], rows[1]] },
    { day: "12월 17일 목", rows: [rows[2]] },
  ]);
  expect(groupByDay([])).toEqual([]);
});

test("날짜 표시가 같아도 해가 다르면 따로 묶음", () => {
  expect(groupByDay([row(2, "2026-12-18T09:00:00+09:00"), row(1, "2020-12-18T09:00:00+09:00")])).toHaveLength(2);
});

test("브라우저 시간대와 무관하게 한국 시간", () => {
  vi.stubEnv("TZ", "America/New_York");
  try {
    // 시간대가 실제로 바뀌었는지 먼저 확인한다.
    expect(new Date(2026, 11, 18).getTimezoneOffset()).toBe(300);
    expect(defaultPeriod(new Date("2026-12-20T16:00:00Z"))).toEqual({ start: "2026-12-15", end: "2026-12-21" });
    expect(groupByDay([row(1, "2026-12-18T00:05:00+09:00")])[0].day).toBe("12월 18일 금");
    expect(clockTime("2026-12-18T00:05:00+09:00")).toBe("00:05");
    expect(clockTime("2026-12-18T14:02:00+09:00")).toBe("14:02");
  } finally {
    vi.unstubAllEnvs();
  }
});
