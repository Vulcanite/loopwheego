import { useCallback, useState, type Dispatch, type SetStateAction } from "react"

import type { SheetState } from "@/components/mobile/BottomSheet"
import type { SuggestedPlace } from "@/types/place"

export type ExplorerViewport = {
  west: number
  south: number
  east: number
  north: number
  zoom: number
}

export function useMapState(): {
  startLocation: [number, number] | null
  setStartLocation: (location: [number, number] | null) => void
  explorerViewport: ExplorerViewport | null
  setExplorerViewport: (viewport: ExplorerViewport | null) => void
  fitTrigger: number
  bumpFitTrigger: () => void
  sheetState: SheetState
  setSheetState: (state: SheetState) => void
  isExplorerBrowseOpen: boolean
  setIsExplorerBrowseOpen: Dispatch<SetStateAction<boolean>>
  explorerPreviewCategories: string[]
  setExplorerPreviewCategories: Dispatch<SetStateAction<string[]>>
  cachedExplorerPlaces: SuggestedPlace[]
  setCachedExplorerPlaces: (places: SuggestedPlace[]) => void
  selectedExplorerCategories: string[]
  setSelectedExplorerCategories: (categories: string[]) => void
  resetExplorerUi: () => void
} {
  const [startLocation, setStartLocation] = useState<[number, number] | null>(null)
  const [explorerViewport, setExplorerViewport] = useState<ExplorerViewport | null>(null)
  const [fitTrigger, setFitTrigger] = useState(0)
  const [sheetState, setSheetState] = useState<SheetState>("idle")
  const [isExplorerBrowseOpen, setIsExplorerBrowseOpen] = useState(false)
  const [explorerPreviewCategories, setExplorerPreviewCategories] = useState<string[]>(["monuments"])
  const [cachedExplorerPlaces, setCachedExplorerPlaces] = useState<SuggestedPlace[]>([])
  const [selectedExplorerCategories, setSelectedExplorerCategories] = useState<string[]>([])

  const bumpFitTrigger = useCallback(() => {
    setFitTrigger((n) => n + 1)
  }, [])

  const resetExplorerUi = useCallback(() => {
    setIsExplorerBrowseOpen(false)
    setExplorerViewport(null)
    setSheetState("controls")
  }, [])

  return {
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
  }
}
