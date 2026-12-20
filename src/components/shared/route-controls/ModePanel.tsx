import { ArrowRight, Bike, Compass, Footprints, RotateCcw, Zap } from "lucide-react"

import type { AppMode, RouteType, TransportMode } from "@/types/route"

import { MAX_CYCLE_KM, MAX_WALK_KM, MIN_DISTANCE_KM } from "./constants"
import { SectionLabel } from "./SectionLabel"

function TransportBtn({ active, icon: Icon, label, onClick, disabled }: {
  active: boolean; icon: React.ElementType; label: string; onClick: () => void; disabled: boolean
}): JSX.Element {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="flex-1 flex items-center justify-center gap-2 py-2.5 rounded-lg border text-sm font-medium transition-all duration-150 disabled:opacity-40 disabled:cursor-not-allowed"
      style={{
        background: active ? "var(--red)" : "transparent",
        borderColor: active ? "var(--red)" : "var(--border-mid)",
        color: active ? "#fff" : "var(--fg-muted)",
      }}
    >
      <Icon size={15} />
      {label}
    </button>
  )
}

interface ModePanelProps {
  appMode: AppMode
  transport: TransportMode
  distanceKm: number
  disabled: boolean
  onAppModeChange: (mode: AppMode) => void
  onTransportChange: (transport: TransportMode, distanceKm: number) => void
}

export function ModePanel({
  appMode,
  transport,
  distanceKm,
  disabled,
  onAppModeChange,
  onTransportChange,
}: ModePanelProps): JSX.Element {
  return (
    <>
      <div className="flex gap-2 mb-4">
        {(["fitness", "explorer"] as AppMode[]).map((m) => (
          <button
            key={m}
            type="button"
            disabled={disabled}
            onClick={() => {
              if (m === appMode) return
              onAppModeChange(m)
            }}
            className="mode-tab inline-flex items-center justify-center gap-1.5 border disabled:opacity-40 disabled:cursor-not-allowed"
            style={{
              background: appMode === m ? "var(--red)" : "transparent",
              color: appMode === m ? "#fff" : "var(--fg-muted)",
              borderColor: appMode === m ? "var(--red)" : "var(--border-mid)",
            }}
          >
            {m === "fitness" ? <Zap size={15} /> : <Compass size={15} />}
            {m === "fitness" ? "Fitness" : "Explorer"}
          </button>
        ))}
      </div>

      <div className="mb-4">
        <SectionLabel>Transport</SectionLabel>
        <div className="flex gap-2">
          <TransportBtn
            active={transport === "walk"}
            icon={Footprints}
            label="Walk"
            disabled={disabled}
            onClick={() => {
              onTransportChange("walk", Math.max(MIN_DISTANCE_KM, Math.min(distanceKm, MAX_WALK_KM)))
            }}
          />
          <TransportBtn
            active={transport === "cycle"}
            icon={Bike}
            label="Cycle"
            disabled={disabled}
            onClick={() => {
              onTransportChange("cycle", Math.max(MIN_DISTANCE_KM, Math.min(distanceKm, MAX_CYCLE_KM)))
            }}
          />
        </div>
      </div>
    </>
  )
}

interface RouteTypePanelProps {
  routeType: RouteType
  disabled: boolean
  onRouteTypeChange: (routeType: RouteType) => void
}

export function RouteTypePanel({
  routeType,
  disabled,
  onRouteTypeChange,
}: RouteTypePanelProps): JSX.Element {
  return (
    <div className="mb-5">
      <SectionLabel>Route Type</SectionLabel>
      <div className="flex gap-2">
        {([["loop", "Loop", RotateCcw], ["a2b", "A → B", ArrowRight]] as const).map(([val, lbl, Icon]) => (
          <button
            key={val}
            type="button"
            disabled={disabled}
            onClick={() => onRouteTypeChange(val)}
            className="flex-1 flex items-center justify-center gap-2 py-2.5 rounded-lg border text-sm font-medium transition-all duration-150 disabled:opacity-40 disabled:cursor-not-allowed"
            style={{
              background: routeType === val ? "var(--red)" : "transparent",
              borderColor: routeType === val ? "var(--red)" : "var(--border-mid)",
              color: routeType === val ? "#fff" : "var(--fg-muted)",
            }}
          >
            <Icon size={15} />
            {lbl}
          </button>
        ))}
      </div>
    </div>
  )
}
