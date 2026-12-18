## View templates

Vitessce configurations are generated programmatically with the Vitessce Python
API in [build.py](../../src/cellxpatient/build.py). To make views easier to
write, a view is described in a more readable YAML template, which `clxpt build`
turns into a Vitessce JSON config.
[example_template.yaml](../../data/processed/example_template.yaml) is a
reference skeleton showing every option. It does not build as it is: copy it and
fill in the placeholders.

### Template structure

Besides a `name` and a `description`, the YAML template has three main sections,
plus an optional `custom` block.

#### Datasets

Defines the datasets used in the view and, when required, paths to specific
elements within them. Each key is a dataset ID, which the views and coordination
sections refer to. A dataset has:

- a `type`: `anndata_zarr` or `spatialdata_zarr`;
- a `dataset_path`, relative to `data/processed/`;
- optionally, `data`: paths to elements within the store. Default paths are used
  for standard AnnData and SpatialData structures, so the template only needs to
  specify paths that differ from these defaults. The defaults are in
  [datasets.py](../../src/cellxpatient/datasets.py);
- optionally, `grid_offset_xy`, which shifts all the views of the dataset on the
  grid;
- optionally, `sample_comparison`, which prepares the files needed to compare
  groups of samples (see [sample-comparison.md](sample-comparison.md)).

For `spatialdata_zarr` datasets, the build also reads how many microns one unit
of the store's coordinates spans: the image's `microns_per_pixel` attribute, or
else the scale of the first segmentation's outlines. It writes the value to the
config as `clxptOptions.micronsPerUnit`, which sizes the spatial view's scale
bar. Without a value, or when the spatial datasets disagree, the scale bar is
hidden.

The build also lists, for each cell set hierarchy (`obs_set_names`), its set
names in the order Vitessce colours them, as `clxptOptions.setOrder`: category
order for categorical columns, sorted names otherwise.

A `spatialdata_zarr` dataset of spots, such as a converted Visium sample, sets
`obs_spots_path` (for example `shapes/spots`) and `obs_seg_paths: []` in its
`data`. Its observations are then of type `spot` rather than `cell`, so the
template's `obsType` values should say `spot` too.

A `spatialdata_zarr` dataset with cell segmentations can also list numeric
per-cell columns of its table in `obs_metric_paths`, such as
`tables/table/obs/transcript_counts` for Xenium or `tables/table/obs/umi_counts`
for Visium HD. The build then adds these columns as `metric` features, which a
`metric_channel` (see Coordination) colours cells by, one at a time. A column of
64-bit integers raises an error, as the viewer cannot load it: the converters
write 32-bit ones. Spot datasets get no metric layer, as their spot layer has no
channels.

#### Views

Defines which Vitessce views are displayed, which datasets they refer to, and
their position and size on a grid of 12 columns.
`grid_xywh: [x, y, width, height]` counts in grid cells from the top left. There
are as many rows as the layout uses, and they share the height of the page.

Views are keyed by view type (`scatterplot`, `spatial`, `heatmap`, `violin`,
`dotplot`, `obs_sets`, `feature_list`, …; the full list is `VIEW_MAPPING` in
[build.py](../../src/cellxpatient/build.py)). Each dataset listed under a view
gets its own copy of that view, so a template has at most one view of each type
per dataset. The scatterplot always shows the embedding named `UMAP`. Optional
`props` are passed to the view as they are. The gene list (`feature_list`) gets
`enableMultiSelect: true` and `requireShiftForMultiSelect: false` by default, so
a plain click adds or removes a gene; a template can set either prop to override
it.

`cell_type_counts` is a view of this project rather than of Vitessce: it counts
the cells of each type in the selected cell sets or lasso regions, and compares
two selections side by side. Types come from the first cell set list, or from
the lists named in its `rowHierarchies` prop. Link it to the same coordination
space as the Cell Sets view so it follows their selection and colours. Unless
the template sets them, the build derives its props from the dataset's set
lists: the lists whose column or name contains "cell type" become its
`rowHierarchies` (left out when the only one already comes first), and its
`title` becomes "Spot Sets in Selection" for spots, or names the first set list
(e.g. "Clusters in Selection") when no list holds cell types.

`metric_list` is a second gene list that shows the columns of `obs_metric_paths`
instead of genes: clicking one colours the metric layer by it. It needs a
`metric_channel` for its dataset. The build links the two, so `metric_list`
cannot be listed in the `views` of a coordination space.

A view's position is either `grid_xywh` at the view level, shifted by each
dataset's `grid_offset_xy`, or a `grid_xywh` per dataset under the view's
`datasets`. Giving `grid_xywh` both at the view level and for a dataset raises
an error. After any offset, the view must fit in the 12-column grid: x and y >=
0, w and h > 0, and x + w <= 12.

Several views can share one slot as the tabs of a panel, shown one at a time. A
tab panel is an entry of `views` whose name is not a view type, with a
`grid_xywh` and a `tabs` mapping. Each tab is a view keyed by its type, with its
`datasets` and `props` as usual and a `label` for its tab, but no grid of its
own: it takes the panel's slot. Tabs appear in the order listed. Coordination
spaces name a tab by its view type, like any other view, and each tab keeps its
own coordination scopes. A view type used as a tab cannot appear elsewhere in
`views`. The frontend can show dot plots and violin plots as tabs.

