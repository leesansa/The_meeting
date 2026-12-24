import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { api, ROLE_LABELS, type ApiError, type Me } from "./api";

interface Props {
  me: Me;
  onLogout: () => void;
}

export function Account({ me, onLogout }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  function logout() {
    setBusy(true);
    setError(undefined);
    api.send("POST", "/api/logout").then(onLogout, (e: ApiError) => {
      setError(e.message);
      setBusy(false);
    });
  }

  return (
    <div className="account">
      <span className="account-email">{me.email}</span>
      <span className="muted">{ROLE_LABELS[me.role]}</span>
      {me.can_logout && <button className="btn-text" onClick={logout} disabled={busy}>로그아웃</button>}
      {error && <p className="notice notice-error" role="alert">{error}</p>}
    </div>
  );
}

export default function Shell({ me, onLogout }: Props) {
  return (
    <div className="shell">
      <header className="side">
        <p className="brand">회의 자료</p>
        <nav className="menu" aria-label="주 메뉴">
          <NavLink to="/" end>발언 조회</NavLink>
          <NavLink to="/digests">주간 자료</NavLink>
          {me.role === "admin" && <NavLink to="/admin">관리</NavLink>}
        </nav>
        <Account me={me} onLogout={onLogout} />
      </header>
      <main className="page"><Outlet /></main>
    </div>
  );
}
