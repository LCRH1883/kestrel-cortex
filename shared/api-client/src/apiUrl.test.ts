import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import { apiDelete, ApiError, apiUrl, fileUrl, getApiBase, setApiBase, setCsrfCookieName } from "./api.ts";

const g = globalThis as { __CASEORG_API_BASE__?: string };

describe("apiUrl / getApiBase / setApiBase", () => {
  afterEach(() => {
    delete g.__CASEORG_API_BASE__;
    setApiBase("");
  });

  it("reads globalThis.__CASEORG_API_BASE__ before setApiBase is called", () => {
    assert.equal(getApiBase(), "");
    assert.equal(apiUrl("auth/session"), "/api/auth/session");

    g.__CASEORG_API_BASE__ = "http://127.0.0.1:9999/";
    assert.equal(getApiBase(), "http://127.0.0.1:9999");
    assert.equal(apiUrl("auth/session"), "http://127.0.0.1:9999/api/auth/session");
  });

  it("normalizes leading slashes and /api/ prefixes without double slashes", () => {
    setApiBase("");
    assert.equal(apiUrl("foo"), "/api/foo");
    assert.equal(apiUrl("/foo"), "/api/foo");
    assert.equal(apiUrl("/api/foo"), "/api/foo");
    assert.equal(apiUrl("api/foo"), "/api/foo");
    assert.equal(apiUrl("///api///foo/bar"), "/api/foo/bar");
    assert.equal(apiUrl("proceedings/C1?q=hello&page=2"), "/api/proceedings/C1?q=hello&page=2");
    assert.equal(apiUrl("/api/proceedings/C1?q=hello&page=2"), "/api/proceedings/C1?q=hello&page=2");
  });

  it("prepends custom base URL cleanly and strips trailing slashes", () => {
    setApiBase("http://127.0.0.1:43210/");
    assert.equal(getApiBase(), "http://127.0.0.1:43210");
    assert.equal(apiUrl("auth/session"), "http://127.0.0.1:43210/api/auth/session");
    assert.equal(apiUrl("/api/setup"), "http://127.0.0.1:43210/api/setup");
    assert.equal(
      fileUrl("C1", "EV 1", 2, "reading"),
      "http://127.0.0.1:43210/api/proceedings/C1/evidence/EV%201/versions/2/file?copy=reading",
    );
  });

  it("supports sub-path base URLs", () => {
    setApiBase("https://cases.example.com/caseorg/");
    assert.equal(apiUrl("health"), "https://cases.example.com/caseorg/api/health");
    assert.equal(apiUrl("/api/meta"), "https://cases.example.com/caseorg/api/meta");
  });
});

it("DELETE handles empty success, preserves refusal details and reports disconnection", async (t) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "document");
  Object.defineProperty(globalThis, "document", { value: { cookie: "csrftoken=demo" }, configurable: true });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "document", original);
    else Reflect.deleteProperty(globalThis, "document");
  });
  const send = t.mock.method(globalThis, "fetch", async (_url: string, init: RequestInit) => {
    assert.equal(init.method, "DELETE");
    assert.equal(new Headers(init.headers).get("X-CSRFToken"), "demo");
    return new Response(null, { status: 204 });
  });
  assert.equal(await apiDelete("example"), undefined);
  const cookieJar = globalThis.document as { cookie: string };
  cookieJar.cookie = "csrftoken=wrong-product; osint_csrftoken=other";
  setCsrfCookieName("osint_csrftoken");
  t.after(() => setCsrfCookieName("csrftoken"));
  send.mock.mockImplementationOnce(async (_url: string, init: RequestInit) => {
    assert.equal(new Headers(init.headers).get("X-CSRFToken"), "other");
    return new Response(null, { status: 204 });
  });
  assert.equal(await apiDelete("example"), undefined);
  send.mock.mockImplementationOnce(async () => Response.json({ detail: "In use", code: "linked" }, { status: 409 }));
  await assert.rejects(apiDelete("example"), (e) => e instanceof ApiError && e.status === 409 && e.message === "In use" && e.data?.code === "linked");
  send.mock.mockImplementationOnce(async () => { throw new TypeError("offline"); });
  await assert.rejects(apiDelete("example"), (e) => e instanceof ApiError && e.status === 0);
});
