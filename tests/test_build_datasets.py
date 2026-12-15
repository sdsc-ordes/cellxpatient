from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
import zarr

from cellxpatient.datasets import DatasetError
from cellxpatient.settings import CENTROIDS_KEY, DATA_URL


def test_name_and_description_config(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path]
) -> None:
    """Config view should have same name and description info as template"""
    config = build_config(template())

    assert "Test template" == config["description"]
    assert "Test" == config["name"]


def test_anndata_dataset_presence_and_type(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path]
) -> None:
    config = build_config(template())

    assert "dataset_test" == config["datasets"][0]["name"]
    assert "anndata.zarr" == config["datasets"][0]["files"][0]["fileType"]


def test_sample_sets_file_in_dataset_with_sample_comparison(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path]
) -> None:
    config = build_config(template(sample_comparison=True))

    filetypes = [file["fileType"] for file in config["datasets"][0]["files"]]
    assert "sampleSets.csv" in filetypes

    sample_sets_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "sampleSets.csv")

    assert sample_sets_file["options"]["sampleIndex"] == "sample"
    assert {"name" : "disease", "column": "disease"} in sample_sets_file["options"]["sampleSets"]
    assert "sampleType" in sample_sets_file["coordinationValues"]


def test_sample_edges_file_in_dataset_with_sample_comparison(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path]
) -> None:
    config = build_config(template(sample_comparison=True))

    filetypes = [file["fileType"] for file in config["datasets"][0]["files"]]
    assert "sampleEdges.anndata.zarr" in filetypes

    sample_edges_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "sampleEdges.anndata.zarr")

    assert "obsType" in sample_edges_file["coordinationValues"]
    assert "sampleType" in sample_edges_file["coordinationValues"]
    assert sample_edges_file["options"]["path"] == "obs/sample"


def test_sample_sets_csv_creation_with_sample_comparison(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    data_dir: Path,
    adata_zarr: str
) -> None:
    config = build_config(template(sample_comparison=True))

    sample_sets_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "sampleSets.csv")

    sample_sets_csv = adata_zarr.replace(".zarr", "_samples.csv")
    assert sample_sets_file["url"] == f"{DATA_URL}/{sample_sets_csv}"
    assert (data_dir / sample_sets_csv).exists()


def test_default_anndata_options(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    adata_zarr: str
) -> None:
    config = build_config(template(sample_comparison=True))

    anndata_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "anndata.zarr")
    anndata_options = anndata_file["options"]

    assert anndata_file["url"] == f"{DATA_URL}/{adata_zarr}"
    assert anndata_options["obsEmbedding"][0]["embeddingType"] == "UMAP"
    assert anndata_options["obsEmbedding"][0]["path"] == "obsm/X_umap"
    assert anndata_options["obsSets"][0]["name"] == "Cell Type"
    assert anndata_options["obsSets"][0]["path"] == "obs/pred_cell_type"
    assert anndata_options["obsFeatureMatrix"]["initialFeatureFilterPath"] == "var/highly_variable"
    assert anndata_options["obsFeatureMatrix"]["path"] == "X"


def test_default_anndata_options_overriden(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path]
) -> None:
    options = {
        "obs_set_paths": ["obs/pred_cell_type_filtered"],
        "obs_set_names": ["Filtered Cell Type"],
        "initial_feature_filter_path": "var/top_highly_variable",
    }
    config = build_config(template(sample_comparison=True, data=options))

    anndata_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "anndata.zarr")
    anndata_options = anndata_file["options"]

    assert anndata_options["obsSets"][0]["name"] == "Filtered Cell Type"
    assert anndata_options["obsSets"][0]["path"] == "obs/pred_cell_type_filtered"
    assert anndata_options["obsFeatureMatrix"]["initialFeatureFilterPath"] == "var/top_highly_variable"


