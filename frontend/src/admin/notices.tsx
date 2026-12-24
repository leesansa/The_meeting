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

export function ChangeNotice({ notice }: { notice?: Notice }) {
  if (!notice) return null;
  return (
    <p className={`notice notice-${notice.kind} change-notice`} role={notice.kind === "info" ? "status" : "alert"}>
      {notice.text}
    </p>
  );
}
