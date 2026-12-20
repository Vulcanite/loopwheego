import { expect, test, type Page } from "@playwright/test"

for (const routeType of ["loop", "a2b"]) {
  test(`${routeType} generates on one map and exports the selected track`, async ({ page, isMobile }) => {
    const start = [103.8159, 1.3138]
    const end = [103.818, 1.315]
    const polyline = routeType === "loop" ? [start, end, start] : [start, end]
    await page.addInitScript(() => Object.defineProperty(navigator, "canShare", { value: () => false }))
    await page.route("**/*", async route => {
      const url = new URL(route.request().url())
      if (url.hostname === "api.maptiler.com") {
        return route.fulfill({ json: { version: 8, sources: {}, layers: [] } })
      }
      if (url.hostname !== "127.0.0.1") return route.abort()
      switch (url.pathname) {
        case "/api/geocode/search":
          return route.fulfill({ json: [{ place_id: 1, display_name: "Garden gate", lat: "1.315", lon: "103.818" }] })
        case "/api/routes/generate-variants":
          return route.fulfill({ json: { routes: [{
            polyline, distance_km: 5, duration_minutes: 60, pois: [], source: "osrm_foot", label: "Balanced",
          }] } })
        case "/api/routes/export/gpx":
          return route.fulfill({ contentType: "application/gpx+xml", body: "<gpx/>" })
        default:
          if (url.pathname.startsWith("/api/")) return route.abort()
          return route.continue()
      }
    })
    await page.goto("/")
    await expect(page.locator("canvas.maplibregl-canvas")).toHaveCount(1)
    if (isMobile) await page.getByRole("button", { name: "Plan a Route" }).click()
    await expect(page.getByPlaceholder(/Search address/)).toHaveValue(/My Location/)
    if (routeType === "a2b") {
      await page.getByRole("button", { name: "A → B" }).click()
      await page.getByPlaceholder(/Search destination/).fill("Garden")
      await page.getByText("Garden gate", { exact: true }).click()
    }
    const generated = page.waitForRequest("**/api/routes/generate-variants")
    await page.getByRole("button", { name: "Generate Routes" }).click()
    expect((await generated).postDataJSON()).toMatchObject({
      routeType, start_lng: start[0], start_lat: start[1],
      ...(routeType === "loop" ? { distance_km: 5 } : { end_lng: end[0], end_lat: end[1] }),
    })
    await expect(page.getByText("Balanced").first()).toBeVisible()
    const exported = page.waitForRequest("**/api/routes/export/gpx")
    const file = page.waitForEvent("download")
    await page.getByRole("button", { name: /GPX/ }).click()
    expect((await exported).postDataJSON().polyline).toEqual(polyline)
    expect((await file).suggestedFilename()).toMatch(/\.gpx$/)
    expect(await (await file).failure()).toBeNull()
  })
}

async function generateExplorerRoute(page: Page, isMobile: boolean, outage?: "initial" | "reroute") {
  const start = [103.8159, 1.3138]
  const stop = [103.818, 1.315]
  const detour = [103.819, 1.316]
  const park = { id: "node/42", name: "Test park", category: "parks", lng: stop[0], lat: stop[1] }
  let attempts = 0
  const requestedStops: number[][][] = []
  await page.route("**/*", async route => {
    const url = new URL(route.request().url())
    if (url.hostname === "api.maptiler.com") {
      return route.fulfill({ json: { version: 8, sources: {}, layers: [] } })
    }
    if (url.hostname !== "127.0.0.1") return route.abort()
    if (url.pathname === "/api/places/suggested") {
      attempts++
      if (attempts === 1) return route.fulfill({ status: 503, json: { detail: "Busy" } })
      return route.fulfill({ json: [park] })
    }
    if (url.pathname === "/api/routes/generate-variants") {
      requestedStops.push(route.request().postDataJSON().waypoints ?? [])
      const reroute = requestedStops.length > 1
      const unavailable = outage === (reroute ? "reroute" : "initial")
      return route.fulfill({ json: {
        places_unavailable: unavailable,
        routes: [{
          polyline: reroute ? [start, stop, detour, start] : [start, detour, start],
          distance_km: 5, duration_minutes: 60, source: "osrm_foot",
          pois: unavailable ? [] : [{ ...park, narration: "", duration_suggested_minutes: 15 }],
        }],
      } })
    }
    if (url.pathname === "/api/routes/export/gpx") {
      return route.fulfill({ contentType: "application/gpx+xml", body: "<gpx/>" })
    }
    if (url.pathname.startsWith("/api/")) return route.abort()
    return route.continue()
  })

  await page.goto("/")
  const map = page.locator("canvas.maplibregl-canvas")
  await expect(map).toHaveCount(1)
  await map.evaluate(canvas => canvas.setAttribute("data-original-map", "true"))
  if (isMobile) await page.getByRole("button", { name: "Plan a Route" }).click()
  await expect(page.getByPlaceholder(/Search address/)).toHaveValue(/My Location/)
  await page.getByRole("button", { name: "Explorer", exact: true }).click()
  await page.getByRole("button", { name: /Retry/ }).click()
  await expect(page.getByRole("button", { name: /Browse POIs/ })).toContainText("Parks")
  expect(attempts).toBe(2)
  await page.getByRole("button", { name: "Parks", exact: true }).click()
  await page.getByRole("button", { name: "Generate Routes" }).click()

  return { map, start, stop, detour, requestedStops }
}

async function addPark(page: Page, isMobile: boolean) {
  const marker = page.getByRole("button", { name: "Place 1, Test park" })
  if (isMobile) await marker.click()
  await page.getByRole("button", { name: isMobile ? "Add to Route" : "Add", exact: true }).click()
  return marker
}

test("Explorer retries places, keeps an added stop and reuses the map across layouts", async ({ page, isMobile }) => {
  const { map, stop, requestedStops } = await generateExplorerRoute(page, isMobile)
  const marker = await addPark(page, isMobile)
  await expect.poll(() => requestedStops).toEqual([[], [stop]])
  if (isMobile) await marker.click()
  await expect(page.getByText(isMobile ? /Added to Route/ : /^Added$/)).toBeVisible()
  await page.setViewportSize(isMobile ? { width: 1280, height: 800 } : { width: 390, height: 844 })
  await expect(page.getByRole("button", { name: "Toggle panel" })).toHaveCount(isMobile ? 0 : 1)
  await expect(map).toHaveCount(1)
  await expect(map).toHaveAttribute("data-original-map", "true")
})

for (const outage of ["initial", "reroute"] as const) {
  test(`Explorer warns and keeps the route exportable during a place outage (${outage})`, async ({ page, isMobile }) => {
    const { start, stop, detour } = await generateExplorerRoute(page, isMobile, outage)
    if (outage === "reroute") await addPark(page, isMobile)
    await expect(page.getByText("Nearby places temporarily unavailable", { exact: true })).toBeVisible()
    const exported = page.waitForRequest("**/api/routes/export/gpx")
    await page.getByRole("button", { name: /GPX/ }).click()
    expect((await exported).postDataJSON()).toMatchObject({
      polyline: outage === "reroute" ? [start, stop, detour, start] : [start, detour, start],
      pois: [],
    })
  })
}
