import { useEffect, useRef, useState } from "react";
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

  const email = me?.email;
  const shownEmail = useRef<string>(undefined);
  const channel = useRef<BroadcastChannel>(null);

  // 다른 탭에서 다른 계정으로 로그인하면 403 없이 세션만 바뀌므로 탭끼리 계정을 알린다.
  useEffect(() => {
    // 계정이 바뀔 때 닫고 다시 열면 그 순간에 온 알림이 사라지므로 한 번만 연다.
    const opened = new BroadcastChannel("meeting:account");
    opened.onmessage = ({ data }) => { if (data !== shownEmail.current) reload(); };
    channel.current = opened;
    return () => opened.close();
    // oxlint-disable-next-line react-hooks/exhaustive-deps -- reload는 렌더링마다 새 함수지만 하는 일이 같다.
  }, []);

  useEffect(() => {
    shownEmail.current = email;
    if (email) channel.current?.postMessage(email);
  }, [email]);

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
      {/* 계정이 바뀌면 이전 계정의 검색 조건과 결과가 남지 않게 key로 새로 만든다. */}
      <Route element={<Shell key={me.email} me={me} onLogout={() => setLoggedOut(true)} />}>
        <Route path="/" element={<SearchPage />} />
        <Route path="/digests" element={<DigestsPage />} />
        {me.role === "admin" && <Route path="/admin/:tab?" element={<AdminPage />} />}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
