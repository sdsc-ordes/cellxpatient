/**
 * Functions called by Vitessce patches (patches.js).
 *
 * plugin.js imports them into Vitessce's own files, so logic stays readable
 * here and each replacement stays short. Names start with `clxpt` or
 * `Clxpt`, as they share module scope with Vitessce's names. Import only
 * React here, which Vitessce shares.
 */

import { createElement as h, useEffect, useRef } from "react"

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

// Chip row height, including margins, 3 px gap and thin scrollbar (10 px in
// Chrome); virtualised table below needs it
const GENE_CHIPS_HEIGHT = 39

const CHIP_STYLE = {
  display: "inline-flex",
  alignItems: "center",
  flex: "0 0 auto",
  height: 22,
  marginRight: 4,
  padding: "0 2px 0 8px",
  border: "1px solid currentColor",
  borderRadius: 11,
  fontSize: 12,
  opacity: 0.85,
}

const CHIP_BUTTON_STYLE = {
  border: 0,
  padding: "0 4px",
  background: "none",
  color: "inherit",
  font: "inherit",
  cursor: "pointer",
}

/**
 * Tell whether gene list shows chip row.
 *
 * Parameters:
 * -----------
 * enabled: boolean
 *   Whether gene list allows several genes.
 * selection: string[] | null
 *   Selected genes.
 *
 * Returns:
 * --------
 * shown: boolean
 *   True when several genes are allowed and at least one is selected.
 */
function showsGeneChips(enabled, selection) {
  return !!enabled && Array.isArray(selection) && selection.length > 0
}

/**
 * Height chip row takes from gene list's table.
 *
 * Parameters:
 * -----------
 * enabled: boolean
 *   Whether gene list allows several genes.
 * selection: string[] | null
 *   Selected genes.
 *
 * Returns:
 * --------
 * height: number
 *   Chip row height in pixels, or 0 when row is hidden.
 */
export function clxptGeneChipsHeight(enabled, selection) {
  return showsGeneChips(enabled, selection) ? GENE_CHIPS_HEIGHT : 0
}

/**
 * Row of selected genes above gene list's table, each with button removing
 * it, plus Clear; list itself only shades selected rows.
 *
 * Plain function without hooks, so patch calls it directly. Each x uses
 * list's own setter, which also colours cells by genes; Clear uses one that
 * leaves colour encoding alone.
 *
 * Parameters:
 * -----------
 * props: object
 *   enabled (boolean, several genes allowed), selection (string[] | null),
 *   setSelection and clearSelection (functions), labels (Map of gene labels,
 *   optional) and cleanId (function normalising gene ID for label lookup).
 *
 * Returns:
 * --------
 * row: React element | null
 *   Chip row, or null when hidden.
 */
export function ClxptGeneChips({
  enabled,
  selection,
  setSelection,
  clearSelection,
  labels,
  cleanId,
}) {
  if (!showsGeneChips(enabled, selection)) return null
  const chips = selection.map((gene) => {
    const label = labels?.get(gene) || labels?.get(cleanId(gene)) || gene
    const remaining = selection.filter((other) => other !== gene)
    return h(
      "span",
      { key: gene, style: CHIP_STYLE, title: label },
      label,
      h(
        "button",
        {
          type: "button",
          style: CHIP_BUTTON_STYLE,
          "aria-label": `Remove ${label} from selection`,
          onClick: () => setSelection(remaining.length ? remaining : null),
        },
        "\u00d7",
      ),
    )
  })
  const clear = h(
    "button",
    {
      key: "clear",
      type: "button",
      style: { ...CHIP_STYLE, ...CHIP_BUTTON_STYLE, padding: "0 8px" },
      title: "Deselect all genes",
      onClick: () => clearSelection(),
    },
    "Clear",
  )
  return h(
    "div",
    {
      style: {
        display: "flex",
        // Chips at top, so scrollbar fills space below instead of covering them
        alignItems: "flex-start",
        height: GENE_CHIPS_HEIGHT,
        overflowX: "auto",
        overflowY: "hidden",
        scrollbarWidth: "thin",
        whiteSpace: "nowrap",
        boxSizing: "border-box",
        padding: "4px 4px 0",
      },
    },
    clear,
    ...chips,
  )
}

const SET_BUTTON_STYLE = { fontSize: 12, lineHeight: "20px" }

/**
 * All and None buttons ahead of Cell Sets' set operation buttons.
 *
 * All ticks every set of hierarchy last ticked (or first one), as clicking
 * its name does; None clears selection, which Vitessce has no gesture for.
 * Plain function without hooks, so patch calls it directly.
 *
 * Parameters:
 * -----------
 * props: object
 *   sets (cell set tree), selection (selected set paths), onCheckLevel
 *   (Vitessce's handler ticking one hierarchy level) and setSelection
 *   (selection setter).
 *
 * Returns:
 * --------
 * buttons: React element[]
 *   Keyed All and None buttons.
 */
