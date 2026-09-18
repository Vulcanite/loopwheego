import { Loader2, MapPin, Navigation } from "lucide-react"
import { useCallback, useEffect, useMemo } from "react"

import { PlaceSearch } from "@/components/shared/PlaceSearch"
import { DistancePanel } from "@/components/shared/route-controls/DistancePanel"
import { ModePanel, RouteTypePanel } from "@/components/shared/route-controls/ModePanel"
import { CategoryPanel, StopsPanel } from "@/components/shared/route-controls/POIPanel"
import { SectionLabel } from "@/components/shared/route-controls/SectionLabel"
import { api, formatAxiosError } from "@/services/api"
import type { AppMode, RouteResponse } from "@/types/route"
import { useToast } from "@/components/ui/use-toast"

import {
  DEFAULT_DISTANCE_KM,
  EXPLORER_CATEGORY_OPTIONS,
} from "./route-controls/constants"
import type { RouteControlsSession, RouteControlsState, StopDraft } from "./route-controls/types"

export {
  MAX_ROUTE_WAYPOINTS,
  SG_CENTER,
  isWithinSingaporeBounds,
} from "./route-controls/constants"
export type { RouteControlsSession, RouteControlsState, StopDraft } from "./route-controls/types"

interface RouteControlsProps {
  onRoutesGenerated: (routes: RouteResponse[], appMode: AppMode, session: RouteControlsSession) => void
  onLoopStopsPlanned: (stops: [number, number][]) => void
  onAppModeChange?: (mode: AppMode) => void
  onStartLocationChange?: (location: [number, number]) => void
  availableExplorerCategories?: string[]
  state: RouteControlsState
  onStateChange: React.Dispatch<React.SetStateAction<RouteControlsState>>
  gpsLoading: boolean
  outsideSingapore: boolean
  showRegionModal: boolean
  onUseGPS: () => void
  onDismissRegionModal: () => void
  isLoading: boolean
  setIsLoading: (v: boolean) => void
  hasRoutes: boolean
}

export function createDefaultRouteControlsState(): RouteControlsState {
  return {
    appMode: "fitness",
    transport: "walk",
    routeType: "loop",
    startLng: null,
    startLat: null,
    startLabel: "Detecting current location...",
    endLng: null,
    endLat: null,
    endLabel: "",
    distanceKm: DEFAULT_DISTANCE_KM,
    durationMin: 60,
    explorerTargetMode: "distance",
    stops: [],
    selectedCategories: [],
  }
}

