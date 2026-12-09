import { DataType, PluginAsyncFunction } from "vitessce"

export const REFRESH_SAMPLE_SETS = "refreshSampleSets"

// Groups last applied per dataset, for configs remounted by Restore
const appliedGroups = new Map()

// Copy of config whose sample sets URLs carry groups applied so far, so
// remount loads comparison and Group Builder reads it back
export function withAppliedGroups(config) {
  const next = structuredClone(config)
  for (const dataset of next.datasets ?? []) {
    const groups = appliedGroups.get(dataset.uid)
    for (const file of dataset.files ?? []) {
      if (file.fileType !== "sampleSets.csv" || !file.url) continue
      const url = new URL(file.url, window.location.origin)
      if (groups) {
        url.searchParams.set("groups", JSON.stringify(groups))
      } else {
        url.searchParams.delete("groups")
      }
      file.url = url.href
    }
  }
  return next
}

// Groups carried by sample sets loader's URL, or null
export function groupsFromLoader(loader) {
  const url = loader?.dataSource?.url
  if (!url) return null
  const groups = new URL(url, window.location.origin).searchParams.get("groups")
  return groups ? JSON.parse(groups) : null
}

// Reload the sample sets in place, without remounting Vitessce.
export const refreshSampleSetsFunction = new PluginAsyncFunction(
  REFRESH_SAMPLE_SETS,
  async ({ queryClient }, { loader, dataset, groups }) => {
    const source = loader.dataSource
    const url = new URL(source.url, window.location.origin)

    if (groups) {
      url.searchParams.set("groups", JSON.stringify(groups))
    } else {
      url.searchParams.delete("groups")
    }

    appliedGroups.set(dataset, groups)

    // Point the CSV source at the new URL and drop its parsed-CSV cache.
    source.url = url.href
    source._data = undefined

    // Refetch every sampleSets query of this dataset
    await queryClient.invalidateQueries({
      queryKey: [dataset, DataType.SAMPLE_SETS],
    })
  },
)
