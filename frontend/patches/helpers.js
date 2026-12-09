/**
 * Functions called by Vitessce patches (patches.js).
 *
 * plugin.js imports them into Vitessce's own files, so logic stays readable
 * here and each replacement stays short. Names start with `clxpt` or
 * `Clxpt`, as they share module scope with Vitessce's names. Import only
 * React here, which Vitessce shares.
 */

import { useEffect, useRef } from "react"

/**
 * Tell whether segmentation channel colours its cells by selected genes.
 *
 * Parameters:
 * -----------
 * values: object | undefined
 *   Channel's coordination values.
 *
 * Returns:
 * --------
 * geneColoured: boolean
 *   True when channel uses gene colouring with at least one gene selected.
 */
function isGeneColoured(values) {
  return (
    values?.obsColorEncoding === "geneSelection" &&
    values.featureSelection?.length > 0
  )
}

/**
 * Hook filling segmentation channels when they switch to gene colouring and
 * unfilling them when they switch away.
 *
 * Gene colouring needs filled cells to be readable; outlines suit sets.
 * Acting on switches only leaves Filled ticked or unticked by hand until
 * next switch, and keeps initial config.
 *
 * Parameters:
 * -----------
 * channelCoordination: array
 *   Spatial view's [values, setters], each keyed by layer then channel scope.
 */
export function useClxptAutoFill(channelCoordination) {
  const [values, setters] = channelCoordination
  const previous = useRef({})
  useEffect(() => {
    for (const layer of Object.keys(values || {})) {
      for (const channel of Object.keys(values[layer] || {})) {
        const key = `${layer}/${channel}`
        const now = isGeneColoured(values[layer][channel])
        const before = previous.current[key]
        previous.current[key] = now
        if (before === undefined || before === now) continue
        setters?.[layer]?.[channel]?.setSpatialSegmentationFilled?.(now)
      }
    }
  })
}
