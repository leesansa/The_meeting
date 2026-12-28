import { useEffect, useState } from "react";

export type Role = "none" | "viewer" | "admin";
export type Platform = "slack" | "discord" | "notion";

export const ROLE_LABELS: Record<Role, string> = { none: "권한 없음", viewer: "조회자", admin: "관리자" };
export const PLATFORM_LABELS: Record<Platform, string> = { slack: "Slack", discord: "Discord", notion: "Notion" };

export interface Me {
  email: string;
  role: Role;
  can_logout: boolean;
}

export interface SearchRequest {
  person_id: number | null;
  start: string;
  end: string;
  platforms: Platform[];
  channel_ids: number[];
  keyword: string;
}

export interface MessageRow {
  id: number;
  created_at: string;
  platform: Platform;
  channel_name: string;
  author_name: string;
  body: string;
  permalink: string;
}

export interface Digest {
  id: number;
  week_start: string;
  period_end: string;
  model: string;
  notion_url: string | null;
  content_md: string;
}

export interface Channel {
  id: number;
  platform: Platform;
  name: string;
  enabled: boolean;
  last_run_at: string | null;
  last_error: string | null;
}

export interface Person {
  id: number;
  name: string;
  email: string;
}

export interface Candidate {
  identity_id: number;
  platform: Platform;
  external_id: string;
  display_name: string | null;
  person_id: number | null;
  message_count: number;
}

export interface AccessLog {
  id: number;
  created_at: string;
  name: string;
  action: string;
  params: Record<string, unknown> | null;
}

export interface JobRun {
  id: number;
  job: string;
  started_at: string;
  finished_at: string | null;
  status: "running" | "ok" | "warning" | "deferred" | "failed";
  summary: string;
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** App이 듣는 window 이벤트. 어느 화면의 요청이든 로그인 만료와 권한 변경을 알린다. */
export const UNAUTHORIZED = "meeting:unauthorized";
export const FORBIDDEN = "meeting:forbidden";

const ERROR_MESSAGES: Record<number, string> = {
  401: "로그인이 필요합니다.",
  403: "이 작업을 할 권한이 없습니다.",
  404: "요청한 항목을 찾을 수 없습니다.",
  409: "다른 사용자가 먼저 바꿔서 적용하지 않았습니다.",
  422: "입력값을 확인하세요.",
};

async function errorMessage(response: Response): Promise<string> {
  const detail: unknown = await response.json().then((body) => body?.detail, () => undefined);
  // 서버의 기본 문구("Forbidden" 등)는 영어라서, 한글 문구만 그대로 보여준다.
  if (typeof detail === "string" && /[가-힣]/.test(detail)) return detail;
  return ERROR_MESSAGES[response.status] ?? "서버에서 오류가 발생했습니다. 잠시 뒤 다시 시도하세요.";
}

async function request<T>(method: string, path: string, body: unknown, read: (r: Response) => Promise<T>): Promise<T> {
  const headers = new Headers();
  if (method !== "GET") headers.set("X-Meeting-Request", "1");
  if (body !== undefined) headers.set("Content-Type", "application/json");

  let response: Response;
  try {
    response = await fetch(path, { method, headers, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "서버에 연결하지 못했습니다. 네트워크를 확인하고 다시 시도하세요.");
  }
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED));
    // /api/me의 403까지 알리면 /api/me를 끝없이 다시 읽는다.
    if (response.status === 403 && path !== "/api/me") window.dispatchEvent(new Event(FORBIDDEN));
    throw new ApiError(response.status, await errorMessage(response));
  }
  if (response.status === 204) return undefined as T;
  try {
    return await read(response);
  } catch {
    throw new ApiError(response.status, "서버의 응답을 읽지 못했습니다. 다시 시도하세요.");
  }
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path, undefined, (r) => r.json()),

  send: <T>(method: "POST" | "PATCH", path: string, body?: unknown) =>
    request<T>(method, path, body, (r) => r.json()),

  async download(path: string, body: unknown, filename: string): Promise<void> {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await request("POST", path, body, (r) => r.blob()));
    link.download = filename;
    link.click();
    // 바로 해제하면 내려받기가 시작되기 전에 주소가 사라지는 브라우저가 있다.
    setTimeout(() => URL.revokeObjectURL(link.href));
  },
};

export interface Loaded<T> {
  data?: T;
  error?: ApiError;
  loading: boolean;
  reload(): void;
}

/** deps가 바뀌면 이전 결과를 지우고 다시 읽는다. reload()는 새 결과가 올 때까지 이전 결과를 남긴다. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]): Loaded<T> {
  // run은 요청 한 번을 뜻한다. reload()는 deps 배열을 그대로 두고, deps가 바뀌면 복사해 늘 새 배열로 둔다.
  const [run, setRun] = useState({ deps });
  const [result, setResult] = useState<{ run: { deps: unknown[] }; data?: T; error?: ApiError }>();
  const shown = result?.run.deps === run.deps ? result : undefined;

  if (deps.some((dep, i) => !Object.is(dep, run.deps[i]))) setRun({ deps: [...deps] });

  useEffect(() => {
    let current = true;
    load().then(
      (data) => { if (current) setResult({ run, data }); },
      (error: ApiError) => { if (current) setResult({ run, data: shown?.data, error }); },
    );
    return () => { current = false; };
    // oxlint-disable-next-line react-hooks/exhaustive-deps -- load는 렌더링마다 새 함수라서 run으로만 판단한다.
  }, [run]);

  return {
    data: shown?.data,
    error: shown?.error,
    loading: result?.run !== run,
    reload: () => setRun((r) => ({ ...r })),
  };
}
