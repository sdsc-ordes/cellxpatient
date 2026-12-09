import { Vitessce } from "vitessce"
import { useCallback, useEffect, useRef, useState } from "react"
import "./App.css"
import {
  refreshSampleSetsFunction,
  withAppliedGroups,
} from "./plugins/sampleSetsRefresh.js"
import { sampleGroupBuilderPlugin } from "./plugins/sampleGroupBuilder.jsx"
import { tabsPlugin } from "./plugins/tabsPlugin.js"
import { cellTypeCountsPlugin } from "./plugins/cellTypeCountsPlugin.js"
import { setClxptMicronsPerUnit, setClxptSetOrder } from "../patches/helpers.js"

// Module-level constants, so Vitessce receives stable references.
const pluginViewTypes = [
  sampleGroupBuilderPlugin,
  tabsPlugin,
  cellTypeCountsPlugin,
]
const pluginAsyncFunctions = [refreshSampleSetsFunction]

function resolveDataUrls(config) {
  const resolvedConfig = structuredClone(config)

  for (const dataset of resolvedConfig.datasets ?? []) {
    for (const file of dataset.files ?? []) {
      if (file.url) {
        file.url = new URL(file.url, window.location.origin).href
      }
    }
  }

  return resolvedConfig
}

export default function App() {
  const [config, setConfig] = useState(null)
  const [error, setError] = useState(null)
  const [vitessceHeight, setVitessceHeight] = useState(null)
  const [followWindow, setFollowWindow] = useState(false)
  const [gridHeight, setGridHeight] = useState(null)
  const [validateConfig, setValidateConfig] = useState(true)
  const [closedCount, setClosedCount] = useState(0)

  const wrapperRef = useRef(null)
  const fullConfig = useRef(null)
  const liveConfig = useRef(null)
  const restoreCount = useRef(0)

  // First config Vitessce emits lists every view with its uid
  const onConfigChange = useCallback((next) => {
    if (!fullConfig.current) fullConfig.current = next
    liveConfig.current = next
    const open = new Set(next.layout.map((view) => view.uid))
    setClosedCount(
      fullConfig.current.layout.filter((view) => !open.has(view.uid)).length,
    )
  }, [])

  // Vitessce cannot reopen closed view: remount it on live config, which
  // keeps selections, with every view back at its original place
  function restorePanels() {
    const live = liveConfig.current
    const full = fullConfig.current
    const liveViews = new Map(live.layout.map((view) => [view.uid, view]))
    const layout = full.layout.map((view) => ({
      ...(liveViews.get(view.uid) ?? view),
      x: view.x,
      y: view.y,
      w: view.w,
      h: view.h,
    }))
    restoreCount.current += 1
    // New uid makes Vitessce remount
    const restored = withAppliedGroups({
      ...live,
      layout,
      uid: `${full.uid}-restored-${restoreCount.current}`,
    })
    liveConfig.current = restored
    setClosedCount(0)
    // Emitted config can fail schema (spatial view writes alpha into
    // colours in place); Vitessce allows skipping validation for it
    setValidateConfig(false)
    setConfig(restored)
  }

  // Load configuration and choose the initial Vitessce height.
  useEffect(() => {
    fetch("/api/config")
      .then((response) => {
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`)
        }

        return response.json()
      })
      .then((data) => {
        // Options for patches, kept out of config Vitessce reads
        const { clxptOptions = {}, ...vitessceConfig } = data.config
        setClxptMicronsPerUnit(clxptOptions.micronsPerUnit)
        setClxptSetOrder(clxptOptions.setOrder)
        setConfig(resolveDataUrls(vitessceConfig))

        const initialHeight = data.height ?? window.innerHeight
        setVitessceHeight(initialHeight)
        setFollowWindow(data.height == null)
      })
      .catch(setError)
  }, [])

  // Without fixed height from config, follow window height on resize
  useEffect(() => {
    if (!followWindow) return

    const onResize = () => setVitessceHeight(window.innerHeight)
    window.addEventListener("resize", onResize)

    return () => window.removeEventListener("resize", onResize)
  }, [followWindow])

  // Keep the wrapper height synchronized with the actual Vitessce grid height
  useEffect(() => {
    if (!config || !wrapperRef.current) return

    let observer

    const frame = requestAnimationFrame(() => {
      const grid = wrapperRef.current?.querySelector(".react-grid-layout")

      if (!grid) return

      // Initial measured grid height.
      setGridHeight(grid.getBoundingClientRect().height)

      // Follow subsequent height changes caused by resizing grid items.
      observer = new ResizeObserver(([entry]) => {
        setGridHeight(entry.contentRect.height)
      })

      observer.observe(grid)
    })

    return () => {
      cancelAnimationFrame(frame)
      observer?.disconnect()
    }
  }, [config])

  if (error) {
    return <div>Error loading config: {error.message}</div>
  }

  if (!config || vitessceHeight === null) {
    return <div>Loading configuration...</div>
  }

  return (
    <div
      ref={wrapperRef}
      className="vitessce-wrapper"
      style={{
        height: `${gridHeight ?? vitessceHeight}px`,
      }}
    >
      <Vitessce
        config={config}
        height={vitessceHeight}
        theme="dark"
        pluginViewTypes={pluginViewTypes}
        pluginAsyncFunctions={pluginAsyncFunctions}
        onConfigChange={onConfigChange}
        validateConfig={validateConfig}
      />
      {closedCount > 0 && (
        <button
          type="button"
          className="clxpt-restore-panels"
          title="Reopen closed panels; selections are kept, data reloads"
          onClick={restorePanels}
        >
          {closedCount === 1
            ? "Restore closed panel"
            : `Restore ${closedCount} closed panels`}
        </button>
      )}
    </div>
  )
}
