import { useEffect, useState } from "react";
import { api, FORBIDDEN, ROLE_LABELS, useLoad, type Person, type Role } from "../api";
import { LoadState } from "../LoadState";
import { ChangeNotices } from "./notices";
import { useChange } from "./useChange";

const ROLES = Object.keys(ROLE_LABELS) as Role[];

export default function RolesTab({ active }: { active: boolean }) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const wanted = input.trim();
  // 다른 탭에서는 읽지 않고, 돌아오면 옛 값 없이 새로 읽는다.
  const people = useLoad(
    async () => (active ? api.send<(Person & { role: Role })[]>("POST", "/api/admin/roles/search", { query }) : undefined),
    [query, active],
  );
  const { change, notices, locked } = useChange(people);

  useEffect(() => {
    const timer = setTimeout(() => setQuery(wanted), 300);
    return () => clearTimeout(timer);
  }, [wanted]);

  if (!active) return null;
  // 입력이 바뀌면 이전 검색어의 결과를 보여주지 않는다.
  const shown = wanted === query ? people : { ...people, data: undefined, error: undefined };
  return (
    <>
      <ChangeNotices notices={notices} />
      <label className="field role-query">
        이름 또는 이메일로 찾기
        <input className="input" autoComplete="off" value={input} onChange={(e) => setInput(e.target.value)} />
      </label>
      {!wanted && <p className="muted">권한이 있는 사람만 보입니다. 새로 권한을 주려면 이름이나 이메일로 찾으세요.</p>}
      <LoadState of={shown} what="권한 목록을" />
      {wanted && shown.data?.length === 0 && (
        <p>찾는 사람이 없습니다. 이메일이 사용자 목록에 등록되어 있는지 확인하세요.</p>
      )}
      {!!shown.data?.length && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>이름</th><th>이메일</th><th>권한</th></tr></thead>
            <tbody>
              {shown.data.map((p) => (
                <tr key={p.id}>
                  <td>{p.name}</td>
                  <td>{p.email}</td>
                  <td>
                    <select
                      className="input"
                      aria-label={`${p.name} (${p.email}) 권한`}
                      value={p.role}
                      disabled={locked(p.id)}
                      onChange={(e) => {
                        const role = e.target.value;
                        change(p.id, `${p.name} (${p.email})`, () => api.send(
                          "PATCH", `/api/admin/people/${p.id}/role`, { expected: p.role, role },
                          // 자기 권한을 낮췄을 수 있으므로 App이 권한을 다시 읽게 한다.
                        ).then(() => { window.dispatchEvent(new Event(FORBIDDEN)); }));
                      }}
                    >
                      {ROLES.map((role) => <option key={role} value={role}>{ROLE_LABELS[role]}</option>)}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
