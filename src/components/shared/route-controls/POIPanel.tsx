import { Plus, X } from "lucide-react"

import { PlaceSearch } from "@/components/shared/PlaceSearch"
import { formatPOICategory } from "@/lib/poiPresentation"
import type { AppMode, RouteType } from "@/types/route"

import { MAX_ROUTE_WAYPOINTS } from "./constants"
import { SectionLabel } from "./SectionLabel"
import type { StopDraft } from "./types"

interface CategoryPanelProps {
  appMode: AppMode
  selectedCategories: string[]
  availableCategories: string[]
  disabled: boolean
  onClearCategories: () => void
  onToggleCategory: (category: string) => void
}

export function CategoryPanel({
  appMode,
  selectedCategories,
  availableCategories,
  disabled,
  onClearCategories,
  onToggleCategory,
}: CategoryPanelProps): JSX.Element | null {
  if (appMode !== "explorer") return null

  return (
    <div className="mb-4 animate-rise-in">
      <div className="flex items-center justify-between mb-2">
        <SectionLabel>Categories</SectionLabel>
        {selectedCategories.length > 0 && (
          <button
            type="button"
            onClick={onClearCategories}
            className="text-[11px] transition-colors"
            style={{ color: "var(--red)" }}
          >
            Clear
          </button>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {availableCategories.map((category) => {
          const active = selectedCategories.includes(category)
          return (
            <button
              key={category}
              type="button"
              disabled={disabled}
              onClick={() => onToggleCategory(category)}
              className="rounded-full border px-3 py-1.5 text-xs font-medium transition-all disabled:opacity-40"
              style={{
                background: active ? "var(--red)" : "transparent",
                borderColor: active ? "var(--red)" : "var(--border-mid)",
                color: active ? "#fff" : "var(--fg-muted)",
              }}
            >
              {formatPOICategory(category)}
            </button>
          )
        })}
      </div>
    </div>
  )
}

interface StopsPanelProps {
  routeType: RouteType
  stops: StopDraft[]
  disabled: boolean
  onAddStop: () => void
  onRemoveStop: (idx: number) => void
  onStopQueryChange: (idx: number, query: string) => void
  onStopSelected: (idx: number, lng: number, lat: number, label: string) => void
}

export function StopsPanel({
  routeType,
  stops,
  disabled,
  onAddStop,
  onRemoveStop,
  onStopQueryChange,
  onStopSelected,
}: StopsPanelProps): JSX.Element | null {
  if (routeType !== "loop") return null

  return (
    <div className="mb-4 animate-rise-in">
      <div className="flex items-center justify-between mb-2">
        <SectionLabel>Stops</SectionLabel>
        <button
          type="button"
          onClick={onAddStop}
          disabled={disabled || stops.length >= MAX_ROUTE_WAYPOINTS}
          className="flex items-center gap-1 text-[11px] transition-colors disabled:opacity-40"
          style={{ color: "var(--red)" }}
        >
          <Plus size={11} />
          Add Stop
        </button>
      </div>

      {stops.length === 0 ? (
        <p className="text-xs leading-relaxed" style={{ color: "var(--fg-faint)" }}>
          Add up to {MAX_ROUTE_WAYPOINTS} stops before generating a loop route.
        </p>
      ) : (
        <div className="flex flex-col gap-2.5">
          {stops.map((stop, idx) => (
            <div key={idx} className="rounded-xl p-3" style={{ background: "var(--app-card)", border: "1px solid var(--border-mid)" }}>
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] uppercase tracking-widest font-semibold" style={{ color: "var(--fg-faint)" }}>
                  Stop {idx + 1}
                </span>
                <button
                  type="button"
                  onClick={() => onRemoveStop(idx)}
                  disabled={disabled}
                  className="flex items-center gap-1 text-[11px] transition-colors disabled:opacity-40"
                  style={{ color: "var(--fg-muted)" }}
                >
                  <X size={11} />
                  Remove
                </button>
              </div>
              <PlaceSearch
                query={stop.query}
                onQueryChange={(query) => onStopQueryChange(idx, query)}
                onPlaceSelected={(lng, lat, label) => onStopSelected(idx, lng, lat, label)}
                placeholder="Search stop..."
                disabled={disabled}
              />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

interface POIPanelProps extends CategoryPanelProps, StopsPanelProps {}

export function POIPanel(props: POIPanelProps): JSX.Element {
  return (
    <>
      <CategoryPanel
        appMode={props.appMode}
        selectedCategories={props.selectedCategories}
        availableCategories={props.availableCategories}
        disabled={props.disabled}
        onClearCategories={props.onClearCategories}
        onToggleCategory={props.onToggleCategory}
      />
      <StopsPanel
        routeType={props.routeType}
        stops={props.stops}
        disabled={props.disabled}
        onAddStop={props.onAddStop}
        onRemoveStop={props.onRemoveStop}
        onStopQueryChange={props.onStopQueryChange}
        onStopSelected={props.onStopSelected}
      />
    </>
  )
}
