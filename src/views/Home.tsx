"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Download, Clock, MapPin, ChevronDown, Plus, X } from "lucide-react"

import { DesktopExplorerOverlay } from "@/components/explorer/DesktopExplorerOverlay"
import { MapView } from "@/components/map/MapView"
import { LoadingOverlay } from "@/components/shared/LoadingOverlay"
import {
  RouteControls,
  createDefaultRouteControlsState,
  isWithinSingaporeBounds,
  MAX_ROUTE_WAYPOINTS,
  SG_CENTER,
  type RouteControlsState,
} from "@/components/shared/RouteControls"
import { RouteVariantPicker } from "@/components/shared/RouteVariantPicker"
import { BottomSheet } from "@/components/mobile/BottomSheet"
import { MobileRouteCards } from "@/components/mobile/MobileRouteCards"
import type { AppMode, RouteResponse } from "@/types/route"
import { api, formatAxiosError } from "@/services/api"
import { useToast } from "@/components/ui/use-toast"
import type { POI } from "@/types/poi"
import { formatPOICategory } from "@/lib/poiPresentation"
import { selectDistributedPlaces } from "@/lib/geo"
import { useMapState } from "@/hooks/useMapState"
import { useRouteState, type RouteSession } from "@/hooks/useRouteState"

const EXPLORER_CATEGORY_OPTIONS = [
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

export function Home(): JSX.Element {
  const { toast } = useToast()
  const isMountedRef = useRef(false)
  const explorerPlacesRequestRef = useRef<Promise<void> | null>(null)
  const geolocationRequestedRef = useRef(false)
  const [plannerState, setPlannerState] = useState<RouteControlsState>(() => createDefaultRouteControlsState())
  const [gpsLoading, setGpsLoading] = useState(false)
  const [outsideSingapore, setOutsideSingapore] = useState(false)
  const [showRegionModal, setShowRegionModal] = useState(false)
  const {
    state: {
      routes,
      activeRouteIdx,
      isLoading,
      activeAppMode,
      selectedPOI,
      activeSession,
      addedPOIIds,
      plannedStops,
    },
    reset: resetRoute,
    markGenerated,
    selectVariant,
    togglePOI,
    clearPOI,
    setIsLoading,
    markWaypointAdded,
  } = useRouteState()
  const {
    startLocation,
    setStartLocation,
    explorerViewport,
    setExplorerViewport,
    fitTrigger,
    bumpFitTrigger,
    sheetState,
    setSheetState,
    isExplorerBrowseOpen,
    setIsExplorerBrowseOpen,
    explorerPreviewCategories,
    setExplorerPreviewCategories,
    cachedExplorerPlaces,
    setCachedExplorerPlaces,
    selectedExplorerCategories,
    setSelectedExplorerCategories,
    resetExplorerUi,
  } = useMapState()

  const activeRoute = routes[activeRouteIdx] ?? null
  const selectedRoutePOI = useMemo(
    () => activeRoute?.pois.find((poi) => poi.id === selectedPOI) ?? null,
    [activeRoute, selectedPOI]
  )
  const availableExplorerCategories = useMemo(
    () => {
      if (cachedExplorerPlaces.length === 0) return EXPLORER_CATEGORY_OPTIONS
      const categorySet = new Set(cachedExplorerPlaces.map((place) => place.category))
      return EXPLORER_CATEGORY_OPTIONS.filter((category) => categorySet.has(category))
    },
    [cachedExplorerPlaces]
  )
  const explorerMapCategories = useMemo(
    () => {
      const available = availableExplorerCategories
      if (selectedExplorerCategories.length === 0) return available
      return available.filter((category) => selectedExplorerCategories.includes(category))
    },
    [availableExplorerCategories, selectedExplorerCategories]
  )
  const explorerPreviewPOIs = useMemo<POI[]>(() => {
    if (activeAppMode !== "explorer" || activeRoute) return []
    if (explorerPreviewCategories.length === 0) return []
    const viewportPlaces = cachedExplorerPlaces.filter((place) => {
      if (!explorerPreviewCategories.includes(place.category)) return false
      if (!explorerViewport) return true
      return (
        place.lng >= explorerViewport.west &&
        place.lng <= explorerViewport.east &&
        place.lat >= explorerViewport.south &&
        place.lat <= explorerViewport.north
      )
    })
    const allCandidatePlaces = cachedExplorerPlaces.filter((place) => explorerPreviewCategories.includes(place.category))
    const sourcePlaces = viewportPlaces.length > 0 ? viewportPlaces : allCandidatePlaces
    const zoom = explorerViewport?.zoom ?? 11.5
    const cap = zoom < 11.5 ? 18 : zoom < 12.5 ? 30 : zoom < 13.5 ? 45 : 70
    const visiblePlaces = selectDistributedPlaces(sourcePlaces, cap)
    return visiblePlaces.map((place) => ({
      id: place.id,
      name: place.name,
      lat: place.lat,
      lng: place.lng,
      category: place.category,
      narration: place.description,
      duration_suggested_minutes: 15,
    }))
  }, [activeAppMode, activeRoute, cachedExplorerPlaces, explorerPreviewCategories, explorerViewport])
  const mobileFitPadding = useMemo(() => (
    sheetState === "controls"
      ? { top: 92, right: 28, bottom: 380, left: 28 }
      : sheetState === "routes"
        ? { top: 92, right: 28, bottom: 250, left: 28 }
        : { top: 92, right: 28, bottom: 120, left: 28 }
  ), [sheetState])
  const desktopExplorerOverlayVisible = Boolean(activeRoute && activeRoute.pois.length > 0 && activeAppMode === "explorer" && !isLoading)
  const desktopFitPadding = useMemo(() => (
    desktopExplorerOverlayVisible
      ? { top: 70, right: 80, bottom: 150, left: 80 }
      : { top: 70, right: 80, bottom: 70, left: 80 }
  ), [desktopExplorerOverlayVisible])
  const activeWaypointCount = activeSession?.waypoints?.length ?? plannedStops.length
  const canAddRouteWaypoint = activeWaypointCount < MAX_ROUTE_WAYPOINTS

  const setPlannerStart = useCallback((lng: number, lat: number, label: string): void => {
    setPlannerState((prev) => ({
      ...prev,
      startLng: lng,
      startLat: lat,
      startLabel: label,
    }))
    setStartLocation([lng, lat])
  }, [setStartLocation])

  const applyDefaultStart = useCallback((): void => {
    setPlannerStart(SG_CENTER.lng, SG_CENTER.lat, SG_CENTER.label)
  }, [setPlannerStart])

  const applyGeolocationPosition = useCallback((position: GeolocationPosition): void => {
    const { latitude, longitude } = position.coords
    if (isWithinSingaporeBounds(latitude, longitude)) {
      setOutsideSingapore(false)
      setPlannerStart(longitude, latitude, `My Location (${latitude.toFixed(4)}, ${longitude.toFixed(4)})`)
      return
    }
    setOutsideSingapore(true)
    setShowRegionModal(true)
    applyDefaultStart()
  }, [setPlannerStart, applyDefaultStart])

  const handleUseGPS = useCallback((): void => {
    if (!navigator.geolocation) {
      toast({ title: "GPS unavailable", description: "Your browser doesn't support geolocation.", variant: "destructive" })
      return
    }
    if (outsideSingapore) return
    setGpsLoading(true)
    navigator.geolocation.getCurrentPosition(
      (position) => {
        applyGeolocationPosition(position)
        setGpsLoading(false)
      },
      () => {
        applyDefaultStart()
        toast({ title: "Location denied", description: "Using Singapore City Centre as start point.", variant: "destructive" })
        setGpsLoading(false)
      },
      { timeout: 8000 }
    )
  }, [applyGeolocationPosition, outsideSingapore, toast, applyDefaultStart])

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  useEffect(() => {
    if (geolocationRequestedRef.current) return
    geolocationRequestedRef.current = true
    if (!navigator.geolocation) {
      applyDefaultStart()
      return
    }
    navigator.geolocation.getCurrentPosition(
      applyGeolocationPosition,
      applyDefaultStart,
      { timeout: 8000 }
    )
  }, [applyGeolocationPosition, applyDefaultStart])

  useEffect(() => {
    setSelectedExplorerCategories(plannerState.appMode === "explorer" ? plannerState.selectedCategories : [])
  }, [plannerState.appMode, plannerState.selectedCategories, setSelectedExplorerCategories])

  useEffect(() => {
    if (activeAppMode !== "explorer") return
    if (cachedExplorerPlaces.length > 0) return
    if (explorerPlacesRequestRef.current) return

    explorerPlacesRequestRef.current = api.getSuggestedPlaces()
      .then((places) => {
        if (!isMountedRef.current) return
        setCachedExplorerPlaces(places)
        const categories = Array.from(new Set(places.map((place) => place.category)))
        if (categories.includes("monuments")) {
          setExplorerPreviewCategories(["monuments"])
        } else if (categories.length > 0 && categories[0]) {
          setExplorerPreviewCategories([categories[0]])
        }
      })
      .catch(() => {
        if (!isMountedRef.current) return
        setCachedExplorerPlaces([])
      })
      .finally(() => {
        explorerPlacesRequestRef.current = null
      })
  }, [activeAppMode, cachedExplorerPlaces.length, setCachedExplorerPlaces, setExplorerPreviewCategories])

  const handleRoutesGenerated = (newRoutes: RouteResponse[], appMode: AppMode, session?: RouteSession) => {
    markGenerated(newRoutes, appMode, session)
    setSheetState("routes")
  }

  const handleAddWaypointToRoute = useCallback(async (lng: number, lat: number, poiId: string): Promise<void> => {
    if (!activeSession || activeAppMode !== "explorer") return
    const newWaypoints: [number, number][] = [...(activeSession.waypoints ?? []), [lng, lat]]
    if (newWaypoints.length > MAX_ROUTE_WAYPOINTS) {
      toast({
        title: "Stop limit reached",
        description: `Routes can include up to ${MAX_ROUTE_WAYPOINTS} stops.`,
        variant: "destructive",
      })
      return
    }
    const updatedSession: RouteSession = { ...activeSession, waypoints: newWaypoints }
    setIsLoading(true)
    try {
      const result = await api.generateRouteVariants({
        start_lng: updatedSession.start_lng,
        start_lat: updatedSession.start_lat,
        end_lng: updatedSession.end_lng,
        end_lat: updatedSession.end_lat,
        appMode: updatedSession.appMode,
        mode: updatedSession.mode,
        routeType: updatedSession.routeType,
        distance_km: updatedSession.distance_km,
        target_duration_minutes: updatedSession.target_duration_minutes,
        poi_categories: updatedSession.poi_categories,
        waypoints: newWaypoints,
        max_routes: 1,
      })
      if (result.routes.length === 0) {
        toast({ title: "Could not add stop", description: "No route found through that point.", variant: "destructive" })
        return
      }
      markWaypointAdded(result.routes, updatedSession, poiId, newWaypoints)
    } catch (e) {
      toast({ title: "Could not add stop", description: formatAxiosError(e), variant: "destructive" })
    } finally {
      setIsLoading(false)
    }
  }, [activeSession, activeAppMode, toast, setIsLoading, markWaypointAdded])

  const handleAppModeChange = useCallback((mode: AppMode) => {
    if (mode === activeAppMode) return
    resetRoute(mode)
    resetExplorerUi()
  }, [activeAppMode, resetRoute, resetExplorerUi])

  const toggleExplorerPreviewCategory = (category: string) => {
    setExplorerPreviewCategories((prev) => {
      if (prev.includes(category)) {
        return prev.filter((value) => value !== category)
      }
      if (prev.length >= 3) {
        return [...prev.slice(1), category]
      }
      return [...prev, category]
    })
  }

  const handleSelectVariant = (idx: number) => {
    selectVariant(idx)
  }

  const handleSelectPOI = (id: string) => {
    togglePOI(id)
  }

  const handleSheetHandleTap = () => {
    if (sheetState === "controls") {
      setSheetState(routes.length > 0 ? "routes" : "idle")
    } else if (sheetState === "routes") {
      setSheetState("controls")
    }
  }

  const handleMobileMapTap = () => {
    clearPOI()
    if (routes.length > 0 && sheetState !== "routes") {
      setSheetState("routes")
    }
  }

  const handleExport = async (): Promise<void> => {
    if (!activeRoute) return
    const routeNumber = activeRouteIdx + 1
    const filename = `loopwheego_route_${routeNumber}.gpx`
    try {
      const blob = await api.exportGPX({
        polyline: activeRoute.polyline,
        pois: activeRoute.pois,
        route_name: `LoopWheeGo Route ${routeNumber}`,
      })
      const file = new File([blob], filename)
      if (navigator.canShare?.({ files: [file] })) {
        try {
          await navigator.share({ files: [file], title: filename })
          return
        } catch (e) {
          if ((e as DOMException).name === "AbortError") return
        }
      }
      const url = URL.createObjectURL(blob)
      const a = document.createElement("a")
      a.href = url
      a.download = filename
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      toast({ title: "GPX export failed", description: formatAxiosError(e), variant: "destructive" })
    }
  }

  return (
    <div className="flex-1 flex overflow-hidden font-body">

      {/* ══════════════════════════════════════════
          MOBILE LAYOUT  (< md)
      ══════════════════════════════════════════ */}
      <div className="md:hidden relative flex-1">
        <MapView
          routeData={activeRoute}
          plannedStops={plannedStops}
          explorerPreviewPOIs={explorerPreviewPOIs}
          focusLocation={startLocation}
          onViewportChange={setExplorerViewport}
          selectedPOI={selectedPOI}
          onSelectPOI={handleSelectPOI}
          onMapTap={handleMobileMapTap}
          fitPadding={mobileFitPadding}
          fitTrigger={fitTrigger}
          poiPopupMode="none"
          addedPOIIds={addedPOIIds}
        />

        {activeAppMode === "explorer" && activeRoute && selectedRoutePOI && (
          <div
            className="absolute left-4 right-4 z-30 animate-fade-up"
            style={{ bottom: sheetState === "routes" ? "200px" : "96px" }}
          >
            <div
              className="rounded-3xl border p-4 shadow-2xl backdrop-blur-md"
              style={{
                background: "color-mix(in srgb, var(--surface) 92%, transparent)",
                borderColor: "var(--border-mid)",
                boxShadow: "0 18px 48px rgba(0,0,0,0.34)",
              }}
            >
              <div className="mb-3 flex items-start gap-3">
                <span
                  className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white"
                  style={{ background: "var(--red)" }}
                >
                  {activeRoute.pois.findIndex((poi) => poi.id === selectedRoutePOI.id) + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="mb-1 flex items-start justify-between gap-3">
                    <div>
                      <p className="text-base font-semibold leading-tight" style={{ color: "var(--fg)" }}>
                        {selectedRoutePOI.name}
                      </p>
                      <span
                        className="mt-2 inline-flex rounded-full px-2.5 py-1 text-[11px] font-medium"
                        style={{ background: "var(--pill-bg)", color: "var(--fg-muted)" }}
                      >
                        {formatPOICategory(selectedRoutePOI.category)}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => clearPOI()}
                      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full transition-colors"
                      style={{ background: "var(--pill-bg)", color: "var(--fg-muted)" }}
                      aria-label="Close point details"
                    >
                      <X size={16} />
                    </button>
                  </div>
                  {selectedRoutePOI.narration ? (
                    <p className="mt-2 text-sm leading-relaxed" style={{ color: "var(--fg-muted)" }}>
                      {selectedRoutePOI.narration}
                    </p>
                  ) : null}
                </div>
              </div>

              {addedPOIIds.has(selectedRoutePOI.id) ? (
                <span
                  className="inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold"
                  style={{ background: "color-mix(in srgb, var(--green) 12%, transparent)", color: "var(--green)" }}
                >
                  ✓ Added to Route
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => void handleAddWaypointToRoute(selectedRoutePOI.lng, selectedRoutePOI.lat, selectedRoutePOI.id)}
                  disabled={!canAddRouteWaypoint}
                  className="inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
                  style={{ background: "var(--red)", boxShadow: canAddRouteWaypoint ? "0 8px 24px var(--red-glow)" : "none" }}
                >
                  <Plus size={14} />
                  {canAddRouteWaypoint ? "Add to Route" : "Stop Limit Reached"}
                </button>
              )}
            </div>
          </div>
        )}

        {activeAppMode === "explorer" && !activeRoute && explorerMapCategories.length > 0 && (
          <div className="absolute left-4 top-4 z-20">
            <div className="relative">
              <button
                type="button"
                onClick={() => setIsExplorerBrowseOpen((prev) => !prev)}
                className="flex items-center gap-2 rounded-full px-4 py-2.5 text-sm font-medium backdrop-blur-md"
                style={{
                  background: "var(--map-float-bg)",
                  border: "1px solid var(--map-float-border)",
                  color: "var(--map-float-fg)",
                  boxShadow: "0 10px 30px rgba(0,0,0,0.12)",
                }}
              >
                Browse POIs
                <span className="rounded-full px-2 py-0.5 text-[11px]" style={{ background: "var(--map-float-chip)" }}>
                  {explorerPreviewCategories.length > 0
                    ? explorerPreviewCategories.map((category) => formatPOICategory(category)).join(", ")
                    : "None"}
                </span>
                <ChevronDown size={14} style={{ transform: isExplorerBrowseOpen ? "rotate(180deg)" : "rotate(0deg)", transition: "transform 160ms ease" }} />
              </button>
              {isExplorerBrowseOpen && (
                <div
                  className="mt-2 w-[220px] rounded-2xl p-3 backdrop-blur-md"
                  style={{
                    background: "var(--map-float-panel-bg)",
                    border: "1px solid var(--map-float-border)",
                    boxShadow: "0 12px 36px rgba(0,0,0,0.14)",
                  }}
                >
                  <p className="mb-2 text-[11px] uppercase tracking-widest" style={{ color: "var(--map-float-muted)" }}>
                    Preview Categories
                  </p>
                  <p className="mb-3 text-[11px]" style={{ color: "var(--map-float-subtle)" }}>
                    Select up to three categories.
                  </p>
                  <div className="flex flex-col gap-2">
                    {explorerMapCategories.map((category) => {
                      const active = explorerPreviewCategories.includes(category)
                      return (
                        <button
                          key={category}
                          type="button"
                          onClick={() => toggleExplorerPreviewCategory(category)}
                          className="rounded-xl px-3 py-2 text-left text-sm transition-all"
                          style={{
                            background: active ? "var(--red)" : "var(--map-float-option-bg)",
                            color: active ? "#fff" : "var(--map-float-fg)",
                          }}
                        >
                          {formatPOICategory(category)}
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {activeRoute && !isLoading && !selectedRoutePOI && (explorerViewport?.zoom ?? 0) > 14 && (
          <button
            type="button"
            onClick={bumpFitTrigger}
            className="absolute right-4 z-20 flex items-center gap-2 px-3.5 py-2 rounded-full text-xs font-semibold backdrop-blur-sm animate-fade-up"
            style={{
              top: "calc(env(safe-area-inset-top, 0px) + 16px)",
              background: "var(--map-float-bg)",
              border: "1px solid var(--map-float-border)",
              color: "var(--map-float-fg)",
              boxShadow: "0 4px 20px rgba(0,0,0,0.18)",
            }}
          >
            <MapPin size={13} style={{ color: "var(--red)" }} />
            Show Route
          </button>
        )}

        {sheetState === "idle" && !isLoading && (
          <button
            type="button"
            onClick={() => setSheetState("controls")}
            className="fab-enter absolute left-1/2 -translate-x-1/2 z-20 flex items-center gap-2 px-6 py-3.5 rounded-full font-semibold text-sm text-white"
            style={{
              bottom: "calc(env(safe-area-inset-bottom, 0px) + 16px)",
              background: "var(--red)",
              boxShadow: "0 4px 28px var(--red-glow)",
            }}
          >
            <MapPin size={16} />
            Plan a Route
          </button>
        )}

        <BottomSheet state={sheetState} onHandleTap={handleSheetHandleTap}>
          <div className={sheetState === "routes" ? "hidden" : "block"}>
            <RouteControls
              onRoutesGenerated={handleRoutesGenerated}
              onLoopStopsPlanned={() => undefined}
              onAppModeChange={handleAppModeChange}
              onStartLocationChange={setStartLocation}
              availableExplorerCategories={availableExplorerCategories}
              state={plannerState}
              onStateChange={setPlannerState}
              gpsLoading={gpsLoading}
              outsideSingapore={outsideSingapore}
              showRegionModal={showRegionModal}
              onUseGPS={handleUseGPS}
              onDismissRegionModal={() => setShowRegionModal(false)}
              isLoading={isLoading}
              setIsLoading={setIsLoading}
              hasRoutes={routes.length > 0}
            />
          </div>
          <div className={sheetState === "routes" ? "block" : "hidden"}>
            <MobileRouteCards
              routes={routes}
              activeIdx={activeRouteIdx}
              appMode={activeAppMode}
              onSelect={handleSelectVariant}
              onExport={() => void handleExport()}
            />
          </div>
        </BottomSheet>
      </div>

      {/* ══════════════════════════════════════════
          DESKTOP LAYOUT  (≥ md)
      ══════════════════════════════════════════ */}
      <aside
        className="hidden md:flex w-[380px] shrink-0 flex-col overflow-y-auto"
        style={{ background: "var(--surface)", borderRight: "1px solid var(--sidebar-border)", zIndex: 10 }}
      >
        <RouteControls
          onRoutesGenerated={handleRoutesGenerated}
          onLoopStopsPlanned={() => undefined}
          onAppModeChange={handleAppModeChange}
          onStartLocationChange={setStartLocation}
          availableExplorerCategories={availableExplorerCategories}
          state={plannerState}
          onStateChange={setPlannerState}
          gpsLoading={gpsLoading}
          outsideSingapore={outsideSingapore}
          showRegionModal={showRegionModal}
          onUseGPS={handleUseGPS}
          onDismissRegionModal={() => setShowRegionModal(false)}
          isLoading={isLoading}
          setIsLoading={setIsLoading}
          hasRoutes={routes.length > 0}
        />

        {routes.length > 0 && !isLoading && (
          <div className="relative z-10 animate-fade-up">
            <RouteVariantPicker
              routes={routes}
              activeIdx={activeRouteIdx}
              appMode={activeAppMode}
              onSelect={handleSelectVariant}
            />
          </div>
        )}

        {activeRoute && !isLoading && (
          <div className="px-5 py-3 flex items-center gap-4 animate-fade-up" style={{ background: "var(--scrim)", borderTop: "1px solid var(--app-border)" }}>
            <div className="flex items-center gap-1.5 text-xs" style={{ color: "var(--fg-muted)" }}>
              <MapPin size={12} style={{ color: "var(--red)" }} />
              <span className="font-semibold" style={{ color: "var(--fg)" }}>{activeRoute.distance_km.toFixed(1)}</span> km
            </div>
            <div className="w-px h-3" style={{ background: "var(--border-mid)" }} />
            <div className="flex items-center gap-1.5 text-xs" style={{ color: "var(--fg-muted)" }}>
              <Clock size={12} style={{ color: "var(--red)" }} />
              <span className="font-semibold" style={{ color: "var(--fg)" }}>{activeRoute.duration_minutes}</span> min
            </div>
            <div className="w-px h-3" style={{ background: "var(--border-mid)" }} />
            <div className="text-xs" style={{ color: "var(--fg-muted)" }}>
              <span className="font-semibold" style={{ color: "var(--fg)" }}>
                {activeAppMode === "explorer" ? activeRoute.pois.length : plannedStops.length}
              </span> {activeAppMode === "explorer" ? "POIs" : "stops"}
            </div>
            <button
              type="button"
              onClick={() => void handleExport()}
              className="ml-auto flex items-center gap-1.5 text-xs transition-colors py-1 px-2 rounded-md"
              style={{ color: "var(--fg-faint)" }}
              onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = "var(--fg)"; (e.currentTarget as HTMLElement).style.background = "var(--pill-hover)" }}
              onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = "var(--fg-faint)"; (e.currentTarget as HTMLElement).style.background = "transparent" }}
            >
              <Download size={12} /> GPX
            </button>
          </div>
        )}

      </aside>

      <main className="hidden md:relative md:flex md:flex-1 md:overflow-hidden">
        <LoadingOverlay visible={isLoading} />
        {activeAppMode === "explorer" && !activeRoute && explorerMapCategories.length > 0 && (
          <div className="absolute left-5 top-5 z-20">
            <div className="relative">
              <button
                type="button"
                onClick={() => setIsExplorerBrowseOpen((prev) => !prev)}
                className="flex items-center gap-2 rounded-full px-4 py-2.5 text-sm font-medium backdrop-blur-md"
                style={{
                  background: "var(--map-float-bg)",
                  border: "1px solid var(--map-float-border)",
                  color: "var(--map-float-fg)",
                  boxShadow: "0 10px 30px rgba(0,0,0,0.12)",
                }}
              >
                Browse POIs
                <span className="rounded-full px-2 py-0.5 text-[11px]" style={{ background: "var(--map-float-chip)" }}>
                  {explorerPreviewCategories.length > 0
                    ? explorerPreviewCategories.map((category) => formatPOICategory(category)).join(", ")
                    : "None"}
                </span>
                <ChevronDown size={14} style={{ transform: isExplorerBrowseOpen ? "rotate(180deg)" : "rotate(0deg)", transition: "transform 160ms ease" }} />
              </button>
              {isExplorerBrowseOpen && (
                <div
                  className="mt-2 w-[240px] rounded-2xl p-3 backdrop-blur-md"
                  style={{
                    background: "var(--map-float-panel-bg)",
                    border: "1px solid var(--map-float-border)",
                    boxShadow: "0 12px 36px rgba(0,0,0,0.14)",
                  }}
                >
                  <p className="mb-2 text-[11px] uppercase tracking-widest" style={{ color: "var(--map-float-muted)" }}>
                    Preview Categories
                  </p>
                  <p className="mb-3 text-[11px]" style={{ color: "var(--map-float-subtle)" }}>
                    Select up to three categories.
                  </p>
                  <div className="flex flex-col gap-2">
                    {explorerMapCategories.map((category) => {
                      const active = explorerPreviewCategories.includes(category)
                      return (
                        <button
                          key={category}
                          type="button"
                          onClick={() => toggleExplorerPreviewCategory(category)}
                          className="rounded-xl px-3 py-2 text-left text-sm transition-all"
                          style={{
                            background: active ? "var(--red)" : "var(--map-float-option-bg)",
                            color: active ? "#fff" : "var(--map-float-fg)",
                          }}
                        >
                          {formatPOICategory(category)}
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
        <MapView
          routeData={activeRoute}
          plannedStops={plannedStops}
          explorerPreviewPOIs={explorerPreviewPOIs}
          focusLocation={startLocation}
          onViewportChange={setExplorerViewport}
          selectedPOI={selectedPOI}
          onSelectPOI={handleSelectPOI}
          fitPadding={desktopFitPadding}
          poiPopupMode="none"
          selectedPOIFocusOffset={desktopExplorerOverlayVisible ? [0, -68] : [0, 0]}
          addedPOIIds={addedPOIIds}
        />
        {activeRoute && activeRoute.pois.length > 0 && activeAppMode === "explorer" && !isLoading && (
          <DesktopExplorerOverlay
            routeData={activeRoute}
            selectedPOI={selectedPOI}
            plannedStopsCount={plannedStops.length}
            onSelectPOI={handleSelectPOI}
            onAddWaypoint={(lng, lat, poiId) => void handleAddWaypointToRoute(lng, lat, poiId)}
            onExport={() => void handleExport()}
            addedPOIIds={addedPOIIds}
            canAddWaypoint={canAddRouteWaypoint}
          />
        )}
      </main>


    </div>
  )
}
