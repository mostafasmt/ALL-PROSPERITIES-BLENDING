import { api, ApiError, setActor } from "./client";

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setActor("");
});

describe("api client", () => {
  it("sends JSON with the actor header and parses the response", async () => {
    const f = mockFetch(200, { ok: true });
    setActor("process engineer");
    await expect(api.post("/calc/blend", { a: 1 })).resolves.toEqual({ ok: true });
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/calc/blend");
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["X-APB-User"]).toBe("process engineer");
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(init.body).toBe('{"a":1}');
  });
  it("maps the server error envelope to ApiError", async () => {
    mockFetch(422, { error: { code: "VALIDATION", message: "fractions must sum to 100", details: { sum: 90 } } });
    const err = await api.get("/x").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 422, code: "VALIDATION", message: "fractions must sum to 100", details: { sum: 90 } });
  });
  it("reports an unreachable server as a NETWORK error", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("failed"); }));
    await expect(api.get("/health")).rejects.toMatchObject({ code: "NETWORK", status: 0 });
  });
  it("returns undefined for 204 responses", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
    await expect(api.del("/projects/1")).resolves.toBeUndefined();
  });
});
