import { useState } from "react";
import type { ApiError, useLoad } from "../api";

export type Loaded<T> = ReturnType<typeof useLoad<T>>;
export interface Notice {
  kind: "info" | "warn" | "error";
  text: string;
}
type Key = number | string;

const CONFLICT = "다른 관리자가 먼저 바꿔서 적용하지 않았습니다. 최신 상태로 다시 표시합니다.";

/** 변경을 보낸 뒤 성공해도 실패해도 목록을 다시 읽고, 새 값이 보일 때까지 그 항목을 잠근다. */
export function useChange({ loading, error, reload }: Loaded<unknown>) {
  const [sending, setSending] = useState<Key[]>([]);
  const [reading, setReading] = useState<Key[]>([]);
  const [notice, setNotice] = useState<Notice>();

  // 다시 읽기에 실패하면 화면에 옛 값이 남아 있으므로 잠금을 풀지 않는다.
  if (reading.length && !loading && !error) setReading([]);

  function change(key: Key, send: () => Promise<void>, success?: string) {
    setNotice(undefined);
    setSending((keys) => [...keys, key]);
    send()
      .then(
        () => { if (success) setNotice({ kind: "info", text: success }); },
        (e: ApiError) => setNotice(e.status === 409 ? { kind: "warn", text: CONFLICT } : { kind: "error", text: e.message }),
      )
      .finally(() => {
        setSending((keys) => keys.filter((k) => k !== key));
        setReading((keys) => [...keys, key]);
        reload();
      });
  }

  return { change, notice, locked: (key: Key) => sending.includes(key) || reading.includes(key) };
}
