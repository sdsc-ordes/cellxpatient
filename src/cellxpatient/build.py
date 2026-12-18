import json
from pathlib import Path
from typing import Any

import yaml
from vitessce import Component as cm
from vitessce import (
    CoordinationLevel as CL,
)
from vitessce import (
    VitessceConfig,
    get_initial_coordination_scope_prefix,
)
from vitessce.config import (
    VitessceConfigCoordinationScope,
    VitessceConfigDataset,
    VitessceConfigView,
)

from cellxpatient.datasets import (
    ANNDATA_DEFAULTS,
    METRIC_TYPE,
    SPATIALDATA_DEFAULTS,
    get_dataset_data,
    prepare_datasets,
    read_config_microns_per_unit,
    read_config_set_order,
    read_spot_radius,
)
from cellxpatient.settings import DATA_DIR, DATA_URL

VITESSCE_SCHEMA_VERSION = "1.0.17"

# Maps the view names used in the YAML template to Vitessce view types
#
# Vitessce Python API declares an incomplete list of view types in Compnent
# Where missing, the view component name as declared in the Vitessce JS docs is used
# (https://vitessce.io/docs/constants/#view-types).
VIEW_MAPPING = {
    "scatterplot": cm.SCATTERPLOT,
    "heatmap": cm.HEATMAP,
    "violin": cm.OBS_SET_FEATURE_VALUE_DISTRIBUTION,
    "dotplot": "dotPlot",
    "group_builder": "sampleGroupBuilder",
    "obs_sets": cm.OBS_SETS,
    "obs_sets_sizes": cm.OBS_SET_SIZES,
    "description": cm.DESCRIPTION,
    "feature_list": cm.FEATURE_LIST,
    # Second gene list showing metrics; build links it to metric layer
    "metric_list": cm.FEATURE_LIST,
    "spatial": "spatialBeta",
    "layer_controller": "layerControllerBeta",
    "status": cm.STATUS,
    "cell_type_counts": "clxptCellTypeCounts",
}

# Plugin view registered by frontend showing several views as tabs of one panel
TABS_COMPONENT = "clxptTabs"

# Props every view of given type gets unless template overrides them; gene
# list lets plain click add or remove gene from selection
DEFAULT_PROPS = {
    "feature_list": {
        "enableMultiSelect": True,
        "requireShiftForMultiSelect": False,
    },
}

MAX_VITESSCE_GRID_WIDTH = 12

# Metric channel types build sets from obs_metric_paths: they must match its
# file def, and metric list shares encoding and selection
METRIC_LOCKED_TYPES = ("obsType", "featureType", "obsColorEncoding", "featureSelection")


def load_template(
    path: Path,
) -> dict[str, Any]:
    with open(path) as f:
        return yaml.safe_load(f)


def save_config(
    config_dict: dict[str, Any],
    template_path: Path
) -> Path:

    config_path = template_path.parent / (template_path.stem.replace("_template", "") + "_view.json")
    with open(config_path, "w") as f:
        json.dump(config_dict, f, indent=2)
        f.write("\n")
    return config_path


def get_grid(
    view: dict[str,Any],
    view_name: str,
    vitessce_dataset: dict[str,Any],
    vitessce_dataset_name: str
) -> list[int]:

    if "grid_xywh" not in view and "grid_xywh" not in view["datasets"][vitessce_dataset_name]:
        raise ValueError(f"Grid position not found for view {view_name} and dataset {vitessce_dataset_name}")
    if "grid_xywh" in view and "grid_xywh" in view["datasets"][vitessce_dataset_name]:
        raise ValueError(f"View '{view_name}': 'grid_xywh' cannot be specified twice. " +
            "Set it either once on the view (use " +
            "grid_offset_xy at the dataset level to shift it), or once per dataset.")
    if "grid_xywh" in view:
        grid = view["grid_xywh"]
        grid_offset = vitessce_dataset.get("grid_offset_xy", [0, 0])
    else:
        grid = view["datasets"][vitessce_dataset_name]["grid_xywh"]
        grid_offset = [0, 0]

    final_grid = [grid[0] + grid_offset[0], grid[1] + grid_offset[1], grid[2], grid[3]]
    if (any(c < 0 for c in final_grid[:2]) or any(c <= 0 for c in final_grid[2:]) or
        (final_grid[0] + final_grid[2]) > MAX_VITESSCE_GRID_WIDTH):
        raise ValueError(f"The position of {view_name} for dataset '{vitessce_dataset_name}' is out of " +
            f"the grid boundaries (x,y >= 0, w,h > 0, x+w <= {MAX_VITESSCE_GRID_WIDTH}): " +
            f"x, y, w, h = {final_grid}")
    return final_grid


