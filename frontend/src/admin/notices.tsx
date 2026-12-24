import type { Loaded, Notice } from "./useChange";

/** 처음 읽는 중이거나 읽지 못했을 때의 안내. what에는 조사까지 쓴다(예: "조회 기록을"). */
export function LoadState({ of, what }: { of: Loaded<unknown>; what: string }) {
  if (of.error) {
    return (
      <div className="notice notice-error" role="alert">
        <p>{what} 불러오지 못했습니다. {of.error.message}</p>
        <button className="btn-text" onClick={of.reload} disabled={of.loading}>다시 시도</button>
      </div>
    );
  }
  return of.data ? null : <p className="muted" role="status">불러오는 중입니다.</p>;
}

export function ChangeNotices({ notices }: { notices: Notice[] }) {
  if (!notices.length) return null;
  return (
    <div className="change-notices">
      {notices.map((n) => (
        <p key={n.key} className={`notice notice-${n.kind}`} role={n.kind === "info" ? "status" : "alert"}>{n.text}</p>
      ))}
    </div>
  );
}
