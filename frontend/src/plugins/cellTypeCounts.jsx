import { useMemo, useState } from "react"

import { useCoordination, useCoordinationScopes } from "vitessce"

// Not exported by "vitessce": "view internals" patch exports them
import {
  TitleInfo,
  mergeObsSets,
  useLoaders,
  useObsSetsData,
  useReady,
  useUrls,
} from "clxpt-vitessce-internals"

import { COUNTS_COORDINATION_TYPES } from "./cellTypeCountsTypes.js"

// Selected sets compared side by side; more would crowd panel
const MAX_COLUMNS = 2

// Bar opacity per column, so two columns' bars can be told apart
const BAR_OPACITY = [0.85, 0.4]

const CELL_STYLE = { padding: "1px 6px", whiteSpace: "nowrap" }
const NUMBER_STYLE = { ...CELL_STYLE, textAlign: "right" }
const TOGGLE_STYLE = {
  padding: "2px 6px",
  border: "none",
  background: "none",
  color: "inherit",
  font: "inherit",
  opacity: 0.7,
  textDecoration: "underline",
  cursor: "pointer",
}

// Cell ids of every leaf at or below node
function collectIds(node, out) {
  if (node.children) {
    node.children.forEach((child) => collectIds(child, out))
  } else {
    ;(node.set ?? []).forEach(([id]) => out.add(id))
  }
  return out
}

// Node at name path, from list of top-level nodes
function findNode(tree, path) {
  let nodes = tree
  let node = null
  for (const name of path) {
    node = (nodes ?? []).find((child) => child.name === name)
    if (!node) return null
    nodes = node.children
  }
  return node
}

// Counts per type of first cell-type list with ticked sets, one column per
// set outside it (lasso regions, other groupings), else whole selection;
// cells in no set of list are skipped
function countCellTypes(
  obsSets,
  additionalObsSets,
  selection,
  colours,
  rowHierarchies,
  obsType,
) {
  const tree = obsSets?.tree ?? []
  const lists = tree.filter((node) => rowHierarchies?.includes(node.name))
  if (!lists.length && tree[0]) lists.push(tree[0])
  if (!lists.length || !selection?.length) return null
  const hierarchy =
    lists.find((list) => selection.some((path) => path[0] === list.name)) ??
    lists[0]
  const typeOf = new Map()
  ;(hierarchy.children ?? []).forEach((type) => {
    collectIds(type, new Set()).forEach((id) => typeOf.set(id, type.name))
  })
  const merged = mergeObsSets(obsSets, additionalObsSets)
  const idsOf = (paths) => {
    const ids = new Set()
    paths.forEach((path) => {
      const node = findNode(merged.tree, path)
      if (node) collectIds(node, ids)
    })
    return ids
  }
  const others = selection.filter((path) => path[0] !== hierarchy.name)
  const sources = others.length
    ? others.slice(0, MAX_COLUMNS).map((path) => ({
        label: path[path.length - 1],
        ids: idsOf([path]),
      }))
    : [{ label: `Selected ${obsType}s`, ids: idsOf(selection) }]
  const outside = new Set()
  const columns = sources.map(({ label, ids }) => {
    const counts = new Map()
    let total = 0
    ids.forEach((id) => {
      const type = typeOf.get(id)
      if (type === undefined) {
        outside.add(id)
        return
      }
      counts.set(type, (counts.get(type) ?? 0) + 1)
      total += 1
    })
    return { label, total, counts }
  })
  const colourOf = (type) =>
    colours?.find(
      (entry) =>
        entry.path.length === 2 &&
        entry.path[0] === hierarchy.name &&
        entry.path[1] === type,
    )?.color
  const first = columns[0].counts
  // Every type of list, absent ones as 0, as when all types are ticked
  const rows = (hierarchy.children ?? [])
    .map((type) => ({ type: type.name, colour: colourOf(type.name) }))
    .sort(
      (a, b) =>
        (first.get(b.type) ?? 0) - (first.get(a.type) ?? 0) ||
        a.type.localeCompare(b.type),
    )
  return {
    hierarchy: hierarchy.name,
    columns,
    rows,
    hidden: Math.max(0, others.length - MAX_COLUMNS),
    outside: outside.size,
  }
}

function Bar({ share, fill, opacity }) {
  return (
    <div
      style={{
        width: `${share}%`,
        height: 5,
        margin: "1px 0",
        background: fill,
        opacity,
      }}
    />
  )
}

