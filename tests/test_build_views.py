from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from cellxpatient.build import MAX_VITESSCE_GRID_WIDTH, VIEW_MAPPING

# Map template view name to Vitessce component it must produce in config
ANNDATA_COMPONENTS = {
    "scatterplot": "scatterplot",
    "heatmap": "heatmap",
    "violin": "obsSetFeatureValueDistribution",
    "dotplot": "dotPlot",
    "group_builder": "sampleGroupBuilder",
    "obs_sets": "obsSets",
    "obs_sets_sizes": "obsSetSizes",
    "description": "description",
    "feature_list": "featureList",
    "status": "status",
    "cell_type_counts": "clxptCellTypeCounts"
}
SPATIAL_COMPONENTS = {
    "spatial": "spatialBeta",
    "layer_controller": "layerControllerBeta",
}
# Needs metric layer, so tested with it in test_build_datasets.py
METRIC_VIEWS = {"metric_list"}



def get_view(
    config: dict[str, Any],
    component: str
) -> dict[str, Any]:
    return next(view for view in config["layout"] if view["component"] == component)


def get_view_xywh(view: dict[str, Any]) -> list[int]:
    return [view["x"], view["y"], view["w"], view["h"]]


def view_field(
    grid: list[int] | None = None,
    **extra: Any
) -> dict[str, Any]:
    return {"grid_xywh": grid or [0, 0, 12, 6], "datasets": { "dataset_test": {}}, **extra}


def get_dataset_name_per_view(
    config: dict[str, Any],
    view: dict[str, Any],
) -> str:
    view_dataset_scope = view["coordinationScopes"]["dataset"]
    dataset_uid_per_scope = config["coordinationSpace"]["dataset"][view_dataset_scope]
    return next(dataset["name"] for dataset in config["datasets"]
        if dataset["uid"] == dataset_uid_per_scope)


def test_every_supported_view_is_tested() -> None:
    assert set(VIEW_MAPPING) == set(ANNDATA_COMPONENTS) | set(SPATIAL_COMPONENTS) | METRIC_VIEWS


@pytest.mark.parametrize(("view_name", "component"), ANNDATA_COMPONENTS.items())
def test_anndata_view_component(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    view_name: str,
    component: str,
) -> None:
    config = build_config(template(views={view_name: view_field()}))

    assert [view["component"] for view in config["layout"]] == [component]


@pytest.mark.parametrize(("view_name", "component"), SPATIAL_COMPONENTS.items())
def test_spatial_view_component(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    view_name: str,
    component: str,
) -> None:
    config = build_config(template(
        dataset_type="spatialdata_zarr", views={view_name: view_field()}))

    assert [view["component"] for view in config["layout"]] == [component]


def test_unsupported_view_name_raises(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
)-> None:
    with pytest.raises(ValueError, match="heatmapp"):
        _ = build_config(template(views={"heatmapp": view_field()}))


@pytest.mark.parametrize(("datasets", "message"), [
    pytest.param(["dataset_tset"], "dataset_tset", id="unknown-dataset"),
    pytest.param([], "lists no datasets", id="empty-list"),
])
def test_invalid_view_datasets_raise(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    datasets: list[str],
    message: str,
) -> None:
    views = {"heatmap": {"grid_xywh": [0, 0, 6, 6], "datasets": datasets}}

    with pytest.raises(ValueError, match=message):
        _ = build_config(template(views=views))


