import type { Me } from "./api";
import { Account } from "./Shell";

export default function DeniedPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  return (
    <main className="gate">
      <h1>회의 자료 · 발언 조회</h1>
      <p>권한이 없습니다. 관리자에게 문의하세요.</p>
      <Account me={me} onLogout={onLogout} />
    </main>
  );
}
