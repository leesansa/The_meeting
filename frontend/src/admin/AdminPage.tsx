import { Navigate, NavLink, useParams } from "react-router-dom";
import { api, useLoad, type Channel, type JobRun, type Platform } from "../api";
import { LoadState } from "../LoadState";
import ChannelsTab from "./ChannelsTab";
import IdentitiesTab from "./IdentitiesTab";
import LogsTab from "./LogsTab";
import RolesTab from "./RolesTab";
import RunsTab from "./RunsTab";

const TABS = [
  ["channels", "수집 채널"], ["roles", "권한"], ["identities", "계정 연결"], ["logs", "조회 기록"], ["runs", "자동 실행"],
];

export default function AdminPage() {
  const { tab } = useParams();
  const channels = useLoad(() => api.get<{ platforms: Platform[]; channels: Channel[] }>("/api/admin/channels"), []);
  const runs = useLoad(() => api.get<{ warnings: string[]; runs: JobRun[] }>("/api/admin/runs"), []);
  const failing = channels.data?.channels.filter((c) => c.last_error).length;

  return (
    <>
      {/* 화면을 없애고 옮기면 진행 중인 변경의 잠금과 안내가 사라진다. */}
      {!TABS.some(([path]) => path === tab) && <Navigate to="/admin/channels" replace />}
      <h1>관리</h1>
      {/* 읽지 못했을 때 경고가 없는 것처럼 보이지 않도록 오류도 모든 탭에 보여준다. */}
      {runs.error && <LoadState of={runs} what="자동 실행 경고와 기록을" />}
      {channels.error && <LoadState of={channels} what="수집 채널을" />}
      {runs.data?.warnings.map((text) => <p key={text} className="notice notice-warn">{text}</p>)}
      {!!failing && <p className="notice notice-warn">{`수집 오류 채널 ${failing}개`}</p>}
      <nav className="tabs" aria-label="관리 메뉴">
        {TABS.map(([path, label]) => <NavLink key={path} to={`/admin/${path}`}>{label}</NavLink>)}
      </nav>
      <div className="tab">
        {/* 변경하는 탭은 떠나도 남겨 둔다. 없애면 진행 중인 변경의 잠금과 안내가 사라진다. */}
        <ChannelsTab channels={channels} active={tab === "channels"} />
        <RolesTab active={tab === "roles"} />
        <IdentitiesTab active={tab === "identities"} />
        {tab === "logs" && <LogsTab />}
        {tab === "runs" && <RunsTab runs={runs} />}
      </div>
    </>
  );
}
