import type { JobRun } from "../api";
import { dateTime } from "../search/text";
import { LoadState } from "./notices";
import type { Loaded } from "./useChange";

const JOBS: Record<string, string> = { daily: "매일 수집", digest: "주간 자료" };
const STATUSES: Record<JobRun["status"], string> = {
  running: "실행 중", ok: "완료", warning: "주의", deferred: "미뤄짐", failed: "실패",
};
const COLORS: Partial<Record<JobRun["status"], string>> = { warning: "warn-text", failed: "error-text" };

export default function RunsTab({ runs }: { runs: Loaded<{ warnings: string[]; runs: JobRun[] }> }) {
  // 오류는 AdminPage가 맨 위에 보여준다.
  if (!runs.data) return runs.error ? null : <LoadState of={runs} what="자동 실행 기록을" />;
  if (!runs.data.runs.length) {
    return <p>아직 자동 실행 기록이 없습니다. 스케줄러를 띄우면 매일 작업과 주간 작업이 여기에 남습니다.</p>;
  }
  return (
    <>
      <p className="muted">최근 20건까지 보입니다.</p>
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>작업</th><th>시작 (한국 시간)</th><th>종료 (한국 시간)</th><th>상태</th><th>요약</th></tr></thead>
          <tbody>
            {runs.data.runs.map((r) => (
              <tr key={r.id}>
                <td>{JOBS[r.job] ?? r.job}</td>
                <td><time dateTime={r.started_at}>{dateTime(r.started_at)}</time></td>
                <td>{r.finished_at && <time dateTime={r.finished_at}>{dateTime(r.finished_at)}</time>}</td>
                <td className={COLORS[r.status]}>{STATUSES[r.status] ?? r.status}</td>
                <td className="long-text">{r.summary}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