def test_scatterplot_shows_umap(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    config = build_config(template(views={"scatterplot": view_field()}))

    scatterplot = get_view(config, "scatterplot")
    scope = scatterplot["coordinationScopes"]["embeddingType"]
    assert config["coordinationSpace"]["embeddingType"][scope] == "UMAP"


def test_missing_grid_raises(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:

    # View field with no grid info
    views = {"heatmap": {"datasets": { "dataset_test": {}}}}

    with pytest.raises(ValueError, match="Grid position not found for view"):
        _ = build_config(template(views=views))


def test_double_grid_reference_raises(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:

    # View field with double grid info
    views = {"heatmap":
        {"datasets": { "dataset_test": {
            "grid_xywh": [4, 5, 6, 7]
        }},
        "grid_xywh": [2, 3, 4, 5]}
    }

    with pytest.raises(ValueError, match="View 'heatmap': 'grid_xywh' cannot be specified twice"):
        _ = build_config(template(views=views))


@pytest.mark.parametrize(("grid", "offset"), [
    pytest.param([3, 3, 10, 5], None, id="wider-than-grid"),
    pytest.param([4, 3, 0, 5], None, id="zero-width"),
    pytest.param([0, 0, 6, 0], None, id="zero-height"),
    pytest.param([0, 0, 6, 6], [-1, 0], id="negative-x-after-offset"),
    pytest.param([0, 0, 6, 6], [0, -1], id="negative-y-after-offset"),
    pytest.param([0, 0, 6, 6], [7, 0], id="pushed-out-by-offset"),
])
def test_view_out_grid_boundary_raises(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    grid: list[int],
    offset: list[int] | None,
) -> None:
    with pytest.raises(ValueError, match="out of the grid boundaries"):
        _ = build_config(template(views={"heatmap": view_field(grid=grid)}, grid_offset=offset))


@pytest.mark.parametrize(("grid", "offset"), [
    pytest.param([6, 0, 6, 6], None, id="ends-on-last-column"),
    pytest.param([0, 0, 6, 6], [6, 0], id="offset-to-last-column"),
])
def test_view_on_grid_edge_accepted(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    grid: list[int],
    offset: list[int] | None,
) -> None:
    config = build_config(template(views={"heatmap": view_field(grid=grid)}, grid_offset=offset))

    x, _, w, _ = get_view_xywh(get_view(config, "heatmap"))
    assert x + w == MAX_VITESSCE_GRID_WIDTH


def test_view_grid_from_template(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    config = build_config(template(views={"heatmap": view_field(grid=[2, 3, 4, 5])}))

    assert get_view_xywh(get_view(config, "heatmap")) == [2, 3, 4, 5]


def test_view_grid_shifted_by_offset(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    views = {"heatmap": {"grid_xywh": [0, 0, 6, 6], "datasets": ["dataset_test"]}}
    config = build_config(template(views=views, grid_offset=[2, 3]))

    assert get_view_xywh(get_view(config, "heatmap")) == [2, 3, 6, 6]


def test_dataset_grid_not_shifted_by_offset(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    views = {
        "heatmap": {
            "datasets": {
                "dataset_test": {"grid_xywh": [0, 0, 4, 4]},
            }
        }
    }
    config = build_config(template(
        views=views,
        grid_offset=[3, 3]))

    assert get_view_xywh(get_view(config, "heatmap")) == [0, 0, 4, 4]


def test_view_built_once_per_listed_dataset(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    views = {
        "scatterplot": {"grid_xywh": [0, 0, 6, 6], "datasets": ["dataset_test"]},
        "heatmap": {"grid_xywh": [0, 6, 6, 6], "datasets": ["dataset_test", "dataset_test_2"]},
    }
    config = build_config(template(
        views=views,
        additional_datasets={"dataset_test": {}, "dataset_test_2": {}}))

    scatterplots = [v for v in config["layout"] if v["component"] == "scatterplot"]
    heatmaps = [v for v in config["layout"] if v["component"] == "heatmap"]
    assert [get_dataset_name_per_view(config, v) for v in scatterplots] == ["dataset_test"]
    assert sorted(get_dataset_name_per_view(config, v) for v in heatmaps) == ["dataset_test", "dataset_test_2"]


def test_offset_applied_per_dataset(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    views = {"heatmap": {"grid_xywh": [0, 0, 6, 6], "datasets": ["dataset_test", "dataset_test_2"]}}
    config = build_config(template(
        views=views,
        additional_datasets={
            "dataset_test": {"grid_offset_xy": [0, 0]},
            "dataset_test_2": {"grid_offset_xy": [6, 2]}}))

    grids = {get_dataset_name_per_view(config, v): get_view_xywh(v) for v in config["layout"]}
    assert grids == {"dataset_test": [0, 0, 6, 6], "dataset_test_2": [6, 2, 6, 6]}


def test_feature_list_default_props(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    config = build_config(template(views={"feature_list": view_field()}))

    props = get_view(config, "featureList")["props"]
    assert props["enableMultiSelect"] is True
    assert props["requireShiftForMultiSelect"] is False


def test_template_props_merged_over_defaults(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    view = view_field(props={"requireShiftForMultiSelect": True, "title": "Genes"})
    config = build_config(template(views={"feature_list": view}))

    props = get_view(config, "featureList")["props"]
    assert props["enableMultiSelect"] is True
    assert props["requireShiftForMultiSelect"] is True
    assert props["title"] == "Genes"


def test_template_props_on_view_without_defaults(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    config = build_config(template(views={"heatmap": view_field(props={"transpose": True})}))

    assert get_view(config, "heatmap")["props"] == {"transpose": True}
