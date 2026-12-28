import { memo, useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { PLATFORM_LABELS, type MessageRow } from "../api";
import { clockTime, groupByDay, splitByKeyword } from "./text";

interface MessageProps {
  row: MessageRow;
  keyword: string;
  long: boolean;
  measure(): void;
}

const Message = memo(function Message({ row, keyword, long, measure }: MessageProps) {
  const [expanded, setExpanded] = useState(false);

  function toggle() {
    flushSync(() => setExpanded(!expanded));
    // 펼친 동안 창이 넓어졌으면 접어도 잘리지 않으므로 다시 잰다.
    if (expanded) measure();
  }

  return (
    <article className="message" tabIndex={-1}>
      <header>
        <time dateTime={row.created_at}>{clockTime(row.created_at)}</time>
        <strong>{row.author_name}</strong>
        <span className="muted">{PLATFORM_LABELS[row.platform]} #{row.channel_name}</span>
        {/^https?:\/\//i.test(row.permalink) && (
          <a href={row.permalink} target="_blank" rel="noreferrer" aria-label="원문 (새 창)">원문 ↗</a>
        )}
      </header>
      <p className={expanded ? "message-body" : "message-body clamped"} data-id={row.id}>
        {splitByKeyword(row.body, keyword).map((part, i) => (part.hit ? <mark key={i}>{part.text}</mark> : part.text))}
      </p>
      {long && <button className="btn-text" onClick={toggle}>{expanded ? "접기" : "더 보기"}</button>}
    </article>
  );
});

/** 결과가 바뀌면 key로 새로 만든다. 그래야 펼친 상태가 다음 결과로 넘어가지 않는다. */
export default memo(function MessageList({ rows, keyword }: { rows: MessageRow[]; keyword: string }) {
  const list = useRef<HTMLDivElement>(null);
  const groups = useMemo(() => groupByDay(rows), [rows]);
  const [longIds, setLongIds] = useState<ReadonlySet<number>>(new Set());

  // 줄마다 관찰자를 두지 않고, 잘렸는지를 목록 전체에서 한 번에 잰다.
  const findLong = useCallback(() => setLongIds((before) => {
    const bodies = [...list.current!.querySelectorAll<HTMLElement>(".message-body")];
    return new Set(bodies
      // 펼친 본문은 잘리지 않으므로 이전 판단을 유지해야 "접기"가 남는다.
      .filter((el) => (el.classList.contains("clamped") ? el.scrollHeight > el.clientHeight : before.has(Number(el.dataset.id))))
      .map((el) => Number(el.dataset.id)));
  }), []);

  const measure = useCallback(() => {
    const focused = document.activeElement;
    const article = list.current!.contains(focused) ? focused!.closest("article") : null;
    flushSync(findLong);
    // 버튼이 사라지면 키보드 위치가 문서 처음으로 돌아가므로 읽던 메시지로 옮긴다.
    if (!focused?.isConnected) article?.focus({ preventScroll: true });
  }, [findLong]);

  useLayoutEffect(() => {
    findLong();
    window.addEventListener("resize", measure);
    // 글꼴이 늦게 오면 줄 수가 달라진다. jsdom에는 document.fonts가 없다.
    document.fonts?.addEventListener("loadingdone", measure);
    return () => {
      window.removeEventListener("resize", measure);
      document.fonts?.removeEventListener("loadingdone", measure);
    };
  }, [findLong, measure]);

  return (
    <div className="messages" ref={list}>
      {groups.map((group) => (
        <section key={group.rows[0].id}>
          <h2>{group.day}</h2>
          {group.rows.map((row) => <Message key={row.id} row={row} keyword={keyword} long={longIds.has(row.id)} measure={measure} />)}
        </section>
      ))}
    </div>
  );
});
