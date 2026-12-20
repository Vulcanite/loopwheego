import { useCallback, useReducer } from "react"

import type { RouteControlsSession } from "@/components/shared/route-controls/types"
import type { AppMode, RouteResponse } from "@/types/route"

export type RouteSession = RouteControlsSession

export type RouteState = {
  routes: RouteResponse[]
  activeRouteIdx: number
  isLoading: boolean
  activeAppMode: AppMode
  selectedPOI: string | null
  activeSession: RouteSession | null
  addedPOIIds: Set<string>
  plannedStops: [number, number][]
}

type RouteAction =
  | { type: "RESET"; mode: AppMode }
  | { type: "GENERATED"; routes: RouteResponse[]; appMode: AppMode; session?: RouteSession }
  | { type: "SELECT_VARIANT"; idx: number }
  | { type: "TOGGLE_POI"; id: string }
  | { type: "CLEAR_POI" }
  | { type: "SET_LOADING"; value: boolean }
  | {
      type: "WAYPOINT_ADDED"
      routes: RouteResponse[]
      session: RouteSession
      poiId: string
      waypoints: [number, number][]
    }

const initialRouteState: RouteState = {
  routes: [],
  activeRouteIdx: 0,
  isLoading: false,
  activeAppMode: "fitness",
  selectedPOI: null,
  activeSession: null,
  addedPOIIds: new Set(),
  plannedStops: [],
}

function routeReducer(state: RouteState, action: RouteAction): RouteState {
  switch (action.type) {
    case "RESET":
      return {
        ...state,
        routes: [],
        activeRouteIdx: 0,
        selectedPOI: null,
        plannedStops: [],
        activeAppMode: action.mode,
      }
    case "GENERATED":
      return {
        ...state,
        routes: action.routes,
        activeAppMode: action.appMode,
        plannedStops: action.session?.waypoints ?? [],
        activeRouteIdx: 0,
        selectedPOI: null,
        activeSession: action.session ?? null,
        addedPOIIds: new Set(),
      }
    case "SELECT_VARIANT":
      return { ...state, activeRouteIdx: action.idx, selectedPOI: null }
    case "TOGGLE_POI":
      return { ...state, selectedPOI: state.selectedPOI === action.id ? null : action.id }
    case "CLEAR_POI":
      return { ...state, selectedPOI: null }
    case "SET_LOADING":
      return { ...state, isLoading: action.value }
    case "WAYPOINT_ADDED":
      return {
        ...state,
        routes: action.routes,
        activeRouteIdx: 0,
        selectedPOI: null,
        plannedStops: action.waypoints,
        activeSession: action.session,
        addedPOIIds: new Set([...state.addedPOIIds, action.poiId]),
      }
    default:
      return state
  }
}

export function useRouteState(): {
  state: RouteState
  reset: (mode: AppMode) => void
  markGenerated: (routes: RouteResponse[], appMode: AppMode, session?: RouteSession) => void
  selectVariant: (idx: number) => void
  togglePOI: (id: string) => void
  clearPOI: () => void
  setIsLoading: (value: boolean) => void
  markWaypointAdded: (
    routes: RouteResponse[],
    session: RouteSession,
    poiId: string,
    waypoints: [number, number][],
  ) => void
} {
  const [state, dispatch] = useReducer(routeReducer, initialRouteState)

  const reset = useCallback((mode: AppMode) => {
    dispatch({ type: "RESET", mode })
  }, [])

  const markGenerated = useCallback((routes: RouteResponse[], appMode: AppMode, session?: RouteSession) => {
    dispatch({ type: "GENERATED", routes, appMode, session })
  }, [])

  const selectVariant = useCallback((idx: number) => {
    dispatch({ type: "SELECT_VARIANT", idx })
  }, [])

  const togglePOI = useCallback((id: string) => {
    dispatch({ type: "TOGGLE_POI", id })
  }, [])

  const clearPOI = useCallback(() => {
    dispatch({ type: "CLEAR_POI" })
  }, [])

  const setIsLoading = useCallback((value: boolean) => {
    dispatch({ type: "SET_LOADING", value })
  }, [])

  const markWaypointAdded = useCallback((
    routes: RouteResponse[],
    session: RouteSession,
    poiId: string,
    waypoints: [number, number][],
  ) => {
    dispatch({ type: "WAYPOINT_ADDED", routes, session, poiId, waypoints })
  }, [])

  return {
    state,
    reset,
    markGenerated,
    selectVariant,
    togglePOI,
    clearPOI,
    setIsLoading,
    markWaypointAdded,
  }
}