def validate_views(
    views: dict[str, Any],
    dataset_names: list[str]
) -> dict[str, Any]:
    for view_name, view in views.items():
        if view_name not in VIEW_MAPPING:
            raise ValueError(f"The view '{view_name}' is not supported. Possible values are: " +
                f"{', '.join(VIEW_MAPPING.keys())}.")

        view_datasets = view.get("datasets")
        if isinstance(view_datasets, list) and all(isinstance(d, str) for d in view_datasets):
            view_datasets = {name: {} for name in view_datasets}
        elif isinstance(view_datasets, dict):
            view_datasets = {name: entry or {} for name, entry in view_datasets.items()}
        else:
            raise ValueError(
                f"View '{view_name}': 'datasets' must be a list of dataset names " +
                "or a mapping of dataset name to options (e.g. grid_xywh)."
            )

        if not view_datasets:
            raise ValueError(f"View '{view_name}' lists no datasets.")
        invalid_datasets = [name for name in view_datasets if name not in dataset_names]
        if invalid_datasets:
            raise ValueError(
                f"View '{view_name}' is linked to invalid datasets: {', '.join(invalid_datasets)}. " +
                f"Only the following datasets are in the template: {', '.join(dataset_names)}."
            )

        view["datasets"] = view_datasets
    return views


def add_view(
    vc: VitessceConfig,
    dataset: VitessceConfigDataset,
    view_name: str,
    grid: list[int],
    props: dict[str, Any] | None = None,
) -> VitessceConfigView:
    x, y, w, h = grid
    if view_name == "scatterplot":
        view = vc.add_view(
            VIEW_MAPPING[view_name],
            dataset=dataset,
            mapping="UMAP",
        ).set_xywh(x, y, w, h)

    else:
        view = vc.add_view(
            VIEW_MAPPING[view_name],
            dataset=dataset,
        ).set_xywh(x, y, w, h)

    props = {**DEFAULT_PROPS.get(view_name, {}), **(props or {})}
    if props:
        view = view.set_props(**props)

    return view


# Function to derive cell type breakdown's title and row lists from its dataset
def breakdown_props(dataset: dict[str, Any]) -> dict[str, Any]:
    """
    Derive cell type breakdown props from dataset's set lists, as template defaults.

    Cell type lists become its row lists, unless only one is listed first, view's
    own default; spot rows come from set lists (often clusters), not cell types,
    and without cell type list rows come from first set list, so title names what
    rows are.

    Parameters:
    -----------
    dataset: dict
      Template dataset entry.

    Returns:
    --------
    props: dict
      Breakdown props (rowHierarchies, title) differing from view's defaults.
    """
    defaults = ANNDATA_DEFAULTS if dataset["type"] == "anndata_zarr" else SPATIALDATA_DEFAULTS
    data = get_dataset_data(dataset.get("data", {}), defaults)
    names = data.get("obs_set_names", [])
    columns = [path.split("/")[-1] for path in data.get("obs_set_paths", [])]
    cell_type_lists = [
        name for name, column in zip(names, columns, strict=True)
        if "cell type" in f"{name} {column}".lower().replace("_", " ")
    ]
    props: dict[str, Any] = {}
    if cell_type_lists and cell_type_lists != names[:1]:
        props["rowHierarchies"] = cell_type_lists
    if data.get("obs_spots_path"):
        props["title"] = "Spot Sets in Selection"
    elif not cell_type_lists and names:
        props["title"] = f"{names[0]} in Selection"
    return props


def add_views(
    vc: VitessceConfig,
    datasets: dict[str,Any],
    vitessce_datasets: dict[str,Any],
    views: dict[str,Any]
):
    views_per_dataset: dict[str, dict[str, VitessceConfigView]] = {}
    for vitessce_dataset_name, vitessce_dataset in vitessce_datasets.items():
        views_to_add = [view_name for view_name in views if vitessce_dataset_name in views[view_name]["datasets"]]
        views_per_dataset[vitessce_dataset_name] = {}
        for view in views_to_add:
            grid = get_grid(
                view=views[view],
                view_name=view,
                vitessce_dataset=datasets[vitessce_dataset_name],
                vitessce_dataset_name=vitessce_dataset_name
            )
            props = views[view].get("props", None)
            if view == "cell_type_counts":
                # Template props still win over derived ones
                props = {**breakdown_props(datasets[vitessce_dataset_name]), **(props or {})}
            views_per_dataset[vitessce_dataset_name][view] = add_view(
                vc,
                vitessce_dataset,
                view_name=view,
                grid=grid,
                props=props,
            )
    return views_per_dataset


