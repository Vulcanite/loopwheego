import type { AppMode, RouteRequest, RouteType, TransportMode } from "@/types/route"

export type ExplorerTargetMode = "distance" | "time"

export type StopDraft = {
  query: string
  lng: number | null
  lat: number | null
}

export type RouteControlsState = {
  appMode: AppMode
  transport: TransportMode
  routeType: RouteType
  startLng: number | null
  startLat: number | null
  startLabel: string
  endLng: number | null
  endLat: number | null
  endLabel: string
  distanceKm: number
  durationMin: number
  explorerTargetMode: ExplorerTargetMode
  stops: StopDraft[]
  selectedCategories: string[]
}

export type RouteControlsSession = Pick<
  RouteRequest,
  "mode" | "routeType" | "distance_km" | "target_duration_minutes" | "poi_categories" | "waypoints"
> & {
  appMode: AppMode
  start_lng: number
  start_lat: number
  end_lng?: number | null
  end_lat?: number | null
}