function CountsTable({ result, showEmpty, toggleEmpty, obsType }) {
  // Spot rows come from set list (often clusters), not cell types
  const rowNoun = obsType === "cell" ? "type" : "set"
  const { columns } = result
  // Small lasso leaves most types at 0 in every column, burying others
  const isEmpty = ({ type }) => columns.every(({ counts }) => !counts.get(type))
  const empty = result.rows.filter(isEmpty).length
  const notes = [
    result.hidden
      ? `Showing first ${columns.length} of ` +
        `${columns.length + result.hidden} selections.`
      : null,
    result.outside
      ? `${result.outside.toLocaleString("en")} selected ${obsType}s outside ` +
        `${result.hierarchy} not counted.`
      : null,
  ].filter(Boolean)
  return (
    <div style={{ fontSize: 12 }}>
      {notes.map((text) => (
        // Card's own div rule otherwise sets 16px, above table's size
        <div key={text} style={{ padding: "2px 6px", fontSize: "inherit" }}>
          {text}
        </div>
      ))}
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            <th style={{ ...CELL_STYLE, textAlign: "left" }}>
              {result.hierarchy}
            </th>
            {columns.map((column, index) => (
              <th key={column.label} style={NUMBER_STYLE} title={column.label}>
                {columns.length > 1 ? (
                  <span
                    style={{
                      display: "inline-block",
                      width: 12,
                      height: 5,
                      marginRight: 4,
                      verticalAlign: "middle",
                      background: "currentColor",
                      opacity: BAR_OPACITY[index],
                    }}
                  />
                ) : null}
                {column.label}
              </th>
            ))}
            <th style={{ ...CELL_STYLE, width: "35%" }} />
          </tr>
        </thead>
        <tbody>
          {result.rows
            .filter((row) => showEmpty || !isEmpty(row))
            .map(({ type, colour }) => {
              const fill = colour ? `rgb(${colour.join(",")})` : "currentColor"
              const shares = columns.map(
                ({ counts, total }) =>
                  (100 * (counts.get(type) ?? 0)) / (total || 1),
              )
              return (
                <tr key={type}>
                  <td style={CELL_STYLE}>
                    <span
                      style={{
                        display: "inline-block",
                        width: 10,
                        height: 10,
                        marginRight: 6,
                        background: fill,
                      }}
                    />
                    {type}
                  </td>
                  {columns.map(({ label, counts }, index) => (
                    <td key={label} style={NUMBER_STYLE}>
                      {`${(counts.get(type) ?? 0).toLocaleString("en")} ` +
                        `(${shares[index].toFixed(1)}%)`}
                    </td>
                  ))}
                  <td style={CELL_STYLE}>
                    {shares.map((share, index) => (
                      <Bar
                        key={columns[index].label}
                        share={share}
                        fill={fill}
                        opacity={BAR_OPACITY[index]}
                      />
                    ))}
                  </td>
                </tr>
              )
            })}
        </tbody>
      </table>
      {empty ? (
        <button type="button" style={TOGGLE_STYLE} onClick={toggleEmpty}>
          {`${showEmpty ? "Hide" : "Show"} ${empty} ` +
            `${rowNoun}${empty === 1 ? "" : "s"} with no ${obsType}s`}
        </button>
      ) : null}
    </div>
  )
}

// Composition by cell type of selected sets or lasso regions; Vitessce shows
// this nowhere, as Cell Set Sizes only plots whole sets
export function CellTypeCounts(props) {
  const {
    coordinationScopes: rawScopes,
    theme,
    removeGridComponent,
    closeButtonVisible,
    downloadButtonVisible,
    title = "Cell Types in Selection",
    rowHierarchies,
  } = props
  const [showEmpty, setShowEmpty] = useState(false)
  const loaders = useLoaders()
  const scopes = useCoordinationScopes(rawScopes)
  const [
    { dataset, obsType, obsSetSelection, obsSetColor, additionalObsSets },
  ] = useCoordination(COUNTS_COORDINATION_TYPES, scopes)
  const [{ obsSets }, status, urls, error] = useObsSetsData(
    loaders,
    dataset,
    true,
    {},
    {},
    { obsType },
  )
  const isReady = useReady([status])
  const allUrls = useUrls([urls])
  const result = useMemo(
    () =>
      countCellTypes(
        obsSets,
        additionalObsSets,
        obsSetSelection,
        obsSetColor,
        rowHierarchies,
        obsType,
      ),
    [
      obsSets,
      additionalObsSets,
      obsSetSelection,
      obsSetColor,
      rowHierarchies,
      obsType,
    ],
  )
  return (
    <TitleInfo
      title={title}
      info={
        result
          ? `${result.columns
              .map(({ total }) => total.toLocaleString("en"))
              .join(" vs ")} ${obsType}s`
          : null
      }
      theme={theme}
      isScroll
      closeButtonVisible={closeButtonVisible}
      downloadButtonVisible={downloadButtonVisible}
      removeGridComponent={removeGridComponent}
      isReady={isReady}
      urls={allUrls}
      errors={[error]}
    >
      {result ? (
        <CountsTable
          result={result}
          showEmpty={showEmpty}
          toggleEmpty={() => setShowEmpty(!showEmpty)}
          obsType={obsType}
        />
      ) : (
        // Plain span, as dot plot's empty message, so card font applies
        <span>
          {`Draw a region with the lasso, or select ${obsType} sets, to see ` +
            `their ${obsType === "cell" ? "cell types" : "composition"}.`}
        </span>
      )}
    </TitleInfo>
  )
}
