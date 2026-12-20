import { Slider } from "@/components/ui/slider"
import type { AppMode, RouteType, TransportMode } from "@/types/route"

import {
  MAX_CYCLE_DURATION,
  MAX_CYCLE_KM,
  MAX_WALK_DURATION,
  MAX_WALK_KM,
  MIN_DISTANCE_KM,
  MIN_DURATION,
} from "./constants"
import { SectionLabel } from "./SectionLabel"
import type { ExplorerTargetMode } from "./types"

interface DistancePanelProps {
  appMode: AppMode
  routeType: RouteType
  transport: TransportMode
  explorerTargetMode: ExplorerTargetMode
  distanceKm: number
  durationMin: number
  disabled: boolean
  onDistanceChange: (distanceKm: number) => void
  onDurationChange: (durationMin: number) => void
  onExplorerTargetModeChange: (mode: ExplorerTargetMode) => void
}

export function DistancePanel({
  appMode,
  routeType,
  transport,
  explorerTargetMode,
  distanceKm,
  durationMin,
  disabled,
  onDistanceChange,
  onDurationChange,
  onExplorerTargetModeChange,
}: DistancePanelProps): JSX.Element | null {
  const maxKm = transport === "walk" ? MAX_WALK_KM : MAX_CYCLE_KM
  const maxDuration = transport === "walk" ? MAX_WALK_DURATION : MAX_CYCLE_DURATION

  if (routeType === "loop" && appMode === "fitness") {
    return (
      <div className="mb-4">
        <div className="flex items-center justify-between mb-2">
          <SectionLabel>Distance</SectionLabel>
          <span className="text-sm font-semibold tabular-nums" style={{ color: "var(--fg)" }}>
            {distanceKm.toFixed(1)} km
          </span>
        </div>
        <Slider
          min={MIN_DISTANCE_KM}
          max={maxKm}
          step={0.5}
          value={[distanceKm]}
          disabled={disabled}
          onValueChange={(v) => {
            const val = v[0]
            if (val !== undefined) onDistanceChange(val)
          }}
        />
        <div className="flex justify-between mt-1 text-[10px]" style={{ color: "var(--fg-faint)" }}>
          <span>{MIN_DISTANCE_KM} km</span><span>{maxKm} km</span>
        </div>
      </div>
    )
  }

  if (appMode === "explorer" && routeType === "loop") {
    return (
      <div className="mb-4 animate-rise-in">
        <div className="flex items-center justify-between mb-2">
          <SectionLabel>Target By</SectionLabel>
          <span className="text-[11px]" style={{ color: "var(--fg-faint)" }}>
            Choose one
          </span>
        </div>
        <div className="flex gap-2 mb-4">
          {([
            ["distance", "Distance"],
            ["time", "Time"],
          ] as const).map(([value, label]) => (
            <button
              key={value}
              type="button"
              disabled={disabled}
              onClick={() => onExplorerTargetModeChange(value)}
              className="flex-1 flex items-center justify-center gap-2 py-2.5 rounded-lg border text-sm font-medium transition-all duration-150 disabled:opacity-40 disabled:cursor-not-allowed"
              style={{
                background: explorerTargetMode === value ? "var(--red)" : "transparent",
                borderColor: explorerTargetMode === value ? "var(--red)" : "var(--border-mid)",
                color: explorerTargetMode === value ? "#fff" : "var(--fg-muted)",
              }}
            >
              {label}
            </button>
          ))}
        </div>

        {explorerTargetMode === "distance" ? (
          <div className="animate-rise-in">
            <div className="flex items-center justify-between mb-2">
              <SectionLabel>Distance</SectionLabel>
              <span className="text-sm font-semibold tabular-nums" style={{ color: "var(--fg)" }}>
                {distanceKm.toFixed(1)} km
              </span>
            </div>
            <Slider
              min={MIN_DISTANCE_KM}
              max={maxKm}
              step={0.5}
              value={[distanceKm]}
              disabled={disabled}
              onValueChange={(v) => {
                const val = v[0]
                if (val !== undefined) onDistanceChange(val)
              }}
            />
            <div className="flex justify-between mt-1 text-[10px]" style={{ color: "var(--fg-faint)" }}>
              <span>{MIN_DISTANCE_KM} km</span><span>{maxKm} km</span>
            </div>
          </div>
        ) : (
          <div className="animate-rise-in">
            <div className="flex items-center justify-between mb-2">
              <SectionLabel>Duration</SectionLabel>
              <span className="text-sm font-semibold tabular-nums" style={{ color: "var(--fg)" }}>
                {durationMin >= 60 ? `${Math.floor(durationMin / 60)}h${durationMin % 60 ? ` ${durationMin % 60}m` : ""}` : `${durationMin}m`}
              </span>
            </div>
            <Slider
              min={MIN_DURATION[transport]}
              max={maxDuration}
              step={1}
              value={[durationMin]}
              disabled={disabled}
              onValueChange={(v) => {
                const val = v[0]
                if (val !== undefined) onDurationChange(val)
              }}
            />
            <div className="flex justify-between mt-1 text-[10px]" style={{ color: "var(--fg-faint)" }}>
              <span>{MIN_DURATION[transport]} min</span><span>{Math.floor(maxDuration / 60)} hr</span>
            </div>
          </div>
        )}
      </div>
    )
  }

  return null
}
