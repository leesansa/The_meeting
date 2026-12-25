import { useRef, useState } from "react";
import { api, useLoad, type ApiError, type MessageRow, type SearchRequest } from "../api";
import Filters, { type SearchOptions } from "./Filters";
import MessageList from "./MessageList";
import { defaultPeriod } from "./text";

type View =
  | { state: "idle" | "searching" }
  | { state: "error"; message: string; request?: SearchRequest }
  | { state: "done"; id: number; request: SearchRequest; rows: MessageRow[]; limit: number };

/** 하나만 있으면 그 하루, 둘 다 비었으면 기본 기간으로 찾는다. */
function fillPeriod({ start, end }: SearchRequest) {
  return start || end ? { start: start || end, end: end || start } : defaultPeriod(new Date());
}

function statusText(view: View): string {
  if (view.state === "idle") return "조건을 고르고 검색을 누르세요.";
  if (view.state === "searching") return "검색 중입니다.";
  if (view.state === "done") return view.rows.length ? `${view.rows.length}건` : "조건에 맞는 메시지가 없습니다.";
  return "";
}

function CsvButton({ request }: { request: SearchRequest }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  function download() {
    setBusy(true);
    setError(undefined);
    api.download("/api/messages/export", request, "messages.csv")
      .catch((e: ApiError) => setError(e.message))
      .finally(() => setBusy(false));
  }

  return (
    <>
      <button className="btn-plain" onClick={download} disabled={busy}>{busy ? "CSV 받는 중" : "CSV 받기"}</button>
      {error && <p className="notice notice-error" role="alert">CSV를 받지 못했습니다. {error}</p>}
    </>
  );
}

export default function SearchPage() {
  const options = useLoad(() => api.get<SearchOptions>("/api/search-options"), []);
  const [form, setForm] = useState<SearchRequest>(() => ({
    person_id: null, ...defaultPeriod(new Date()), platforms: [], channel_ids: [], keyword: "",
  }));
  const [view, setView] = useState<View>({ state: "idle" });
  const latest = useRef(0);

  function search(request: SearchRequest) {
    const id = ++latest.current;
    const show = (next: View) => { if (id === latest.current) setView(next); };
    show({ state: "searching" });
    api.send<{ rows: MessageRow[]; limit: number }>("POST", "/api/messages/search", request).then(
      (found) => show({ state: "done", id, request, ...found }),
      (e: ApiError) => show({ state: "error", message: e.message, request }),
    );
  }

  function reject(message: string) {
    latest.current++;
    setView({ state: "error", message });
  }

  function submit(unfinishedDate: boolean) {
    if (unfinishedDate) return reject("날짜를 끝까지 입력하세요.");
    const request = { ...form, ...fillPeriod(form) };
    setForm(request);
    if (request.start > request.end) return reject("시작일이 종료일보다 늦습니다.");
    search(request);
  }

  const failed = view.state === "error" ? view.request : undefined;
  return (
    <>
      <h1>발언 조회</h1>
      {options.error && (
        <div className="notice notice-error" role="alert">
          <p>사람과 채널 목록을 불러오지 못했습니다. {options.error.message}</p>
          <button className="btn-text" onClick={options.reload} disabled={options.loading}>다시 시도</button>
        </div>
      )}
      <Filters
        options={options.data}
        form={form}
        onChange={setForm}
        onSearch={submit}
        searching={view.state === "searching"}
      />
      <div className="result-bar">
        <p role="status">{statusText(view)}</p>
        {view.state === "done" && view.rows.length > 0 && <CsvButton key={view.id} request={view.request} />}
      </div>
      {view.state === "error" && (
        <div className="notice notice-error" role="alert">
          <p>{view.message}</p>
          {failed && <button className="btn-text" onClick={() => search(failed)}>다시 시도</button>}
        </div>
      )}
      {view.state === "done" && view.rows.length >= view.limit && (
        <p className="notice notice-warn">{`최신 ${view.limit}건만 보입니다. 기간이나 조건을 좁혀 보세요.`}</p>
      )}
      {view.state === "done" && <MessageList key={view.id} rows={view.rows} keyword={view.request.keyword} />}
    </>
  );
}