@pytest.mark.parametrize(("data", "missing"), [
    ({"obs_set_paths": ["obs/not_a_column"]}, "obs/not_a_column"),
    ({"obs_embedding_paths": ["obsm/X_pca"]}, "obsm/X_pca"),
    ({"initial_feature_filter_path": "var/nothing"}, "var/nothing")
])
def test_missing_anndata_path_raises(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    data: dict[str, list[str] | str],
    missing: str
) -> None:
    with pytest.raises(DatasetError, match=missing):
        _ = build_config(template(data=data))


def test_missing_sample_column_raises(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
) -> None:
    with pytest.raises(DatasetError, match="not_a_column"):
        _ = build_config(template(sample_comparison=True, sample_grouping_col="not_a_column"))


def test_cell_level_grouping_column_raises(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
):
    with pytest.raises(DatasetError, match="vary within a sample"):
        _ = build_config(template(sample_comparison=True, sample_grouping_col="pred_cell_type_filtered"))


def test_default_spatial_options(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    spatial_zarr: str
) -> None:
    config = build_config(template(dataset_type="spatialdata_zarr", sample_comparison=True))

    spatial_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "spatialdata.zarr")
    spatial_options = spatial_file["options"]
    spatial_coord = spatial_file["coordinationValues"]

    assert spatial_file["url"] == f"{DATA_URL}/{spatial_zarr}"
    assert spatial_options["image"]["path"] == "images/morphology_focus"
    assert spatial_options["obsFeatureMatrix"]["path"] == "tables/table/X"
    assert spatial_coord["obsType"] == "cell"
    assert spatial_coord["featureType"] == "gene"
    assert spatial_coord["featureValueType"] == "expression"

    shapes_files = [file for file in config["datasets"][0]["files"]
        if file["fileType"] == "shapes.spatialdata.zarr"]
    shapes_paths = [file["options"]["path"] for file in shapes_files]

    assert "shapes/nucleus_boundaries" in shapes_paths
    assert "shapes/cell_boundaries" in shapes_paths


def test_default_spatial_options_overriden(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
) -> None:
    options = {
        "image_path": "images/another_image",
        "obs_set_names": ["Cell Type"],
        "obs_set_paths": ["tables/table/obs/pred_cell_type"],
    }
    config = build_config(template(dataset_type="spatialdata_zarr", data=options, sample_comparison=True))

    spatial_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "spatialdata.zarr")
    spatial_options = spatial_file["options"]

    assert spatial_options["image"]["path"] == "images/another_image"
    assert spatial_options["obsSets"]["obsSets"][0]["path"] == "tables/table/obs/pred_cell_type"
    assert spatial_options["obsSets"]["obsSets"][0]["name"] == "Cell Type"


SPOT_OPTIONS = {
    "obs_seg_paths": [],
    "obs_spots_path": "shapes/spots",
}


@pytest.fixture
def spot_store(data_dir: Path, spatial_zarr: str) -> str:
    store_path = data_dir / spatial_zarr
    root = zarr.open_group(store_path, mode="r+")
    root.require_group("shapes/spots")
    root.require_group(f"tables/table/obsm/{CENTROIDS_KEY}")
    pd.DataFrame({"radius": [4.5, 4.5]}).to_parquet(
        store_path / "shapes" / "spots" / "shapes.parquet"
    )
    return spatial_zarr


def test_spot_dataset_reads_spots_without_segmentations(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    spot_store: str,
) -> None:
    config = build_config(template(dataset_type="spatialdata_zarr", data=SPOT_OPTIONS))

    files = config["datasets"][0]["files"]
    spatial_file = next(file for file in files if file["fileType"] == "spatialdata.zarr")

    assert spatial_file["options"]["obsSpots"]["path"] == "shapes/spots"
    assert spatial_file["coordinationValues"]["obsType"] == "spot"
    assert not [file for file in files if file["fileType"] == "shapes.spatialdata.zarr"]
    # Spot layer builds own lasso index, so centroids are not served
    assert not [file for file in files if file["fileType"] == "anndata.zarr"]


