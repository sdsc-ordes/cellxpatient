import { PluginViewType } from "vitessce"

import { CellTypeCounts } from "./cellTypeCounts.jsx"
import { COUNTS_COORDINATION_TYPES } from "./cellTypeCountsTypes.js"

export const cellTypeCountsPlugin = new PluginViewType(
  "clxptCellTypeCounts",
  CellTypeCounts,
  COUNTS_COORDINATION_TYPES,
)
