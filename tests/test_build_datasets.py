from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from cellxpatient.datasets import DatasetError
from cellxpatient.settings import DATA_URL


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
