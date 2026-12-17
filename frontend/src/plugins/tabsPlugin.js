import { PluginViewType } from "vitessce"

import { Tabs } from "./tabs.jsx"

// Not exported by "vitessce": "view internals" patch exports it
import { componentCoordinationTypes } from "clxpt-vitessce-internals"

// Views offered as tabs; scatterplot would need its scopes read from props
const TAB_VIEW_TYPES = ["dotPlot", "obsSetFeatureValueDistribution"]

// Tab view needs every coordination type its tabs use
const TAB_COORDINATION_TYPES = [
  ...new Set(
    TAB_VIEW_TYPES.flatMap((name) => componentCoordinationTypes[name] ?? []),
  ),
]

export const tabsPlugin = new PluginViewType(
  "clxptTabs",
  Tabs,
  TAB_COORDINATION_TYPES,
)
