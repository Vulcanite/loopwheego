import type { SuggestedPlace } from "@/types/place"

export function haversineMeters(a: SuggestedPlace, b: SuggestedPlace): number {
  const r = 6371000
  const p1 = (a.lat * Math.PI) / 180
  const p2 = (b.lat * Math.PI) / 180
  const dLat = ((b.lat - a.lat) * Math.PI) / 180
  const dLng = ((b.lng - a.lng) * Math.PI) / 180
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dLng / 2) ** 2
  return 2 * r * Math.asin(Math.min(1, Math.sqrt(h)))
}

export function selectDistributedPlaces(places: SuggestedPlace[], limit: number): SuggestedPlace[] {
  if (places.length <= limit) return places
  const sorted = [...places].sort((a, b) => a.name.localeCompare(b.name))
  const selected: SuggestedPlace[] = [sorted[0]]
  let remaining = sorted.slice(1)

  while (selected.length < limit && remaining.length > 0) {
    let bestIdx = 0
    let bestScore = -1

    remaining.forEach((candidate, idx) => {
      const score = Math.min(...selected.map((picked) => haversineMeters(candidate, picked)))
      if (score > bestScore) {
        bestScore = score
        bestIdx = idx
      }
    })

    selected.push(remaining[bestIdx] as SuggestedPlace)
    remaining = remaining.filter((_, idx) => idx !== bestIdx)
  }

  return selected
}
