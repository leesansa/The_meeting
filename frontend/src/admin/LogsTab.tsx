import { api, PLATFORM_LABELS, ROLE_LABELS, useLoad, type AccessLog, type Platform, type Role } from "../api";
import { LoadState } from "../LoadState";
import type { SearchOptions } from "../search/Filters";
import { dateTime } from "../search/text";

const ACTIONS: Record<string, string> = {
  search: "발언 조회", export_csv: "CSV 받기", view_digests: "주간 자료 보기", set_role: "권한 변경", link_identity: "계정 연결 변경",
};

// MySQL이 JSON 키의 순서를 바꾸므로 보여줄 순서를 여기서 정한다.
const PARAMS: Record<string, string> = {
  identity_id: "계정", target_person_id: "대상", from: "이전", to: "이후", person_id: "사람",
  start: "시작일", end: "종료일", platforms: "플랫폼", channel_ids: "채널", role: "권한", keyword: "키워드",
};

/** 알고 있는 모양이면 읽을 수 있는 글자, 아니면 undefined. */
function valueText(key: string, value: unknown, options?: SearchOptions): string | undefined {
  switch (key) {
    case "person_id": case "target_person_id": case "from": case "to":
      if (typeof value !== "number") return;
      return options?.people.find((p) => p.id === value)?.name ?? `#${value}`;
    case "channel_ids":
      if (!Array.isArray(value) || !value.every((id) => typeof id === "number")) return;
      return value.map((id) => {
        const channel = options?.channels.find((c) => c.id === id);
        return channel ? `${PLATFORM_LABELS[channel.platform]} #${channel.name}` : `#${id}`;
      }).join(", ");
    case "platforms":
      if (!Array.isArray(value) || !value.every((p) => typeof p === "string" && Object.hasOwn(PLATFORM_LABELS, p))) return;
      return value.map((p: Platform) => PLATFORM_LABELS[p]).join(", ");
    case "role":
      return typeof value === "string" && Object.hasOwn(ROLE_LABELS, value) ? ROLE_LABELS[value as Role] : undefined;
    case "start": case "end": case "keyword":
      return typeof value === "string" ? value : undefined;
  }
}

function paramsText({ action, params }: AccessLog, options?: SearchOptions): string {
  if (!params) return "";
  const known = Object.keys(PARAMS).filter((key) => Object.hasOwn(params, key));
  const unknown = Object.keys(params).filter((key) => !Object.hasOwn(PARAMS, key));
  const texts = known.map((key) => {
    const value = params[key];
    if (action === "link_identity" && (key === "from" || key === "to") && value === null) return `${PARAMS[key]}: (연결 안 함)`;
    if (value === null || value === "" || (Array.isArray(value) && !value.length)) return "";
    if (key === "identity_id" && typeof value === "number") return `계정 #${value}`;
    const text = valueText(key, value, options);
    return text === undefined ? `${key}: ${JSON.stringify(value)}` : `${PARAMS[key]}: ${text}`;
  });
  return [...texts, ...unknown.map((key) => `${key}: ${JSON.stringify(params[key])}`)].filter(Boolean).join(" · ");
}

export default function LogsTab() {
  const logs = useLoad(() => api.get<AccessLog[]>("/api/admin/logs"), []);
  const options = useLoad(() => api.get<SearchOptions>("/api/search-options"), []);

  return (
    <>
      <LoadState of={logs} what="조회 기록을" />
      {logs.data?.length === 0 && <p>아직 조회 기록이 없습니다.</p>}
      {!!logs.data?.length && (
        <>
          <p className="muted">최근 100건까지 보입니다.</p>
          {options.error && (
            <div className="notice notice-warn" role="alert">
              <p>사람과 채널 이름을 불러오지 못해 번호로 표시합니다. {options.error.message}</p>
              <button className="btn-text" onClick={options.reload} disabled={options.loading}>다시 시도</button>
            </div>
          )}
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>시각 (한국 시간)</th><th>사람</th><th>작업</th><th>조건</th></tr></thead>
              <tbody>
                {logs.data.map((log) => (
                  <tr key={log.id}>
                    <td><time dateTime={log.created_at}>{dateTime(log.created_at)}</time></td>
                    <td>{log.name}</td>
                    <td>{ACTIONS[log.action] ?? log.action}</td>
                    <td className="long-text">{paramsText(log, options.data)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
