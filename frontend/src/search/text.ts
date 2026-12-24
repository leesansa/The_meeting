import type { MessageRow } from "../api";

const timeZone = "Asia/Seoul";
const isoDate = new Intl.DateTimeFormat("sv-SE", { timeZone });
const fullDate = new Intl.DateTimeFormat("ko-KR", { timeZone, year: "numeric", month: "long", day: "numeric" });
const weekday = new Intl.DateTimeFormat("ko-KR", { timeZone, weekday: "short" });
const clock = new Intl.DateTimeFormat("ko-KR", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

export const clockTime = (iso: string) => clock.format(new Date(iso));
export const dateTime = (iso: string) => `${isoDate.format(new Date(iso))} ${clockTime(iso)}`;

export function defaultPeriod(now: Date): { start: string; end: string } {
  return { start: isoDate.format(now.getTime() - 6 * 24 * 60 * 60 * 1000), end: isoDate.format(now) };
}

export function splitByKeyword(body: string, keyword: string): { text: string; hit: boolean }[] {
  // 서버(messages.py의 _BOOLEAN_OPERATORS)가 단어를 나누는 문자와 같아야 검색한 단어만 강조된다.
  const terms = keyword.split(/[+\-<>()~*"@\s]+/).filter(Boolean);
  if (!terms.length) return [{ text: body, hit: false }];
  const pattern = terms
    .sort((a, b) => b.length - a.length)
    .map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("|");
  // 괄호로 묶어 나누면 홀수 번째가 찾은 단어다.
  return body.split(new RegExp(`(${pattern})`, "giu"))
    .map((text, i) => ({ text, hit: i % 2 === 1 }))
    .filter((part) => part.text);
}

/** 이미 시간순인 결과를 한국 날짜가 바뀌는 곳에서 나눈다. */
export function groupByDay(rows: MessageRow[]): { day: string; rows: MessageRow[] }[] {
  const groups: { day: string; rows: MessageRow[] }[] = [];
  let last = "";
  for (const row of rows) {
    const at = new Date(row.created_at);
    const date = isoDate.format(at);
    if (date !== last) groups.push({ day: `${fullDate.format(at)} ${weekday.format(at)}`, rows: [] });
    groups[groups.length - 1].rows.push(row);
    last = date;
  }
  return groups;
}
