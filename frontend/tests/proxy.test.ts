import assert from "node:assert/strict"
import test from "node:test"
import type { NextRequest } from "next/server"
import { POST } from "../src/app/api/[...path]/route"
import { ROUTE_TIMEOUT_MS } from "../src/services/api"

process.env.API_PROXY_SECRET = "test-only"
process.env.BACKEND_API_BASE_URL = "http://backend.invalid"
const context = { params: Promise.resolve({ path: ["routes", "generate-variants"] }) }

function request(body: BodyInit, headers: HeadersInit = {}, signal?: AbortSignal) {
  return new Request("http://localhost/api/routes/generate-variants", {
    method: "POST", body, headers, signal, duplex: "half",
  } as RequestInit) as NextRequest
}

test("proxy rejects declared and chunked oversize bodies before fetching", async t => {
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response())
  const advertised = await POST(request("", { "content-length": "2000000" }), context)
  assert.equal(advertised.status, 413)
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new Uint8Array(1024 * 1024))
      controller.enqueue(new Uint8Array(1))
      controller.close()
    },
  })
  assert.equal((await POST(request(stream), context)).status, 413)
  assert.equal(fetch.mock.callCount(), 0)
})

test("proxy retains the request body and propagates a client abort", async t => {
  const controller = new AbortController()
  t.mock.method(globalThis, "fetch", async (_url: URL, init: RequestInit) => {
    assert.equal(await new Response(init.body).text(), "{}")
    assert.equal(new Headers(init.headers).get("X-LoopWheeGo-Proxy-Token"), "test-only")
    controller.abort()
    init.signal?.throwIfAborted()
    return new Response()
  })
  const response = await POST(request("{}", {}, controller.signal), context)
  assert.equal(response.status, 499)
})

test("proxy times out before the route client and reports an upstream failure", async t => {
  const timeout = t.mock.method(AbortSignal, "timeout", () => AbortSignal.abort())
  t.mock.method(globalThis, "fetch", async () => { throw new Error("offline") })
  assert.equal((await POST(request("{}"), context)).status, 504)
  assert.ok(timeout.mock.calls[0].arguments[0] < ROUTE_TIMEOUT_MS)
  timeout.mock.restore()
  assert.equal((await POST(request("{}"), context)).status, 502)
})

test("unconfigured and placeholder secrets never reach upstream", async t => {
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response())
  const previous = process.env.API_PROXY_SECRET
  try {
    for (const token of ["", "  ", "replace_with_a_long_random_secret"]) {
      process.env.API_PROXY_SECRET = token
      assert.equal((await POST(request("{}"), context)).status, 500)
    }
    assert.equal(fetch.mock.callCount(), 0)
  } finally {
    process.env.API_PROXY_SECRET = previous
  }
})
