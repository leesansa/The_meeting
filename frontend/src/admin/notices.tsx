import type { Notice } from "./useChange";

export function ChangeNotices({ notices }: { notices: Notice[] }) {
  if (!notices.length) return null;
  return (
    <div className="change-notices">
      {notices.map((n) => (
        <p key={n.key} className={`notice notice-${n.kind}`} role={n.kind === "info" ? "status" : "alert"}>{n.text}</p>
      ))}
    </div>
  );
}
