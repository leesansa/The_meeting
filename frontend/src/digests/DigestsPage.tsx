import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, useLoad, type Digest } from "../api";
import { dateTime } from "../search/text";

const components: Components = {
  // 화면 제목이 h1이라서 본문의 제목을 한 단계씩 내린다.
  h1: ({ children }) => <h2>{children}</h2>,
  h2: ({ children }) => <h3>{children}</h3>,
  h3: ({ children }) => <h4>{children}</h4>,
  h4: ({ children }) => <h5>{children}</h5>,
  h5: ({ children }) => <h6>{children}</h6>,
  a: ({ href, children }) => (
    /^https?:\/\//i.test(href ?? "") ? <a href={href} target="_blank" rel="noreferrer">{children}</a> : <>{children}</>
  ),
  table: ({ children }) => <div className="table-wrap"><table className="table">{children}</table></div>,
};

function weekLabel(weekStart: string): string {
  const [year, month, day] = weekStart.split("-").map(Number);
  return `${year}년 ${month}월 ${day}일 주`;
}

export default function DigestsPage() {
  const { data: digests, error, loading, reload } = useLoad(() => api.get<Digest[]>("/api/digests"), []);
  const [selectedId, setSelectedId] = useState<number>();
  const article = useRef<HTMLElement>(null);
  const shown = digests?.find((d) => d.id === selectedId) ?? digests?.[0];

  function select(id: number) {
    // 본문을 key로 새로 만들므로, 그린 뒤에 새 본문으로 포커스를 옮긴다.
    flushSync(() => setSelectedId(id));
    article.current?.focus({ preventScroll: true });
    // 긴 본문을 읽다가 주차를 바꾸면 새 본문의 처음부터 보여준다.
    document.documentElement.scrollTop = 0;
  }

  return (
    <>
      <h1>주간 자료</h1>
      {error && (
        <div className="notice notice-error" role="alert">
          <p>주간 자료를 불러오지 못했습니다. {error.message}</p>
          <button className="btn-text" onClick={reload} disabled={loading}>다시 시도</button>
        </div>
      )}
      {!digests && !error && <p className="muted" role="status">불러오는 중입니다.</p>}
      {digests && !shown && <p>아직 만들어진 주간 자료가 없습니다.</p>}
      {digests && shown && (
        <div className="digests">
          {/* 링크로 만들면 주소에 #이 붙고 방문 기록이 남는다. */}
          <button className="btn-plain skip" onClick={() => article.current?.focus()}>본문으로 건너뛰기</button>
          <nav className="weeks" aria-label="주차">
            {digests.map((d) => (
              <button key={d.id} aria-current={d.id === shown.id ? "true" : undefined} onClick={() => select(d.id)}>
                {weekLabel(d.week_start)}
              </button>
            ))}
          </nav>
          <article key={shown.id} ref={article} tabIndex={-1}>
            <div className="digest-info">
              <p className="muted"><time dateTime={shown.period_end}>{dateTime(shown.period_end)}</time>까지의 대화 (한국 시간)</p>
              {shown.notion_url && (
                <a href={shown.notion_url} target="_blank" rel="noreferrer" aria-label="Notion에서 열기 (새 창)">Notion에서 열기 ↗</a>
              )}
            </div>
            <div className="digest-body">
              {/* 물결표 하나를 취소선으로 읽으면 "10~12시, 14~16시" 같은 범위가 지워진 글로 보인다. */}
              <ReactMarkdown remarkPlugins={[[remarkGfm, { singleTilde: false }]]} disallowedElements={["img"]} components={components}>
                {shown.content_md}
              </ReactMarkdown>
            </div>
          </article>
        </div>
      )}
    </>
  );
}