def test_spot_layer_reads_radius_from_store(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    spot_store: str,
) -> None:
    template_path = template(dataset_type="spatialdata_zarr", data=SPOT_OPTIONS)
    with open(template_path) as handle:
        content = yaml.safe_load(handle)
    content["views"] = {
        view: {"datasets": ["dataset_test"], "grid_xywh": [0, 0, 1, 1]}
        for view in ("spatial", "layer_controller")
    }
    content["coordination"] = {
        "global": {
            "datasets": ["dataset_test"],
            "views": [],
            "values": {"obsType": "spot"},
            "per_layer": {
                "spot_layer": {
                    "inherit": True,
                    "values": {"spatialSpotFilled": True},
                    "views": ["spatial", "layer_controller"],
                }
            },
        }
    }
    with open(template_path, "w") as handle:
        yaml.safe_dump(content, handle)

    config = build_config(template_path)

    space = config["coordinationSpace"]
    assert list(space["spatialSpotRadius"].values()) == [4.5]
    assert list(space["spatialSpotFilled"].values()) == [True]
    assert "spotLayer" in space


METRIC_OPTIONS = {
    "obs_metric_paths": [
        "tables/table/obs/cell_area",
        "tables/table/obs/transcript_counts",
    ],
}


@pytest.fixture
def metric_store(data_dir: Path, spatial_zarr: str) -> str:
    obs = zarr.open_group(data_dir / spatial_zarr, mode="r+").require_group("tables/table/obs")
    _ = obs.create_array("cell_area", shape=(2,), dtype="float64")
    _ = obs.create_array("transcript_counts", shape=(2,), dtype="int32")
    return spatial_zarr


def write_segmentation_template(
    template: Callable[..., Path],
    data: dict[str, Any] | None,
    metric_channel: dict[str, Any] | None = None,
    metric_list: bool = False,
) -> Path:
    template_path = template(dataset_type="spatialdata_zarr", data=data)
    with open(template_path) as handle:
        content = yaml.safe_load(handle)
    view_names = ["spatial", "layer_controller", *(["metric_list"] if metric_list else [])]
    content["views"] = {
        view: {"datasets": ["dataset_test"], "grid_xywh": [0, 0, 1, 1]}
        for view in view_names
    }
    content["coordination"] = {
        "global": {
            "datasets": ["dataset_test"],
            "views": [],
            "values": {"obsType": "cell"},
            "per_layer": {
                "segmentation_layer": {
                    "cell_channel": {"inherit": True},
                    "metric_channel": metric_channel or {"values": {"spatialSegmentationFilled": True}},
                    "views": ["spatial", "layer_controller"],
                }
            },
        }
    }
    with open(template_path, "w") as handle:
        yaml.safe_dump(content, handle)
    return template_path


def read_layer_scopes(config: dict[str, Any]) -> list[tuple[str, dict[str, str]]]:
    space = config["coordinationSpace"]
    meta_by = next(iter(space["metaCoordinationScopesBy"].values()))
    layer_scopes = next(iter(space["metaCoordinationScopes"].values()))["segmentationLayer"]
    layers = []
    for layer in layer_scopes:
        channel = meta_by["segmentationLayer"]["segmentationChannel"][layer][0]
        scope_names = {
            coord_type: scopes[channel]
            for coord_type, scopes in meta_by["segmentationChannel"].items()
            if channel in scopes
        }
        layers.append((space["fileUid"][layer], scope_names))
    return layers