export function ClxptSetButtons({
  sets,
  selection,
  onCheckLevel,
  setSelection,
}) {
  const names = (sets?.tree || []).map((node) => node.name)
  // Hierarchy of last ticked set of dataset's own (ticks append; lasso
  // selections ignored), else first one
  const ticked = (selection || [])
    .map((path) => path[0])
    .filter((name) => names.includes(name))
  const hierarchy = ticked.length ? ticked[ticked.length - 1] : names[0]
  const none = !selection?.length
  return [
    h(
      "button",
      {
        key: "all",
        type: "button",
        style: SET_BUTTON_STYLE,
        title: `Select all of ${hierarchy}`,
        disabled: !hierarchy || !onCheckLevel,
        onClick: () => onCheckLevel(hierarchy, 1),
      },
      "All",
    ),
    h(
      "button",
      {
        key: "none",
        type: "button",
        style: { ...SET_BUTTON_STYLE, opacity: none ? 0.4 : 1 },
        title: "Deselect all sets",
        disabled: none || !setSelection,
        onClick: () => setSelection([]),
      },
      "None",
    ),
  ]
}

let micronsPerUnit = null

/**
 * Store config's microns per world unit for spatial view's scale bar.
 *
 * Beta spatial view reads one world unit as 1 µm, while stores use image
 * pixels, so bar length comes from this value and bar is hidden without it.
 *
 * Parameters:
 * -----------
 * value: number | undefined
 *   Microns per world unit; anything but positive number clears it.
 */
export function setClxptMicronsPerUnit(value) {
  micronsPerUnit = typeof value === "number" && value > 0 ? value : null
}

// Microns per world unit for scale bar, or null when config gives none
export function clxptMicronsPerUnit() {
  return micronsPerUnit
}

let setOrder = null

/**
 * Store config's set order: set names in palette order, keyed by hierarchy.
 *
 * Parameters:
 * -----------
 * value: object | undefined
 *   Set names per hierarchy name; anything but object clears it.
 */
export function setClxptSetOrder(value) {
  setOrder = value && typeof value === "object" ? value : null
}

/**
 * Pick palette slot of first-level set: its position in config's set order
 * when listed there, else Vitessce's own index among sets present.
 *
 * Parameters:
 * -----------
 * parentPath: array
 *   Path of set's parent, hierarchy name first.
 * name: string
 *   Set name.
 * index: number
 *   Vitessce's index of set among its siblings.
 *
 * Returns:
 * --------
 * slot: number
 *   Palette slot, before Vitessce wraps it to palette length.
 */
export function clxptSetColourIndex(parentPath, name, index) {
  const names = parentPath.length === 1 ? setOrder?.[parentPath[0]] : null
  const position = Array.isArray(names) ? names.indexOf(name) : -1
  return position >= 0 ? position : index
}

const SCALE_BAR_COLOUR = [0, 0, 0]
const SCALE_BAR_BOX = [255, 255, 255, 110]
// Box margin around bar and label, and label glyph size, in screen pixels
const SCALE_BAR_PADDING = 8
const SCALE_BAR_LABEL_SIZE = 12
const SCALE_BAR_CHAR_WIDTH = 0.6 * SCALE_BAR_LABEL_SIZE

/**
 * Redraw Viv's scale bar layers (bar, two end ticks, label) dark on light
 * box, readable on dark and light images alike.
 *
 * Box is copy of bar's line layer, as thick as box is tall, since patch has
 * no polygon layer class at hand; extents come from layers' own data.
 *
 * Parameters:
 * -----------
 * layers: array
 *   Viv's [bar, left tick, right tick, label] layers.
 *
 * Returns:
 * --------
 * layers: array
 *   Box layer, then recoloured bar, ticks and label.
 */
export function clxptScaleBarLayers(layers) {
  const [bar, leftTick, rightTick, label] = layers
  // Label is sized in world units scaled by 2^-zoom: one screen pixel
  const pixel = label.props.sizeScale
  const [[barLeft], [barRight]] = bar.props.data[0]
  const tickTop = Math.min(...leftTick.props.data[0].map((point) => point[1]))
  const { text, position } = label.props.data[0]
  const halfText = (text.length * SCALE_BAR_CHAR_WIDTH * pixel) / 2
  const pad = SCALE_BAR_PADDING * pixel
  const left = Math.min(barLeft, position[0] - halfText) - pad
  const right = Math.max(barRight, position[0] + halfText) + pad
  const top = tickTop - pad
  const bottom = position[1] + (SCALE_BAR_LABEL_SIZE / 2) * pixel + pad
  const middle = (top + bottom) / 2
  return [
    bar.clone({
      id: `${bar.id}-box`,
      data: [
        [
          [left, middle],
          [right, middle],
        ],
      ],
      getWidth: (bottom - top) / pixel,
      getColor: SCALE_BAR_BOX,
    }),
    ...[bar, leftTick, rightTick].map((line) =>
      line.clone({ getColor: SCALE_BAR_COLOUR }),
    ),
    label.clone({ getColor: [...SCALE_BAR_COLOUR, 255] }),
  ]
}