export function RouteControls({
  onRoutesGenerated,
  onLoopStopsPlanned,
  onAppModeChange,
  onStartLocationChange,
  availableExplorerCategories,
  state,
  onStateChange,
  gpsLoading,
  outsideSingapore,
  showRegionModal,
  onUseGPS,
  onDismissRegionModal,
  isLoading,
  setIsLoading,
  hasRoutes,
}: RouteControlsProps): JSX.Element {
  const { toast } = useToast()
  const disabled = isLoading

  const {
    appMode,
    transport,
    routeType,
    startLng,
    startLat,
    startLabel,
    endLng,
    endLat,
    endLabel,
    distanceKm,
    durationMin,
    explorerTargetMode,
    stops,
    selectedCategories,
  } = state
  const updateState = (patch: Partial<RouteControlsState>): void => {
    onStateChange((prev) => ({ ...prev, ...patch }))
  }
  const updateStops = (updater: (prev: StopDraft[]) => StopDraft[]): void => {
    onStateChange((prev) => ({ ...prev, stops: updater(prev.stops) }))
  }
  const updateSelectedCategories = useCallback((updater: (prev: string[]) => string[]): void => {
    onStateChange((prev) => ({ ...prev, selectedCategories: updater(prev.selectedCategories) }))
  }, [onStateChange])
  const availableCategories = useMemo(
    () => (availableExplorerCategories && availableExplorerCategories.length > 0
      ? availableExplorerCategories
      : EXPLORER_CATEGORY_OPTIONS),
    [availableExplorerCategories]
  )

  useEffect(() => {
    updateSelectedCategories((prev) => prev.filter((category) => availableCategories.includes(category)))
  }, [availableCategories, updateSelectedCategories])

  const handleGenerate = async (): Promise<void> => {
    if (startLng == null || startLat == null) {
      toast({ title: "Choose a start point", description: "Search or use GPS to set your location.", variant: "destructive" })
      return
    }
    if (routeType === "a2b" && (endLng == null || endLat == null)) {
      toast({ title: "Choose an end point", description: "For A→B routes, set a destination.", variant: "destructive" })
      return
    }
    if (routeType === "loop" && stops.some((stop) => stop.lng == null || stop.lat == null)) {
      toast({ title: "Finish your stops", description: "Select each stop from search results or remove unfinished stops.", variant: "destructive" })
      return
    }
    if (appMode === "explorer" && selectedCategories.length === 0) {
      toast({ title: "Choose categories", description: "Select at least one Explorer category.", variant: "destructive" })
      return
    }
    setIsLoading(true)
    try {
      const selectedStops = routeType === "loop" && stops.length > 0
        ? stops.map((stop) => [stop.lng as number, stop.lat as number] as [number, number])
        : []
      const explorerCategories = appMode === "explorer"
        ? selectedCategories
        : undefined
      const shouldSendLoopDistance = routeType === "loop" && (
        appMode === "fitness" ||
        (appMode === "explorer" && explorerTargetMode === "distance")
      )
      const shouldSendExplorerDuration = appMode === "explorer" && routeType === "loop" && explorerTargetMode === "time"
      const session: RouteControlsSession = {
        appMode,
        mode: transport,
        routeType,
        distance_km: shouldSendLoopDistance ? distanceKm : undefined,
        target_duration_minutes: shouldSendExplorerDuration ? durationMin : undefined,
        poi_categories: explorerCategories,
        waypoints: selectedStops.length > 0 ? selectedStops : undefined,
        start_lng: startLng,
        start_lat: startLat,
        end_lng: endLng,
        end_lat: endLat,
      }
      const result = await api.generateRouteVariants({
        start_lng: startLng,
        start_lat: startLat,
        distance_km: session.distance_km,
        target_duration_minutes: session.target_duration_minutes,
        appMode: session.appMode,
        mode: session.mode,
        routeType: session.routeType,
        end_lng: endLng,
        end_lat: endLat,
        waypoints: session.waypoints,
        poi_categories: session.poi_categories,
      })
      if (result.routes.length === 0) {
        toast({
          title: "No routes generated",
          description: "Try a different start, destination, distance, or stop.",
          variant: "destructive",
        })
        return
      }
      onLoopStopsPlanned(routeType === "loop" ? selectedStops : [])
      onRoutesGenerated(result.routes, appMode, session)
    } catch (e) {
      toast({ title: "Could not generate route", description: formatAxiosError(e), variant: "destructive" })
    } finally {
      setIsLoading(false)
    }
  }

  const toggleCategory = (category: string): void => {
    updateSelectedCategories((prev) =>
      prev.includes(category)
        ? prev.filter((value) => value !== category)
        : [...prev, category]
    )
  }

  const handleAddStop = (): void => {
    if (stops.length >= 3) return
    updateStops((prev) => [...prev, { query: "", lng: null, lat: null }])
  }

  const handleRemoveStop = (idx: number): void => {
    updateStops((prev) => prev.filter((_, currentIdx) => currentIdx !== idx))
  }

  const handleStopQueryChange = (idx: number, query: string): void => {
    updateStops((prev) =>
      prev.map((stop, currentIdx) =>
        currentIdx === idx
          ? { query, lng: null, lat: null }
          : stop
      )
    )
  }

  const handleStopSelected = (idx: number, lng: number, lat: number, label: string): void => {
    updateStops((prev) =>
      prev.map((stop, currentIdx) =>
        currentIdx === idx
          ? { query: label, lng, lat }
          : stop
      )
    )
  }

  return (
    <div className="relative z-20 flex flex-col p-5 pb-4 gap-0">

      <ModePanel
        appMode={appMode}
        transport={transport}
        distanceKm={distanceKm}
        disabled={disabled}
        onAppModeChange={(m) => {
          updateState({ appMode: m, stops: [] })
          onAppModeChange?.(m)
        }}
        onTransportChange={(next, nextDistanceKm) => {
          updateState({ transport: next, distanceKm: nextDistanceKm })
        }}
      />

      <CategoryPanel
        appMode={appMode}
        selectedCategories={selectedCategories}
        availableCategories={availableCategories}
        disabled={disabled}
        onClearCategories={() => updateState({ selectedCategories: [] })}
        onToggleCategory={toggleCategory}
      />

      <RouteTypePanel
        routeType={routeType}
        disabled={disabled}
        onRouteTypeChange={(next) => updateState({ routeType: next })}
      />

      <div className="mb-3">
        <div className="flex items-center justify-between mb-1.5">
          <SectionLabel>Start Point</SectionLabel>
          {!outsideSingapore && (
            <button
              type="button"
              onClick={onUseGPS}
              disabled={gpsLoading || disabled}
              className="flex items-center gap-1 text-[11px] transition-colors disabled:opacity-40"
              style={{ color: "var(--red)" }}
            >
              {gpsLoading ? <Loader2 size={11} className="animate-spin" /> : <Navigation size={11} />}
              Use GPS
            </button>
          )}
        </div>
        <PlaceSearch
          query={startLabel}
          onQueryChange={(startLabel) => updateState({ startLabel, startLng: null, startLat: null })}
          disabled={disabled}
          onPlaceSelected={(lng, lat, label) => {
            updateState({ startLng: lng, startLat: lat, startLabel: label })
            onStartLocationChange?.([lng, lat])
          }}
          placeholder="Search address or place…"
        />
      </div>

      {routeType === "a2b" && (
        <div className="mb-4 animate-rise-in">
          <SectionLabel>End Point</SectionLabel>
          <PlaceSearch
            query={endLabel}
            onQueryChange={(endLabel) => updateState({ endLabel, endLng: null, endLat: null })}
            disabled={disabled}
            onPlaceSelected={(lng, lat, label) => { updateState({ endLng: lng, endLat: lat, endLabel: label }) }}
            placeholder="Search destination…"
          />
        </div>
      )}

      <StopsPanel
        routeType={routeType}
        stops={stops}
        disabled={disabled}
        onAddStop={handleAddStop}
        onRemoveStop={handleRemoveStop}
        onStopQueryChange={handleStopQueryChange}
        onStopSelected={handleStopSelected}
      />

      <DistancePanel
        appMode={appMode}
        routeType={routeType}
        transport={transport}
        explorerTargetMode={explorerTargetMode}
        distanceKm={distanceKm}
        durationMin={durationMin}
        disabled={disabled}
        onDistanceChange={(next) => updateState({ distanceKm: next })}
        onDurationChange={(next) => updateState({ durationMin: next })}
        onExplorerTargetModeChange={(next) => updateState({ explorerTargetMode: next })}
      />

      <button
        type="button"
        disabled={isLoading}
        onClick={() => void handleGenerate()}
        className="w-full py-3 rounded-xl font-semibold text-sm text-white transition-all duration-200 mb-5 flex items-center justify-center gap-2 disabled:opacity-60 disabled:cursor-not-allowed"
        style={{
          background: isLoading ? "color-mix(in srgb, var(--red) 50%, transparent)" : "var(--red)",
          boxShadow: isLoading ? "none" : "0 4px 20px var(--red-glow)",
        }}
      >
        {isLoading
          ? <><Loader2 size={16} className="animate-spin" />Generating…</>
          : <><MapPin size={16} />{hasRoutes ? "Regenerate Routes" : "Generate Routes"}</>
        }
      </button>

      {showRegionModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center px-4"
          style={{ background: "rgba(0,0,0,0.45)" }}
          onClick={onDismissRegionModal}
        >
          <div
            className="w-full max-w-sm rounded-xl p-5 border text-center"
            style={{ background: "var(--surface)", borderColor: "var(--border-mid)" }}
            onClick={(e) => e.stopPropagation()}
          >
            <p className="text-sm leading-relaxed" style={{ color: "var(--fg)" }}>
              LoopWheeGo currently supports Singapore only.
            </p>
            <p className="text-xs mt-2" style={{ color: "var(--fg-faint)" }}>
              LoopWheeGo is our launchpad in Singapore, where we are tuning every route for real walkers and riders.
              We will be bringing it to other regions soon.
            </p>
          </div>
        </div>
      )}
    </div>
  )
}