# Views frontend can show as tabs (its TAB_VIEW_TYPES in plugins/tabsPlugin.js)
TAB_VIEWS = ("dotplot", "violin")


def split_tab_panels(
    views: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, list[tuple[str, str]]]]:
    """
    Function to flatten tab panels of template views into plain views.

    A tab panel is a view entry holding a `tabs` mapping instead of a type: each
    tab is a full view (datasets, props) plus a label, and takes the panel's slot.

    Parameters:
    -----------
    views: dict
      Views section of template.

    Returns:
    --------
    flat_views: dict
      Plain views, tabs included, each with a grid_xywh.
    panels: dict
      Panel name to list of (tab view name, label), in tab order.
    """
    flat_views = {name: view for name, view in views.items() if "tabs" not in view}
    panels: dict[str, list[tuple[str, str]]] = {}
    for panel_name, panel in views.items():
        if "tabs" not in panel:
            continue
        if "grid_xywh" not in panel:
            raise ValueError(f"Tab panel {panel_name} has no grid_xywh")
        panels[panel_name] = []
        for tab_name, tab in panel["tabs"].items():
            if tab_name in flat_views:
                raise ValueError(f"View {tab_name} is defined more than once")
            if tab_name not in TAB_VIEWS:
                raise ValueError(
                    f"Tab {tab_name} of panel {panel_name} cannot be a tab; "
                    f"tabs can be: {', '.join(TAB_VIEWS)}"
                )
            datasets = tab["datasets"]
            per_dataset = isinstance(datasets, dict) and any(
                "grid_xywh" in (value or {}) for value in datasets.values()
            )
            if "grid_xywh" in tab or per_dataset:
                raise ValueError(
                    f"Tab {tab_name} sets grid_xywh; "
                    f"its panel {panel_name} gives the slot"
                )
            if "label" not in tab:
                raise ValueError(f"Tab {tab_name} of panel {panel_name} has no label")
            flat_views[tab_name] = {**tab, "grid_xywh": panel["grid_xywh"]}
            panels[panel_name].append((tab_name, tab["label"]))
    return flat_views, panels


def nest_tab_panels(
    config_dict: dict[str, Any],
    views_per_dataset: dict[str, dict[str, VitessceConfigView]],
    panels: dict[str, list[tuple[str, str]]],
) -> None:
    """
    Function to replace layout entries of each panel's tabs by one tab panel view.

    Each tab keeps its own coordination scopes and props, which frontend applies
    over panel's auto-initialised scopes. A panel is made per dataset.

    Parameters:
    -----------
    config_dict: dict
      Vitessce config from to_dict, modified in place.
    views_per_dataset: dict
      Dataset name to view name to view, as add_views returns.
    panels: dict
      Panel name to (tab view name, label) list, as split_tab_panels returns.
    """
    nested: set[int] = set()
    panel_entries = []
    for dataset_views in views_per_dataset.values():
        for tabs in panels.values():
            # View dicts are layout entries themselves
            entries = [
                (dataset_views[name].to_dict(), label)
                for name, label in tabs
                if name in dataset_views
            ]
            if not entries:
                continue
            first = entries[0][0]
            panel_entries.append(
                {
                    "component": TABS_COMPONENT,
                    **{key: first[key] for key in ("x", "y", "w", "h")},
                    "coordinationScopes": {},
                    "props": {
                        "tabs": [
                            {
                                "label": label,
                                "component": entry["component"],
                                "coordinationScopes": entry.get(
                                    "coordinationScopes", {}
                                ),
                                "props": entry.get("props", {}),
                            }
                            for entry, label in entries
                        ],
                    },
                }
            )
            nested.update(id(entry) for entry, _ in entries)
    config_dict["layout"] = [
        entry for entry in config_dict["layout"] if id(entry) not in nested
    ] + panel_entries


def add_image_layer_coordination(
    vc: VitessceConfig,
    views: list[VitessceConfigView],
    values: str,
) -> None:
    _ = vc.link_views_by_dict(
        views,
        {
            "imageLayer": CL([
                values
            ])
        },
        scope_prefix=get_initial_coordination_scope_prefix(
            "A",
            "image",
        ),
    )


