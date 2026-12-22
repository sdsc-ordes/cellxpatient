import { PluginViewType } from "vitessce"

import { SampleGroupBuilderSubscriber } from "./sampleGroupBuilder.jsx"
import { COORDINATION_TYPES } from "./sampleGroupBuilderConstants.js"

// Kept apart from the component file: React Fast Refresh needs component
// files to export only components.
export const sampleGroupBuilderPlugin = new PluginViewType(
  "sampleGroupBuilder",
  SampleGroupBuilderSubscriber,
  COORDINATION_TYPES,
)
