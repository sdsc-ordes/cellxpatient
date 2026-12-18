/**
 * Patches applied to Vitessce's dist code by plugin.js.
 *
 * Each `find` must occur exactly once across `vitessce` dist files. Minified
 * names in `find` change with each Vitessce version. Optional `imports` lists
 * helpers.js functions that `replace` calls. Document each patch in
 * docs/vitessce-documentation/vitessce-patches.md, with readable string to
 * find it again after upgrade.
 */

// Height of one gene row in dot plot, in pixels
const DOT_PLOT_ROW_HEIGHT = 20

// Layer controller row width below which slider moves under label, in pixels
const LAYER_ROW_WRAP_WIDTH = 300

export const PATCHES = [
  {
    // Internals for plugins (Ua useLoaders, jg useMatchingLoader, JD
    // useAsyncFunction, Ha TitleInfo, Io coordination types per view type, Cb
    // useObsSetsData, pl useReady, eg useUrls, qA mergeObsSets), imported as
    // "clxpt-vitessce-internals"
    name: "view internals",
    find: "export {\n  SUt as $,",
    replace:
      "export {\n  Ua as useLoaders, jg as useMatchingLoader, " +
      "JD as useAsyncFunction, Ha as TitleInfo, " +
      "Io as componentCoordinationTypes, Cb as useObsSetsData, " +
      "pl as useReady, eg as useUrls, qA as mergeObsSets,\n  SUt as $,",
  },
  {
    // Served data never changes: views mounted later (tab switch) reuse
    // loaded queries instead of refetching and flashing loading state;
    // failed ones retry on mount, unused kept 10 min for gene changes
    name: "queries never stale",
    find: "refetchOnWindowFocus: !1,",
    replace: "refetchOnWindowFocus: !1, staleTime: 1 / 0, gcTime: 6e5,",
  },
  {
    // Grow plot with gene count so circles do not overlap (C: plot data)
    name: "dot plot height",
    find: "T = n ? Xc(s - w - _ - 50, 10, 1 / 0) :",
    replace:
      "T = n ? Xc(s - w - _ - 50, Math.max(10, new Set(C.map((d) => d.keyFeature)).size * " +
      `${DOT_PLOT_ROW_HEIGHT}), 1 / 0) :`,
  },
  {
    // Redraw once sample set colours arrive instead of keeping fallback grey
    // (a: sampleSetSelection, w: isStratified, b: obsSetColorScale, l:
    // sampleSetColor)
    name: "violin sample set colours",
    find: '    a,\n    w,\n    b\n  ]), H("svg", { ref: E,',
    replace: '    a,\n    w,\n    b,\n    l\n  ]), H("svg", { ref: E,',
  },
  {
    // Give scatterplot legend set colours, as spatial view's legend has (F:
    // obsSetSelection, $: obsSetColor, Ec: expression extents)
    name: "scatterplot set legend",
    find: "    obsSetSelection: F,\n    extent: Ec,",
    replace: "    obsSetSelection: F,\n    obsSetColor: $,\n    extent: Ec,",
  },
  {
    // Scatterplot aggregates genes before taking extents, so its legend must
    // get one extent, as spatial legends do; after set legend (Ec: extents)
    name: "scatterplot legend extent",
    find: "    extent: Ec,\n    missing: ja,",
    replace: "    extent: Ec?.[0],\n    missing: ja,",
  },
  {
    // Title difference of two genes with both names, not first one only ($:
    // strategy, Ke: gene labels)
    name: "legend difference title",
    find: ': Fe = "Mean of features" : Fe = Ke?.[0];',
    replace:
      ': Fe = "Mean of features" : $ === "difference" && Ke?.length === 2' +
      ' ? Fe = Ke.join(" - ") : Fe = Ke?.[0];',
  },
  {
    // Keep slider beside label in narrow layer panels instead of below it
    // (BFr: CHANNEL_ROW_WRAP_WIDTH)
    name: "layer rows inline",
    find: "BFr = 450, kQe = ",
    replace: `BFr = ${LAYER_ROW_WRAP_WIDTH}, kQe = `,
  },
  {
    // Inline image header spacer follows 12-column grid; 44 px minimum
    // overflows narrow panels and wraps expand button (SFr: channelSpacerCellSx)
    name: "layer header spacer",
    find: 'SFr = { flexShrink: 0, minWidth: "44px" }',
    replace: "SFr = {}",
  },
  {
    // Fill cells while coloured by genes, outline them otherwise (gt:
    // segmentation channel coordination)
    name: "auto-fill",
    find: "S, w, X.SEGMENTATION_LAYER, X.SEGMENTATION_CHANNEL), vt = Fc([",
    replace:
      "S, w, X.SEGMENTATION_LAYER, X.SEGMENTATION_CHANNEL), " +
      "clxptAutoFill = useClxptAutoFill(gt), vt = Fc([",
    imports: ["useClxptAutoFill"],
  },
  {
    // Pass raw selection setter too, so Clear leaves colour encoding alone
    // (ve: setter also switching encoding to genes, _: raw setter)
    name: "gene chips clear",
    find: "setGeneSelection: ve, setGeneFilter: Q,",
    replace:
      "setGeneSelection: ve, clxptClearSelection: () => _(null), setGeneFilter: Q,",
  },
  {
    // Row of selected genes between search box and table (c: multi-select,
    // s: selection, l: list's setter, t: props, o: labels, ZS: cleanFeatureId)
    name: "gene chips",
    find: 'placeholder: "Search", value: m, onChange: b }), ',
    replace:
      'placeholder: "Search", value: m, onChange: b }), ' +
      "ClxptGeneChips({ enabled: c, selection: s, setSelection: l, " +
      "clearSelection: t.clxptClearSelection, labels: o, cleanId: ZS }), ",
    imports: ["ClxptGeneChips"],
  },
  {
    // Shrink table by chip row height (c: multi-select, s: selection)
    name: "gene chips height",
    find: "height: n - 34 })] }) : null;",
    replace: "height: n - 34 - clxptGeneChipsHeight(c, s) })] }) : null;",
    imports: ["clxptGeneChipsHeight"],
  },
  {
    // Pass Cell Sets' selection setter to sets manager, for None button (I:
    // setObsSetSelection)
    name: "set buttons setter",
    find: "onCheckLevel: U, onNodeSetColor: Z,",
    replace: "onCheckLevel: U, clxptSetObsSetSelection: I, onNodeSetColor: Z,",
  },
  {
    // All and None ahead of set operation buttons; sets manager's own
    // `setSelection` prop (s) is selection value, not setter (n: sets, B:
    // onCheckLevel, t: props)
    name: "set buttons",
    find: ".setOperationButtons, children: ",
    replace:
      ".setOperationButtons, children: [...ClxptSetButtons({ sets: n, selection: s, onCheckLevel: B, " +
      "setSelection: t.clxptSetObsSetSelection }), ",
    imports: ["ClxptSetButtons"],
  },
  {
    // Close children list opened by set buttons; key existing element
    name: "set buttons end",
    find: "hasCheckedSetsToComplement: V }) })] });",
    replace: 'hasCheckedSetsToComplement: V }, "setOperations")] })] });',
  },
  {
    // Offset stacking tooltips only in hovered view: elsewhere it moved
    // crosshair below cell (C: hovered view, e: this view, Z: cell's y)
    name: "crosshair position",
    find: "y: Z + (S += 20 + 15 * Object.keys($).length),",
    replace: "y: C === e ? Z + (S += 20 + 15 * Object.keys($).length) : Z,",
  },
  {
    // Lasso only channels with quadtree, while any segmentation is shown:
    // others added empty selection each (a: layers, l: channels per layer,
    // u, A: layer and channel values)
    name: "lasso empty selections",
    find:
      "...a.filter((g) => u?.[0]?.[g]?.[X.SPATIAL_LAYER_VISIBLE]).flatMap((g) => " +
      "l[g].filter((h) => A?.[0]?.[g]?.[h]?.[X.SPATIAL_CHANNEL_VISIBLE] && c?.[g]?.[h]).map(",
    replace:
      "...(a.some((k) => u?.[0]?.[k]?.[X.SPATIAL_LAYER_VISIBLE] && " +
      "l[k].some((j) => A?.[0]?.[k]?.[j]?.[X.SPATIAL_CHANNEL_VISIBLE])) ? a : []).flatMap((g) => " +
      "l[g].filter((h) => this.getObsSegmentationsQuadTree(g, h)).map(",
  },
  {
    // Scale bar length from config's microns per unit, hidden without it
    // (Wte: Viv's ScaleBarLayer, i: 3D mode)
    name: "scale bar size",
    find:
      "return !e || !n || !r || i ? null : new Wte({\n" +
      '      id: "scalebar-layer",\n      unit: "um",\n      size: 1,\n',
    replace:
      "return !e || !n || !r || i || !clxptMicronsPerUnit() ? null : new Wte({\n" +
      '      id: "scalebar-layer",\n      unit: "um",\n' +
      "      size: clxptMicronsPerUnit(),\n",
    imports: ["clxptMicronsPerUnit"],
  },
  {
    // Scale bar dark on light box (y, C, B: bar and end ticks, E: label)
    name: "scale bar colour",
    find: 'return [y, C, B, E];\n  }\n};\nWte.layerName = "ScaleBarLayer";',
    replace:
      "return clxptScaleBarLayers([y, C, B, E]);\n  }\n};\n" +
      'Wte.layerName = "ScaleBarLayer";',
    imports: ["clxptScaleBarLayers"],
  },
  {
    // Unassigned cells grey; other sets take palette slot from config's set
    // order (o: set node, s: parent path, c: Vitessce's index, xl: palette)
    name: "set colours",
    find: "const f = o.color ? o.color : xl[c % xl.length];",
    replace:
      "const f = o.color ? o.color : " +
      'o.name === "Unassigned" ? [128, 128, 128] : ' +
      "xl[clxptSetColourIndex(s, o.name, c) % xl.length];",
    imports: ["clxptSetColourIndex"],
  },
]
