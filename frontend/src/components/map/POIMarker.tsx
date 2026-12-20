import { memo, useEffect } from "react"
import maplibregl from "maplibre-gl"
import type { POI } from "@/types/poi"
import { getPOICategoryColor } from "@/lib/poiPresentation"

interface POIMarkerProps {
  map: maplibregl.Map
  poi: POI
  index: number
  isSelected: boolean
  onSelect: (id: string) => void
}

export const POIMarker = memo(function POIMarker({ map, poi, index, isSelected, onSelect }: POIMarkerProps): null {
  useEffect(() => {
    const color = getPOICategoryColor(poi.category)
    const markerColor = isSelected ? "#c0271e" : color

    const el = document.createElement("button")
    el.type = "button"
    el.setAttribute("aria-label", `Place ${index + 1}, ${poi.name}`)
    el.setAttribute("aria-pressed", String(isSelected))
    el.style.cssText = `
      width: 42px; height: 42px;
      border: none;
      background: transparent;
      padding: 0;
      display: flex; align-items: center; justify-content: center;
      cursor: pointer;
      z-index: ${isSelected ? 10 : 1};
    `

    const markerBody = document.createElement("span")
    markerBody.style.cssText = `
      width: 32px; height: 32px;
      border-radius: 50%;
      border: 2.5px solid white;
      background: ${markerColor};
      color: white;
      font-size: 11px;
      font-weight: 700;
      font-family: 'DM Sans', sans-serif;
      display: flex; align-items: center; justify-content: center;
      box-shadow: 0 2px 14px ${markerColor}80;
      transform: ${isSelected ? "scale(1.25)" : "scale(1)"};
      transition: transform 0.18s ease, box-shadow 0.18s ease;
      pointer-events: none;
    `
    markerBody.textContent = String(index + 1)
    el.appendChild(markerBody)

    const onClick = (e: MouseEvent): void => {
      e.stopPropagation()
      onSelect(poi.id)
    }
    el.addEventListener("click", onClick)

    const marker = new maplibregl.Marker({ element: el, anchor: "center" })
      .setLngLat([poi.lng, poi.lat])
      .addTo(map)

    return () => {
      el.removeEventListener("click", onClick)
      marker.remove()
    }
  }, [map, poi.category, poi.id, poi.lat, poi.lng, poi.name, index, onSelect, isSelected])

  return null
})
