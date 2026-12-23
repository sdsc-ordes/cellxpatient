from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from cellxpatient.build import resolve_layer_values

VIEWS = {
    "scatterplot": {"grid_xywh": [0, 0, 6, 6], "datasets": ["dataset_test"]},
    "heatmap": {"grid_xywh": [6, 0, 6, 6], "datasets": ["dataset_test"]},
    "spatial": {"grid_xywh": [6, 6, 6, 6], "datasets": ["dataset_test"]}
}


def coordination_field(**extra: Any) -> dict[str, Any]:
    space = {
        "datasets": ["dataset_test"],
        "views": ["scatterplot", "heatmap"],
        "values": {"obsType": "cell", "featureValueColormapRange": [0.0, 1.0]},
    }
    return {"global": {**space, **extra}}


@pytest.mark.parametrize(("overrides", "message"), [
    ({"datasets": ["dataset_tset"]},
        "Dataset 'dataset_tset' referenced in coordination space 'global'",
    ),
    ({"views": ["heatmapp"]},
        "View 'heatmapp' referenced in coordination space 'global'",
    ),
])
def test_invalid_coordination_reference_raises(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    overrides: dict[str, Any],
    message: str,
) -> None:
    coordination = coordination_field(**overrides)

    with pytest.raises(ValueError, match=message):
        _ = build_config(template(views=VIEWS, coordination=coordination))


@pytest.mark.parametrize(("coord_type", "value"), [
    ("obsType", "cell"),
    ("featureValueColormapRange", [0.0, 1.0]),
])
def test_coordination_type_in_config_views(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    coord_type: str,
    value: str | list[str],
) -> None:
    coordination_space = coordination_field()
    config = build_config(template(views=VIEWS, coordination=coordination_space))

    for view in config["layout"]:
        if view["component"] in coordination_space["global"]["views"]:
            scope = view["coordinationScopes"][coord_type]
            assert config["coordinationSpace"][coord_type][scope] == value


@pytest.mark.parametrize(("layer_view", "message"), [
    ("heatmap", "view 'heatmap' is not a spatial only view"),
    ("layer_controller", "is not linked to dataset 'dataset_test'"),
])
def test_invalid_layer_view_raises(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    layer_view: str,
    message: str,
) -> None:
    coordination = coordination_field(
        views=[], per_layer={"image_layer": {"values": {}, "views": [layer_view]}})

    with pytest.raises(ValueError, match=message):
        _ = build_config(template(
            dataset_type="spatialdata_zarr", views=VIEWS, coordination=coordination))


@pytest.mark.parametrize("layer", [
    ({"image_layer": {"values": {"spatialLayerOpacity": 0.3}}}),
    ({"segmentation_layer": {"cell_channel": {"values": {"spatialLayerOpacity": 0.3}}}}),
])
def test_explicit_layer_values_in_config(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
    layer: dict[str, Any],
) -> None:
    per_layer = {name: {**content, "views": ["spatial"]} for name, content in layer.items()}
    config = build_config(template(
        dataset_type="spatialdata_zarr",
        views=VIEWS,
        coordination=coordination_field(views=[], per_layer=per_layer)))

    assert list(config["coordinationSpace"]["spatialLayerOpacity"].values()) == [0.3]


@pytest.mark.parametrize(("layer", "expected"), [
    ({},
        {"opacity": 1}),
    ({"inherit": True},
        {"opacity": 1, "obsType": "cell", "featureType": "gene"}),
    ({"values": {"obsType": "spot"}, "inherit": True},
        {"obsType": "spot", "featureType": "gene"}),
    ({"inherit_values": ["obsType"]}, {"opacity": 1, "obsType": "cell"}),
])
def test_resolve_layer_values(
    layer: dict[str, Any],
    expected: dict[str, Any]
) -> None:
    scopes = {"obsType": "cell", "featureType": "gene"}

    assert resolve_layer_values({"values": {"opacity": 1}, **layer}, scopes) == expected


def test_resolve_layer_values_conflict_raises() -> None:
    layer = {"values": {"obsType": "spot"}, "inherit_values": ["obsType"]}

    with pytest.raises(ValueError, match="Cannot inherit coordination type obsType"):
        _ = resolve_layer_values(layer, {"obsType": "cell"})


def test_channel_inherits_scope_of_coordination_space(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    per_layer = {"segmentation_layer": {"cell_channel": {"inherit": True}, "views": ["spatial"]}}
    config = build_config(template(
        dataset_type="spatialdata_zarr",
        views=VIEWS,
        coordination=coordination_field(views=["heatmap"], per_layer=per_layer)))

    heatmap = next(view for view in config["layout"] if view["component"] == "heatmap")
    meta_scopes = next(iter(config["coordinationSpace"]["metaCoordinationScopesBy"].values()))
    channel_scopes = meta_scopes["segmentationChannel"]["featureValueColormapRange"]

    # Same scope, so colormap in heatmap has same range
    assert list(channel_scopes.values()) == [heatmap["coordinationScopes"]["featureValueColormapRange"]]


def test_scope_shared_only_by_listed_views_across_datasets(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    datasets = ["dataset_test", "dataset_test_2"]
    views = {
        "heatmap": {"grid_xywh": [0, 0, 6, 6], "datasets": datasets},
        "scatterplot": {"grid_xywh": [6, 0, 6, 6], "datasets": datasets},
    }
    config = build_config(template(
        views=views,
        coordination=coordination_field(datasets=datasets, views=["heatmap"]),
        additional_datasets={"dataset_test": {}, "dataset_test_2": {}}))

    scopes = {"heatmap": [], "scatterplot": []}
    for view in config["layout"]:
        scopes[view["component"]].append(view["coordinationScopes"].get("featureValueColormapRange"))

    first, second = scopes["heatmap"]
    assert first is not None
    assert first == second
    assert scopes["scatterplot"] == [None, None]


def test_channel_inherits_scope_of_earlier_coordination_space(
    build_config: Callable[..., dict[str, Any]],
    template: Callable[..., Path],
) -> None:
    coordination = {
        "genes": {
            "datasets": ["dataset_test"],
            "views": ["heatmap"],
            "values": {"featureValueColormapRange": [0, 1]},
        },
        "layers": {
            "datasets": ["dataset_test"],
            "views": [],
            "values": {},
            "per_layer": {
                "segmentation_layer": {"cell_channel": {"inherit": True}, "views": ["spatial"]},
            },
        },
    }
    config = build_config(template(
        dataset_type="spatialdata_zarr", views=VIEWS, coordination=coordination))

    heatmap = next(view for view in config["layout"] if view["component"] == "heatmap")
    meta_scopes = next(iter(config["coordinationSpace"]["metaCoordinationScopesBy"].values()))
    channel_scopes = meta_scopes["segmentationChannel"]["featureValueColormapRange"]

    assert list(channel_scopes.values()) == [heatmap["coordinationScopes"]["featureValueColormapRange"]]
