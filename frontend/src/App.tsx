import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import AdminPage from "./admin/AdminPage";
import { api, FORBIDDEN, UNAUTHORIZED, useLoad, type Me } from "./api";
import DeniedPage from "./DeniedPage";
import DigestsPage from "./digests/DigestsPage";
import LoginPage from "./LoginPage";
import SearchPage from "./search/SearchPage";
import Shell from "./Shell";

export default function App() {
  const [loggedOut, setLoggedOut] = useState(false);
  const { data: me, error, loading, reload } = useLoad(() => api.get<Me>("/api/me"), []);

  useEffect(() => {
    const logOut = () => setLoggedOut(true);
    window.addEventListener(UNAUTHORIZED, logOut);
    window.addEventListener(FORBIDDEN, reload);
    return () => {
      window.removeEventListener(UNAUTHORIZED, logOut);
      window.removeEventListener(FORBIDDEN, reload);
    };
  });

  if (loggedOut) return <LoginPage />;
  // 권한을 다시 읽는 동안에는 화면을 유지한다(새로 만들면 403이 반복될 수 있다). 확인에 실패하면 가린다.
  if (!me || error) {
    return (
      <main className="gate">
        {error && <p className="notice notice-error" role="alert">{error.message}</p>}
        {error
          ? <button className="btn" onClick={reload} disabled={loading}>다시 시도</button>
          : <p className="muted" role="status">불러오는 중입니다.</p>}
      </main>
    );
  }
  if (me.role === "none") return <DeniedPage me={me} onLogout={() => setLoggedOut(true)} />;

  return (
    <Routes>
      <Route element={<Shell me={me} onLogout={() => setLoggedOut(true)} />}>
        <Route path="/" element={<SearchPage />} />
        <Route path="/digests" element={<DigestsPage />} />
        {me.role === "admin" && <Route path="/admin" element={<Navigate to="/admin/channels" replace />} />}
        {me.role === "admin" && <Route path="/admin/:tab" element={<AdminPage />} />}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