```yaml
views:
  plots:
    grid_xywh: [3, 4, 5, 2]
    tabs:
      dotplot:
        label: Dot plot
        datasets:
          - xenium_0OE1
      violin:
        label: Violin plot
        datasets:
          - xenium_0OE1
```

#### Coordination

Defines how views interact and update together. This is the trickiest part of a
Vitessce configuration.

A coordination type is a property that can be coordinated, such as
`featureSelection`, `obsSetSelection` or `obsColorEncoding`. Not every view
supports every coordination type, and each type expects values of a given form;
see the
[Vitessce coordination documentation](https://vitessce.io/docs/coordination-types/#initial-coordination-values).

For each coordination type, one or more coordination scopes can exist. Views
referencing the same scope share the state of that coordination type:

- view_1: coord_type_A → scope_1
- view_2: coord_type_A → scope_1
- view_3: coord_type_A → scope_2

Here, view_1 and view_2 are coordinated for coord_type_A, while view_3 is
independent.

In the template, each coordination space lists `datasets`, `views` and `values`.
For each coordination type under `values`, `build.py` creates one scope with
that initial value and links every listed view of every listed dataset to it.

Spatial views need additional hierarchical coordination for individual image and
segmentation layers, set under `per_layer`: `image_layer`, and
`segmentation_layer` with a `cell_channel` and a `nucleus_channel`. The image
layer has its own `values` and `views`; the segmentation layer has its `views`,
and each channel its own `values`. A segmentation channel can also reuse the
scopes of its space and of the spaces listed before it in the template:
`inherit: true` links it to all of them, and `inherit_values: [...]` only to the
listed coordination types. When two spaces have a scope of the same type, the
channel's own space wins. An inherited scope takes precedence over a value of
the same type in the channel's own `values`.

`segmentation_layer` can also have a `metric_channel`, for datasets that set
`obs_metric_paths`; datasets without it get no metric layer. The build draws it
on the cell polygons, below the cell layer so that cells keep their tooltip on
hover. It also sets the channel's `obsType`, `featureType`, `obsColorEncoding`
and `featureSelection` (the first listed column), and raises an error if the
template sets any of them, directly or through `inherit`. The channel should not
inherit the colour map range either, so that metric and gene colouring stay
apart. Vitessce gives the first channel of
the list some of its own initial values, under scope names that clash with those
of the other channels, so the metric channel should set every coordination type
that another channel sets.

A spot dataset uses `spot_layer` instead of `segmentation_layer`, with its own
`values`, `views` and the same `inherit` options as a channel. The build reads
the spots' radius from the store and sets it as `spatialSpotRadius`, unless the
layer's `values` give one.

The spatial example uses this to display the morphology image together with
outlined cell boundaries, coloured like the other views (by cell set or by the
selected genes), while the nucleus boundaries start hidden. The metric layer
starts hidden too: switched on in the layer controller, it colours cells by the
column picked in the metric list.

#### Custom

Optional. Its content is merged as is into the top level of the generated
config. By default, `clxpt serve` fits the page to the browser window. Setting
`app.height` gives the page a fixed height in pixels instead; a page taller than
the window then scrolls.

### Example: spatial view

A spatial view coordinating multi-layer spatial data with gene expression.

**Data:** the Xenium 0OE1 example dataset provided by Antonin Thiébaut.

**Template:**
[xenium_0OE1_example_template.yaml](../../data/processed/xenium_0OE1_example_template.yaml)

Layout and coordination scopes. Scope A is the template's `global` coordination
space (observation and feature types, gene selection, colour encoding, colour
map range, cell set selection and colours, highlighted cell), which the cell
boundaries inherit. Scope D is the `aggregation` space: how several selected
genes are combined (their mean by default), shared by every view that reads it
except the dot plot, because clicking a dot writes its gene there. The cell
boundaries inherit it too, which is why the template lists `aggregation` before
`global`. The cell boundaries also set their own colour and visibility, as the
nucleus boundaries do: a type one channel sets and the other lacks can otherwise
take the first channel's value. Scopes B, C and E are the own values of the
nucleus boundaries, of the image layer and of the metric layer. The dot plot and
the violin plot share one panel as tabs, each keeping its own scopes.

<table>
  <tr>
    <th></th>
    <th>Columns 1-3</th>
    <th>Columns 4-7</th>
    <th>Column 8</th>
    <th>Columns 9-10</th>
    <th>Columns 11-12</th>
  </tr>
  <tr>
    <td>Rows 1-2</td>
    <td rowspan="4">Layer controller (Scopes A, B, C, D, E)</td>
    <td rowspan="4">Spatial view (Scope A for cell/gene; Scope B for nucleus layer; Scope C for image layer; Scope D; Scope E for metric layer)</td>
    <td colspan="2" rowspan="4">Scatterplot UMAP (Scopes A, D)</td>
    <td>Gene List (Scopes A, D)</td>
  </tr>
  <tr>
    <td>Rows 3-4</td>
    <td>Cell Sets (Scopes A, D)</td>
  </tr>
  <tr>
    <td>Row 5</td>
    <td>Metric list (Scope E)</td>
    <td colspan="2" rowspan="2">Tab panel: Dot plot (Scope A) and Gene-linked Violin Plot (Scopes A, D)</td>
    <td colspan="2" rowspan="2">Cell type breakdown (Scope A)</td>
  </tr>
  <tr>
    <td>Row 6</td>
    <td>Description</td>
  </tr>
</table>