def add_segmentation_layer_coordination(
    vc: VitessceConfig,
    dataset_uid: str,
    views: list[VitessceConfigView],
    layers_data: dict[str, Any],
) -> None:
    layers = [
        {
            # Metric layer reuses cells' file def: same element, so polygons load once
            "fileUid": "cell" if channel == "metric_channel" else channel.replace("_channel", ""),
            "segmentationChannel": CL([
                layers_data[channel]
            ]),
        } for channel in layers_data
    ]
    if not layers:
        return
    _ = vc.link_views_by_dict(
        views,
        {
            "segmentationLayer": CL([*layers])
        },
        scope_prefix=get_initial_coordination_scope_prefix(
            dataset_uid,
            "obsSegmentations",
        ),
    )


def add_spot_layer_coordination(
    vc: VitessceConfig,
    dataset_uid: str,
    views: list[VitessceConfigView],
    values: dict[str, Any],
) -> None:
    _ = vc.link_views_by_dict(
        views,
        {
            "spotLayer": CL([
                values
            ])
        },
        scope_prefix=get_initial_coordination_scope_prefix(
            dataset_uid,
            "obsSpots",
        ),
    )


def resolve_layer_values(
    layer: dict[str, Any],
    scopes: dict[str, Any]
) -> dict[str, Any]:

    values = layer.get("values", {})
    inherit = layer.get("inherit", False)
    inherit_values = layer.get("inherit_values", {})

    if inherit_values:
        inherited = {k: v for k, v in scopes.items() if k in inherit_values}
    elif inherit:
        inherited = scopes
    else:
        inherited = {}

    return {**values, **inherited}


# Function to reject metric lists build could not link to metric layer
def check_metric_lists(template: dict[str, Any]) -> None:
    """
    Raise when template's metric list cannot show metric layer's columns.

    Build links metric list to metric layer's scopes, so its dataset needs
    obs_metric_paths and metric_channel; coordination space listing it would
    give it genes' obsType instead.

    Parameters:
    -----------
    template: dict
      Parsed YAML template.
    """
    spaces = template.get("coordination", {}).values()
    for dataset in template["views"].get("metric_list", {}).get("datasets", []):
        has_paths = template["datasets"][dataset].get("data", {}).get("obs_metric_paths")
        has_channel = any(
            dataset in space["datasets"]
            and "metric_channel" in space.get("per_layer", {}).get("segmentation_layer", {})
            for space in spaces
        )
        if not (has_paths and has_channel):
            raise ValueError(
                f"metric_list of {dataset} needs obs_metric_paths in dataset data " +
                "and metric_channel in its segmentation_layer."
            )
    if any("metric_list" in space["views"] for space in spaces):
        raise ValueError("metric_list cannot be listed in coordination views: build links it.")


