import { api, PLATFORM_LABELS, type Channel, type Loaded, type Platform } from "../api";
import { LoadState } from "../LoadState";
import { dateTime } from "../search/text";
import { ChangeNotices } from "./notices";
import { useChange } from "./useChange";

interface Props {
  channels: Loaded<{ platforms: Platform[]; channels: Channel[] }>;
  active: boolean;
}

export default function ChannelsTab({ channels, active }: Props) {
  const { change, notices, locked } = useChange(channels);
  const { data, error } = channels;

  if (!active) return null;
  // 오류는 AdminPage가 맨 위에 보여준다.
  if (!data) return error ? null : <LoadState of={channels} what="수집 채널을" />;
  return (
    <>
      <ChangeNotices notices={notices} />
      {data.platforms.length > 0 && (
        <div className="actions">
          {data.platforms.map((p) => (
            <button
              key={p}
              className="btn-plain"
              disabled={locked("sync")}
              onClick={() => change(
                "sync",
                PLATFORM_LABELS[p],
                () => api.send("POST", `/api/admin/channels/sync/${p}`),
                "채널 목록을 가져왔습니다. 새 채널은 꺼진 상태입니다.",
              )}
            >
              {PLATFORM_LABELS[p]} 채널 목록 새로고침
            </button>
          ))}
        </div>
      )}
      {!data.channels.length && (
        <p>등록된 채널이 없습니다. {data.platforms.length ? "위 버튼으로 채널 목록을 가져오세요." : "토큰이 설정된 플랫폼도 없습니다."}</p>
      )}
      {data.channels.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>수집할 채널</th><th>마지막 수집 (한국 시간)</th><th>오류</th></tr></thead>
            <tbody>
              {data.channels.map((c) => (
                <tr key={c.id}>
                  <td>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={c.enabled}
                        disabled={locked(c.id)}
                        onChange={() => change(c.id, `${PLATFORM_LABELS[c.platform]} #${c.name}`, () => api.send(
                          "PATCH", `/api/admin/channels/${c.id}`, { expected: c.enabled, enabled: !c.enabled },
                        ))}
                      />
                      {`${PLATFORM_LABELS[c.platform]} #${c.name}`}
                    </label>
                  </td>
                  <td>{c.last_run_at ? <time dateTime={c.last_run_at}>{dateTime(c.last_run_at)}</time> : "아직 수집 안 함"}</td>
                  <td className="error-text">{c.last_error}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
