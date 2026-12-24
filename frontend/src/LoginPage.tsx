import { useSearchParams } from "react-router-dom";

export default function LoginPage() {
  const loginError = useSearchParams()[0].get("login_error");
  return (
    <main className="gate">
      <h1>회의 자료 · 발언 조회</h1>
      {loginError && (
        <p className="notice notice-error" role="alert">
          {loginError === "workspace"
            ? "회사 Slack 워크스페이스 계정으로만 로그인할 수 있습니다."
            : "로그인하지 못했습니다. 다시 시도하세요."}
        </p>
      )}
      <p>팀장과 회의 담당자만 사용할 수 있습니다.</p>
      <a className="btn" href="/login">Slack으로 로그인</a>
    </main>
  );
}