def add_coordination_space(  # noqa: PLR0913, PLR0917
    vc: VitessceConfig,
    coordination_space: dict[str, Any],
    views: dict[str, dict[str, VitessceConfigView]],
    vitessce_datasets: dict[str, VitessceConfigDataset],
    earlier_scopes: dict[str, VitessceConfigCoordinationScope],
    template_datasets: dict[str, Any],
) -> dict[str, VitessceConfigCoordinationScope]:

    # Define views to link per dataset
    datasets = coordination_space["datasets"]
    view_to_link_names = coordination_space["views"]

    scopes: dict[str, VitessceConfigCoordinationScope] = {}

    # Keep track of the created coordination scopes
    for coord_name, initial_value in coordination_space["values"].items():
        scope: VitessceConfigCoordinationScope = vc.add_coordination(coord_name)[0]
        _ = scope.set_value(initial_value)
        scopes[coord_name] = scope

        for dataset in datasets:
            for view_name in view_to_link_names:
                view = views[dataset][view_name]
                _ = view.use_coordination(scope)

    # Add specific layer coordination spaces for each spatial dataset
    # (required by spatial and layer controller views)
    if "per_layer" in coordination_space:
        for dataset in datasets:
            dataset_uid : str = vitessce_datasets[dataset].get_uid()

            for layer_name, layer_data in coordination_space["per_layer"].items():
                view_to_link_names = layer_data["views"]
                views_to_link = [views[dataset][view_name]
                    for view_name in view_to_link_names]
                if layer_name == "image_layer":
                    add_image_layer_coordination(vc, views_to_link, layer_data["values"])
                if layer_name == "segmentation_layer":
                    # Channels also inherit scopes of spaces listed earlier
                    layers = {
                        channel : resolve_layer_values(
                            layer_data[channel],
                            {**earlier_scopes, **scopes}
                        ) for channel in ["cell_channel", "nucleus_channel"] if channel in layer_data
                    }
                    metric_paths = template_datasets[dataset].get("data", {}).get("obs_metric_paths")
                    if "metric_channel" in layer_data and metric_paths:
                        metric_values = resolve_layer_values(layer_data["metric_channel"], scopes)
                        # Must match metric file def and list, so only obs_metric_paths sets them
                        locked = set(METRIC_LOCKED_TYPES) & metric_values.keys()
                        if locked:
                            raise ValueError(
                                f"metric_channel cannot set {', '.join(sorted(locked))}: " +
                                "list columns with obs_metric_paths in dataset data."
                            )
                        # Own scopes shared only with metric list, so picking metric leaves
                        # gene colouring alone
                        metric_encoding, metric_selection = vc.add_coordination(
                            "obsColorEncoding", "featureSelection"
                        )
                        _ = metric_encoding.set_value("geneSelection")
                        # Preselected so layer shows something as soon as it is switched on
                        _ = metric_selection.set_value([metric_paths[0].split("/")[-1]])
                        metric_list = views[dataset].get("metric_list")
                        if metric_list:
                            _ = vc.link_views(
                                [metric_list], ["obsType", "featureType"], [METRIC_TYPE, METRIC_TYPE]
                            )
                            _ = metric_list.use_coordination(metric_encoding, metric_selection)
                        # First, so below cells: filled layers above steal hover
                        layers = {
                            "metric_channel": {
                                "obsType": METRIC_TYPE,
                                "featureType": METRIC_TYPE,
                                "obsColorEncoding": metric_encoding,
                                "featureSelection": metric_selection,
                                **metric_values,
                            },
                            **layers,
                        }
                    add_segmentation_layer_coordination(vc, dataset_uid, views_to_link, layers)
                if layer_name == "spot_layer":
                    # Spot sizes differ per store, so radius is read from data
                    values = {
                        "spatialSpotRadius": read_spot_radius(template_datasets[dataset]),
                        **resolve_layer_values(layer_data, {**earlier_scopes, **scopes}),
                    }
                    add_spot_layer_coordination(vc, dataset_uid, views_to_link, values)
    return scopes


def build_config(
    template_path: Path
) -> Path:

    if not template_path.exists():
        raise FileNotFoundError(f"Template file not found: {template_path}")
    template = load_template(template_path)

    # Instantiate the Vitessce widget configuration
    vc = VitessceConfig(
        schema_version=VITESSCE_SCHEMA_VERSION,
        name=template["name"],
        description=template["description"],
        base_dir=DATA_DIR)

    # Add to vitessce config all datasets to display
    datasets = template["datasets"]
    vitessce_datasets = prepare_datasets(vc, datasets)

    # Add views to vitessce config; tabs become plain views until nested back
    views, panels = split_tab_panels(template["views"])
    views = validate_views(views, list(datasets.keys()))
    check_metric_lists(template)

    views_per_dataset = add_views(vc, datasets, vitessce_datasets, views)

    # Coordinate views across datasets
    coordination_scopes: dict[str, dict[str, Any]] = {}
    earlier_scopes: dict[str, VitessceConfigCoordinationScope] = {}
    for space_name, coordination_space in template["coordination"].items():
        coordination_scopes[space_name] = add_coordination_space(
            vc, coordination_space, views_per_dataset, vitessce_datasets,
            earlier_scopes, datasets
        )
        earlier_scopes.update(coordination_scopes[space_name])

    config_dict = vc.to_dict(base_url=DATA_URL)
    nest_tab_panels(config_dict, views_per_dataset, panels)

    # Read by frontend's App.jsx, which removes it before Vitessce sees config
    options: dict[str, Any] = {}
    microns_per_unit = read_config_microns_per_unit(datasets)
    if microns_per_unit:
        options["micronsPerUnit"] = microns_per_unit
    set_order = read_config_set_order(datasets)
    if set_order:
        options["setOrder"] = set_order
    if options:
        config_dict["clxptOptions"] = options

    # Add custom config elements
    custom_config = template.get("custom", {})
    if custom_config:
        config_dict.update(custom_config)
    config_path = save_config(config_dict, template_path)

    return config_path
