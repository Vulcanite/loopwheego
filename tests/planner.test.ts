import assert from "node:assert/strict"
import test from "node:test"
import { clampDuration, isWithinSingaporeBounds, MAX_ROUTE_WAYPOINTS } from "../src/components/shared/route-controls/constants"
import { routeReducer, type RouteState } from "../src/hooks/useRouteState"
import { formatExportError } from "../src/services/api"

test("transport changes preserve valid times and clamp both ends", () => {
  assert.equal(clampDuration("walk", 360), 300)
  assert.equal(clampDuration("walk", 18), 40)
  assert.equal(clampDuration("cycle", 10), 18)
  assert.equal(clampDuration("cycle", 90), 90)
  assert.equal(MAX_ROUTE_WAYPOINTS, 5)
})

test("Singapore selection bounds include edges and exclude invalid coordinates", () => {
  assert.ok(isWithinSingaporeBounds(1.13, 103.6))
  assert.ok(isWithinSingaporeBounds(1.48, 104.05))
  assert.ok(!isWithinSingaporeBounds(1.481, 103.7))
  assert.ok(!isWithinSingaporeBounds(1.3, 103.599))
  assert.ok(!isWithinSingaporeBounds(NaN, 103.7))
})

test("added place IDs survive rerouting and reset on mode changes", () => {
  const session = { appMode: "explorer", mode: "walk", start_lng: 103.8, start_lat: 1.3 } as const
  const original: RouteState = {
    routes: [], activeRouteIdx: 0, selectedPOI: "node/2", isLoading: false,
    activeAppMode: "explorer", activeSession: session, addedPOIIds: new Set(["node/1"]), plannedStops: [],
  }
  const waypoints: [number, number][] = [[103.81, 1.32], [103.82, 1.33]]
  const added = routeReducer(original, {
    type: "WAYPOINT_ADDED", routes: [], session: { ...session, waypoints }, waypoints, poiId: "node/2",
  })
  assert.deepEqual([...added.addedPOIIds], ["node/1", "node/2"])
  assert.deepEqual(added.activeSession?.waypoints, waypoints)
  const reset = routeReducer(added, { type: "RESET", mode: "fitness" })
  assert.equal(reset.activeSession, null)
  assert.deepEqual(reset.plannedStops, [])
  assert.equal(reset.addedPOIIds.size, 0)
})

test("GPX errors decode both FastAPI response formats and handle non-JSON", async () => {
  const error = (body: string) => ({
    isAxiosError: true, message: "Export failed", response: { data: new Blob([body]) },
  })
  assert.equal(await formatExportError(error('{"detail":"Too many points"}')), "Too many points")
  assert.equal(await formatExportError(error('{"detail":[{"msg":"Invalid track"}]}')), "Invalid track")
  assert.equal(await formatExportError(error("<html>")), "Export failed")
})
