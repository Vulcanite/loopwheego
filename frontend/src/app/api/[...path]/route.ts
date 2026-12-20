import { type NextRequest } from "next/server"

export const dynamic = "force-dynamic"
export const runtime = "nodejs"
export const maxDuration = 60

// Includes headroom for 10,000 GPX track points.
const MAX_BODY_BYTES = 1024 * 1024
const UPSTREAM_TIMEOUT_MS: Record<string, number> = {
  "geocode/search": 9_000,
  "places/suggested": 12_000,
  "routes/export/gpx": 12_000,
}
const PROXY_HEADER = "X-LoopWheeGo-Proxy-Token"
const FORWARDED_RESPONSE_HEADERS = ["content-type", "content-disposition"] as const

const ALLOWED_PATHS: Record<string, Set<string>> = {
  GET: new Set(["places/suggested", "geocode/search"]),
  POST: new Set([
    "routes/generate-variants",
    "routes/discover-pois",
    "routes/export/gpx",
  ]),
}

type RouteContext = {
  params: Promise<{ path?: string[] }>
}

function apiError(detail: string, status: number): Response {
  return Response.json({ detail }, { status })
}

function getBackendConfig(): { baseUrl: string; token: string } | null {
  const baseUrl = process.env.BACKEND_API_BASE_URL?.replace(/\/$/, "")
  const token = process.env.API_PROXY_SECRET?.trim()
  if (!baseUrl || !token || token === "replace_with_a_long_random_secret") return null
  return { baseUrl, token }
}

async function proxyToBackend(request: NextRequest, context: RouteContext): Promise<Response> {
  const { path = [] } = await context.params
  const backendPath = path.join("/")
  const method = request.method.toUpperCase()

  if (!ALLOWED_PATHS[method]?.has(backendPath)) {
    return apiError("API route not found.", 404)
  }

  const config = getBackendConfig()
  if (!config) {
    return apiError("API proxy is not configured.", 500)
  }

  const incomingUrl = new URL(request.url)
  const backendUrl = new URL(`/${backendPath}`, config.baseUrl)
  backendUrl.search = incomingUrl.search

  const headers = new Headers({
    Accept: request.headers.get("accept") ?? "*/*",
    [PROXY_HEADER]: config.token,
  })

  const contentType = request.headers.get("content-type")
  if (contentType) headers.set("Content-Type", contentType)

  const init: RequestInit = {
    method,
    headers,
    cache: "no-store",
  }

  if (method === "POST") {
    if (Number(request.headers.get("content-length")) > MAX_BODY_BYTES) {
      return apiError("Request too large.", 413)
    }
    const reader = request.body?.getReader()
    if (reader) {
      let size = 0
      const chunks: Uint8Array[] = []
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        size += value.byteLength
        if (size > MAX_BODY_BYTES) {
          void reader.cancel().catch(() => {})
          return apiError("Request too large.", 413)
        }
        chunks.push(value)
      }
      init.body = Buffer.concat(chunks, size)
    }
  }

  const timeout = AbortSignal.timeout(UPSTREAM_TIMEOUT_MS[backendPath] ?? 40_000)
  init.signal = AbortSignal.any([request.signal, timeout])
  let upstream: Response
  try {
    upstream = await fetch(backendUrl, init)
  } catch {
    if (request.signal.aborted) return apiError("Request cancelled.", 499)
    if (timeout.aborted) return apiError("Request timed out. Please try again.", 504)
    return apiError("Service unavailable. Please try again.", 502)
  }
  const responseHeaders = new Headers()
  for (const header of FORWARDED_RESPONSE_HEADERS) {
    const value = upstream.headers.get(header)
    if (value) responseHeaders.set(header, value)
  }

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders,
  })
}

export function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  return proxyToBackend(request, context)
}

export function POST(request: NextRequest, context: RouteContext): Promise<Response> {
  return proxyToBackend(request, context)
}
