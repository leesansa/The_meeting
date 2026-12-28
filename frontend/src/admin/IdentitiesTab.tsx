import { api, PLATFORM_LABELS, useLoad, type Candidate, type Person } from "../api";
import { LoadState } from "../LoadState";
import { ChangeNotices } from "./notices";
import { useChange } from "./useChange";

export default function IdentitiesTab({ active }: { active: boolean }) {
  // 다른 탭에서는 읽지 않고, 돌아오면 옛 값 없이 새로 읽는다.
  const identities = useLoad(
    async () => (active ? api.get<{ people: Person[]; candidates: Candidate[] }>("/api/admin/identities") : undefined),
    [active],
  );
  const { change, notices, locked } = useChange(identities);
  const { data } = identities;

  if (!active) return null;
  return (
    <>
      <ChangeNotices notices={notices} />
      <p className="muted">
        Discord 계정과 사내 이메일로 연결되지 않은 계정입니다. 사람을 고르면 그 사람의 발언으로 합쳐집니다.{" "}
        잘못 연결했다면 '(연결 안 함)'으로 되돌리세요. 바꾼 기록은 조회 기록에 남습니다.
      </p>
      <LoadState of={identities} what="계정 목록을" />
      {data?.candidates.length === 0 && <p>연결할 계정이 없습니다.</p>}
      {!!data?.candidates.length && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>플랫폼</th><th>표시 이름</th><th>계정 ID</th><th>발언 수</th><th>연결할 사람</th></tr></thead>
            <tbody>
              {data.candidates.map((c) => {
                const name = c.display_name || c.external_id;
                const label = `${PLATFORM_LABELS[c.platform]} ${name} (${c.external_id})`;
                return (
                  <tr key={c.identity_id}>
                    <td>{PLATFORM_LABELS[c.platform]}</td>
                    <td>{name}</td>
                    <td>{c.external_id}</td>
                    <td>{c.message_count}</td>
                    <td>
                      <select
                        className="input"
                        aria-label={`${label} 연결할 사람`}
                        value={c.person_id ?? ""}
                        disabled={locked(c.identity_id)}
                        onChange={(e) => {
                          const person_id = e.target.value ? Number(e.target.value) : null;
                          change(c.identity_id, label, () => api.send(
                            "PATCH", `/api/admin/identities/${c.identity_id}`, { expected_person_id: c.person_id, person_id },
                          ));
                        }}
                      >
                        <option value="">(연결 안 함)</option>
                        {data.people.map((p) => <option key={p.id} value={p.id}>{`${p.name} (${p.email})`}</option>)}
                      </select>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