def read_layers(config: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    space = config["coordinationSpace"]
    return [
        (file_uid, {coord_type: space[coord_type][name] for coord_type, name in names.items()})
        for file_uid, names in read_layer_scopes(config)
    ]


def test_metric_columns_get_own_file(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    metric_store: str,
) -> None:
    config = build_config(template(dataset_type="spatialdata_zarr", data=METRIC_OPTIONS))

    metric_file = next(file for file in config["datasets"][0]["files"]
        if "obsFeatureColumns" in file["options"])

    assert metric_file["url"] == f"{DATA_URL}/{metric_store}/tables/table"
    assert metric_file["options"]["obsFeatureColumns"] == [
        {"path": "obs/cell_area"}, {"path": "obs/transcript_counts"}
    ]
    assert metric_file["coordinationValues"] == {"obsType": "metric", "featureType": "metric"}


def test_metric_layer_below_cells_on_cell_polygons(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    metric_store: str,
) -> None:
    config = build_config(write_segmentation_template(template, METRIC_OPTIONS))

    (metric_uid, metric), (cell_uid, cell) = read_layers(config)

    assert metric_uid == cell_uid == "cell"
    assert cell["obsType"] == "cell"
    assert metric["obsType"] == "metric"
    assert metric["featureType"] == "metric"
    assert metric["obsColorEncoding"] == "geneSelection"
    # First listed column shown until another is picked
    assert metric["featureSelection"] == ["cell_area"]
    assert metric["spatialSegmentationFilled"] is True


def test_metric_list_shares_metric_layer_selection(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    metric_store: str,
) -> None:
    config = build_config(write_segmentation_template(template, METRIC_OPTIONS, metric_list=True))

    space = config["coordinationSpace"]
    metric_list = next(view for view in config["layout"] if view["component"] == "featureList")
    list_scopes = metric_list["coordinationScopes"]
    (_, metric_scopes), _ = read_layer_scopes(config)

    assert space["obsType"][list_scopes["obsType"]] == "metric"
    assert space["featureType"][list_scopes["featureType"]] == "metric"
    for coord_type in ("obsColorEncoding", "featureSelection"):
        assert list_scopes[coord_type] == metric_scopes[coord_type]
    # Single selection, unlike gene list
    assert "enableMultiSelect" not in metric_list.get("props", {})


@pytest.mark.parametrize("channel", [
    {"values": {"featureSelection": ["umi_counts"]}},
    {"values": {"featureType": "gene"}},
    {"values": {"obsColorEncoding": "spatialChannelColor"}},
    # Inherited global obsType counts too
    {"inherit": True},
])
def test_metric_channel_cannot_set_metric_keys(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    metric_store: str,
    channel: dict[str, Any],
) -> None:
    template_path = write_segmentation_template(template, METRIC_OPTIONS, metric_channel=channel)

    with pytest.raises(ValueError, match="obs_metric_paths"):
        _ = build_config(template_path)


def test_metric_list_needs_metric_columns(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
) -> None:
    template_path = write_segmentation_template(template, None, metric_list=True)

    with pytest.raises(ValueError, match="obs_metric_paths"):
        _ = build_config(template_path)


def test_metric_list_cannot_join_coordination_views(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    metric_store: str,
) -> None:
    template_path = write_segmentation_template(template, METRIC_OPTIONS, metric_list=True)
    with open(template_path) as handle:
        content = yaml.safe_load(handle)
    content["coordination"]["global"]["views"] = ["metric_list"]
    with open(template_path, "w") as handle:
        yaml.safe_dump(content, handle)

    with pytest.raises(ValueError, match="build links it"):
        _ = build_config(template_path)


def test_64_bit_metric_column_raises(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
    data_dir: Path,
    spatial_zarr: str,
) -> None:
    obs = zarr.open_group(data_dir / spatial_zarr, mode="r+").require_group("tables/table/obs")
    _ = obs.create_array("transcript_counts", shape=(2,), dtype="int64")
    data = {"obs_metric_paths": ["tables/table/obs/transcript_counts"]}

    with pytest.raises(DatasetError, match="transcript_counts"):
        _ = build_config(template(dataset_type="spatialdata_zarr", data=data))


def test_no_metric_layer_without_metric_column(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
) -> None:
    config = build_config(write_segmentation_template(template, None))

    files = config["datasets"][0]["files"]
    assert not [file for file in files if "obsFeatureColumns" in file["options"]]
    assert [values["obsType"] for _, values in read_layers(config)] == ["cell"]


def test_missing_metric_column_raises(
    build_config: Callable[...,dict[str,Any]],
    template: Callable[..., Path],
) -> None:
    with pytest.raises(DatasetError, match="transcript_counts"):
        _ = build_config(template(dataset_type="spatialdata_zarr", data=METRIC_OPTIONS))
