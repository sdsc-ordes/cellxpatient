import pytest
from vitessce import VitessceConfig

from cellxpatient.build import (
    TABS_COMPONENT,
    VITESSCE_SCHEMA_VERSION,
    add_views,
    breakdown_props,
    nest_tab_panels,
    split_tab_panels,
)

PANEL = {
    "grid_xywh": [3, 4, 5, 2],
    "tabs": {
        "dotplot": {
            "label": "Dot plot",
            "datasets": {"ds": {}},
            "props": {"title": "Dots"},
        },
        "violin": {"label": "Violin plot", "datasets": {"ds": {}}},
    },
}


def test_split_tab_panels_gives_tabs_panel_slot():
    views = {"status": {"datasets": {"ds": {}}, "grid_xywh": [0, 0, 1, 1]}, "plots": PANEL}
    flat, panels = split_tab_panels(views)

    assert set(flat) == {"status", "dotplot", "violin"}
    assert flat["dotplot"]["grid_xywh"] == [3, 4, 5, 2]
    assert flat["violin"]["grid_xywh"] == [3, 4, 5, 2]
    assert panels == {"plots": [("dotplot", "Dot plot"), ("violin", "Violin plot")]}


@pytest.mark.parametrize(
    ("views", "message"),
    [
        ({"plots": {"tabs": PANEL["tabs"]}}, "has no grid_xywh"),
        (
            {"violin": {"datasets": {"ds":{}}, "grid_xywh": [0, 0, 1, 1]}, "plots": PANEL},
            "more than once",
        ),
        (
            {
                "plots": {
                    **PANEL,
                    "tabs": {
                        "violin": {
                            "label": "V",
                            "datasets": {"ds":{}},
                            "grid_xywh": [0, 0, 1, 1],
                        }
                    },
                }
            },
            "panel plots gives the slot",
        ),
        (
            {
                "plots": {
                    **PANEL,
                    "tabs": {
                        "violin": {
                            "label": "V",
                            "datasets": {"ds": {"grid_xywh": [0, 0, 1, 1]}},
                        }
                    },
                }
            },
            "panel plots gives the slot",
        ),
        (
            {"plots": {**PANEL, "tabs": {"violin": {"datasets": {"ds":{}}}}}},
            "has no label",
        ),
        (
            {"plots": {**PANEL, "tabs": {"scatterplot": {"label": "U", "datasets": {"ds":{}}}}}},
            "cannot be a tab",
        ),
    ],
)
def test_split_tab_panels_rejects_invalid_panels(views, message):
    with pytest.raises(ValueError, match=message):
        split_tab_panels(views)


def test_nest_tab_panels_replaces_tabs_by_one_panel():
    vc = VitessceConfig(schema_version=VITESSCE_SCHEMA_VERSION, name="test")
    dataset = vc.add_dataset(name="ds")
    flat, panels = split_tab_panels(
        {"status": {"datasets": {"ds": {}}, "grid_xywh": [0, 0, 1, 1]}, "plots": PANEL}
    )
    views_per_dataset = add_views(vc, {"ds": {}}, {"ds": dataset}, flat)
    violin_scopes = views_per_dataset["ds"]["violin"].to_dict()["coordinationScopes"]

    config = vc.to_dict()
    nest_tab_panels(config, views_per_dataset, panels)

    assert [view["component"] for view in config["layout"]] == [
        "status",
        TABS_COMPONENT,
    ]
    panel = config["layout"][1]
    assert [panel[key] for key in ("x", "y", "w", "h")] == [3, 4, 5, 2]
    tabs = panel["props"]["tabs"]
    assert [(tab["label"], tab["component"]) for tab in tabs] == [
        ("Dot plot", "dotPlot"),
        ("Violin plot", "obsSetFeatureValueDistribution"),
    ]
    assert tabs[0]["props"] == {"title": "Dots"}
    assert tabs[1]["coordinationScopes"] == violin_scopes


@pytest.mark.parametrize(
    ("data", "props"),
    [
        # One cell type list: view's own default title
        ({"obs_set_paths": ["obs/pred_cell_type"], "obs_set_names": ["Cell Type"]}, {}),
        (
            {
                "obs_set_paths": ["obs/cell_type", "obs/cell_type_coarse", "obs/cluster"],
                "obs_set_names": ["Cell Type", "Coarse", "Cluster"],
            },
            {"rowHierarchies": ["Cell Type", "Coarse"]},
        ),
        # One cell type list after another list: rows would come from first
        (
            {
                "obs_set_paths": ["obs/clusters", "obs/cell_type"],
                "obs_set_names": ["Clusters", "Cell Type"],
            },
            {"rowHierarchies": ["Cell Type"]},
        ),
        (
            {"obs_set_paths": ["obs/clusters"], "obs_set_names": ["Clusters"]},
            {"title": "Clusters in Selection"},
        ),
        (
            {
                "obs_set_paths": ["obs/cluster"],
                "obs_set_names": ["Cluster"],
                "obs_spots_path": "shapes/spots",
            },
            {"title": "Spot Sets in Selection"},
        ),
    ],
)
def test_breakdown_props_follow_set_lists(data, props):
    assert breakdown_props({"type": "spatialdata_zarr", "data": data}) == props
