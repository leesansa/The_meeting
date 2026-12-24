import { act, renderHook, waitFor } from "@testing-library/react";
import { api, ApiError, useLoad } from "./api";

function respond(...responses: Response[]) {
  const fetch = vi.fn<typeof globalThis.fetch>();
  for (const r of responses) fetch.mockResolvedValueOnce(r);
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

describe("요청", () => {
  test("GET이 아닌 요청에만 확인 헤더를 붙임", async () => {
    const fetch = respond(Response.json([]), Response.json({ ok: true }));
    await api.get("/api/digests");
    await api.send("POST", "/api/admin/roles/search", { query: "김" });
    expect(new Headers(fetch.mock.calls[0][1]?.headers).has("X-Meeting-Request")).toBe(false);
    const [path, init] = fetch.mock.calls[1];
    expect(path).toBe("/api/admin/roles/search");
    expect(init).toMatchObject({ method: "POST", body: '{"query":"김"}' });
    expect(new Headers(init?.headers).get("X-Meeting-Request")).toBe("1");
    expect(new Headers(init?.headers).get("Content-Type")).toBe("application/json");
  });

  test("204 응답은 본문을 읽지 않음", async () => {
    respond(new Response(null, { status: 204 }));
    await expect(api.send("PATCH", "/api/admin/channels/1", {})).resolves.toBeUndefined();
  });

  test.each([
    [422, { detail: [{ msg: "Field required" }] }, "입력값을 확인하세요."],
    [403, { detail: "Forbidden" }, "이 작업을 할 권한이 없습니다."],
    [500, { detail: "Internal Server Error" }, "서버에서 오류가 발생했습니다. 잠시 뒤 다시 시도하세요."],
    [502, { detail: "채널 목록을 가져오지 못했습니다: timeout" }, "채널 목록을 가져오지 못했습니다: timeout"],
  ])("오류 %i을 한국어로 표시", async (status, body, message) => {
    respond(Response.json(body, { status }));
    const error = await api.get("/api/x").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status, message });
  });

  test("JSON이 아닌 응답도 ApiError", async () => {
    respond(new Response("<html>", { status: 502 }), new Response("<html>"));
    await expect(api.get("/api/x")).rejects.toMatchObject({ name: "ApiError", status: 502 });
    await expect(api.get("/api/x")).rejects.toMatchObject({ name: "ApiError", status: 200 });
  });

  test("연결 실패는 status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api.get("/api/x")).rejects.toMatchObject({ name: "ApiError", status: 0 });
  });

  test("파일을 받아 정한 이름으로 저장", async () => {
    const fetch = respond(new Response("csv"));
    const createObjectURL = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:x");
    vi.spyOn(URL, "revokeObjectURL").mockReturnValue();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      expect(this.download).toBe("messages.csv");
      expect(this.href).toBe("blob:x");
    });
    await api.download("/api/messages/export", { keyword: "배포" }, "messages.csv");
    expect(fetch.mock.calls[0][1]).toMatchObject({ method: "POST", body: '{"keyword":"배포"}' });
    expect(createObjectURL).toHaveBeenCalledOnce();
    expect(click).toHaveBeenCalledOnce();
    vi.restoreAllMocks();
  });
});

describe("useLoad", () => {
  test("조건이 바뀐 뒤 늦게 온 응답은 버림", async () => {
    const first = deferred<string>();
    const second = deferred<string>();
    const { result, rerender } = renderHook(
      ({ id }) => useLoad(() => (id === 1 ? first.promise : second.promise), [id]),
      { initialProps: { id: 1 } },
    );
    rerender({ id: 2 });
    await act(async () => second.resolve("둘째"));
    await act(async () => first.resolve("첫째"));
    expect(result.current).toMatchObject({ data: "둘째", loading: false });
  });

  test("조건이 바뀐 뒤 늦게 온 실패는 버림", async () => {
    const first = deferred<string>();
    const second = deferred<string>();
    const { result, rerender } = renderHook(
      ({ id }) => useLoad(() => (id === 1 ? first.promise : second.promise), [id]),
      { initialProps: { id: 1 } },
    );
    rerender({ id: 2 });
    await act(async () => second.resolve("둘째"));
    await act(async () => first.reject(new ApiError(500, "실패")));
    expect(result.current).toMatchObject({ data: "둘째", error: undefined, loading: false });
  });

  test("조건이 바뀌면 이전 결과를 지우고, 이전 화면의 reload도 새 조건으로 읽음", async () => {
    const load = vi.fn(async (id: number) => `결과 ${id}`);
    const { result, rerender } = renderHook(({ id }) => useLoad(() => load(id), [id]), { initialProps: { id: 1 } });
    await waitFor(() => expect(result.current.data).toBe("결과 1"));
    const oldReload = result.current.reload;
    rerender({ id: 2 });
    expect(result.current).toMatchObject({ data: undefined, loading: true });
    await waitFor(() => expect(result.current.data).toBe("결과 2"));
    await act(async () => oldReload());
    expect(load.mock.calls).toEqual([[1], [2], [2]]);
  });

  test("A → B → A로 돌아오면 이전 A 결과를 다시 쓰지 않음", async () => {
    const pending = [deferred<string>(), deferred<string>(), deferred<string>()];
    let calls = 0;
    const { result, rerender } = renderHook(
      ({ id }) => useLoad(() => pending[calls++].promise, [id]),
      { initialProps: { id: "A" } },
    );
    await act(async () => pending[0].resolve("이전 A"));
    expect(result.current).toMatchObject({ data: "이전 A", loading: false });
    rerender({ id: "B" });
    rerender({ id: "A" });
    expect(result.current.loading).toBe(true);
    expect(result.current.data).toBeUndefined();
    await act(async () => pending[1].resolve("늦은 B"));
    expect(result.current.loading).toBe(true);
    await act(async () => pending[2].resolve("새 A"));
    expect(result.current).toMatchObject({ data: "새 A", loading: false });
  });

  test("같은 deps 배열을 다시 받아도 이전 결과를 다시 쓰지 않음", async () => {
    const a = ["A"];
    const pending = [deferred<string>(), deferred<string>(), deferred<string>()];
    let calls = 0;
    const { result, rerender } = renderHook(
      ({ deps }) => useLoad(() => pending[calls++].promise, deps),
      { initialProps: { deps: a } },
    );
    await act(async () => pending[0].resolve("이전 A"));
    rerender({ deps: ["B"] });
    rerender({ deps: a });
    expect(result.current).toMatchObject({ data: undefined, loading: true });
    await act(async () => pending[2].resolve("새 A"));
    expect(result.current).toMatchObject({ data: "새 A", loading: false });
  });

  test("다시 읽기에 실패해도 보이던 결과를 유지", async () => {
    const load = vi.fn().mockResolvedValueOnce("목록").mockRejectedValueOnce(new ApiError(500, "실패"));
    const { result } = renderHook(() => useLoad<string>(load, []));
    await waitFor(() => expect(result.current.data).toBe("목록"));
    act(() => result.current.reload());
    expect(result.current).toMatchObject({ data: "목록", loading: true });
    await waitFor(() => expect(result.current.error?.message).toBe("실패"));
    expect(result.current).toMatchObject({ data: "목록", loading: false });
  });
});
