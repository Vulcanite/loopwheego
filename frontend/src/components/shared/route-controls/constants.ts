import type { TransportMode } from "@/types/route"

export const MAX_WALK_KM = 50
export const MAX_CYCLE_KM = 100
export const MIN_DISTANCE_KM = 3
export const DEFAULT_DISTANCE_KM = 5
export const MAX_WALK_DURATION = 300
export const MAX_CYCLE_DURATION = 360
export const MIN_DURATION = { walk: 40, cycle: 18 }

export function clampDuration(mode: TransportMode, minutes: number): number {
  const max = mode === "walk" ? MAX_WALK_DURATION : MAX_CYCLE_DURATION
  return Math.max(MIN_DURATION[mode], Math.min(minutes, max))
}

export const MAX_ROUTE_WAYPOINTS = 5
export const SG_CENTER = { lng: 103.8198, lat: 1.3521, label: "Singapore City Centre" }
export const EXPLORER_CATEGORY_OPTIONS = [
  "parks",
  "nature",
  "waterfront",
  "monuments",
  "heritage",
  "museums",
  "viewpoints",
  "hawker_centres",
  "cafes",
  "arts",
]
export const SG_BOUNDS = {
  minLng: 103.60,
  maxLng: 104.05,
  minLat: 1.13,
  maxLat: 1.48,
}

export function isWithinSingaporeBounds(lat: number, lng: number): boolean {
  return (
    lng >= SG_BOUNDS.minLng &&
    lng <= SG_BOUNDS.maxLng &&
    lat >= SG_BOUNDS.minLat &&
    lat <= SG_BOUNDS.maxLat
  )
}
