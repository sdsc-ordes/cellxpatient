import json
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import pytest
import yaml
from scipy.sparse import csc_matrix

from cellxpatient.build import build_config
from cellxpatient.datasets import DatasetError
from cellxpatient.settings import DATA_URL


@pytest.fixture
def adata_zarr(data_dir):
    obs = pd.DataFrame(
        {
            "sample": ["S1", "S1", "S2"],
            "disease": ["diseaseA", "diseaseA", "healthy"],
            "pred_cell_type": pd.Categorical(["cellA", "cellA", "cellB"]),
            "pred_cell_type_filtered": pd.Categorical(["cellX", "cellY", "cellZ"]),
        }, index= ["c1", "c2", "c3"])
    adata = ad.AnnData(
        X=csc_matrix(np.ones((3, 2), dtype=np.float32)),
        obs=obs,
        var=pd.DataFrame({
            "highly_variable": [True, False],
            "top_highly_variable": [True, False]}, index=["g1", "g2"]),
        obsm={"X_umap": np.zeros((3, 2), dtype=np.float32)},
    )
    adata.write_zarr(data_dir / "anndata_test.zarr")
    return "anndata_test.zarr"


@pytest.fixture
def template(
    data_dir,
    adata_zarr
):

    def _make_template(
        dataset_type: str = "anndata_zarr",
        sample_comparison: bool = False,
        sample_grouping_col: str = "disease",
        data: dict | None = None
    ) -> dict:
        template = {
            "name": "Test",
            "description": "Test template",
            "datasets":
            {
                "dataset_test": {
                    "dataset_path": adata_zarr,
                    "type": dataset_type,
                }
            },
            "views": {},
            "coordination":
                {}
        }
        if data:
            template["datasets"]["dataset_test"]["data"] = data

        if sample_comparison:
            template["datasets"]["dataset_test"]["sample_comparison"] = {
                "sample_id_col": "sample",
                "sample_grouping_cols": [sample_grouping_col]
            }

        template_path = data_dir / "template.yaml"
        with open(template_path, 'w') as f:
            yaml.safe_dump(template, f)

        return template_path

    return _make_template



def _build_config(template_path) -> tuple[dict, Path]:
    config_path = build_config(template_path)
    with open(config_path, "r") as f:
        config = json.load(f)
    return config, config_path


def test_name_and_description_config(template):
    """Config view should have same name and description info as template"""
    config, _ = _build_config(template())

    assert "Test template" == config["description"]
    assert "Test" == config["name"]


def test_anndata_dataset_presence_and_type(template):
    config, _ = _build_config(template())

    assert "dataset_test" == config["datasets"][0]["name"]
    assert "anndata.zarr" == config["datasets"][0]["files"][0]["fileType"]


def test_sample_sets_file_in_dataset_with_sample_comparison(
    template, adata_zarr):
    config, _ = _build_config(template(sample_comparison=True))

    filetypes = [file["fileType"] for file in config["datasets"][0]["files"]]
    assert "sampleSets.csv" in filetypes

    sample_sets_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "sampleSets.csv")

    assert sample_sets_file["options"]["sampleIndex"] == "sample"
    assert {"name" : "disease", "column": "disease"} in sample_sets_file["options"]["sampleSets"]
    assert "sampleType" in sample_sets_file["coordinationValues"]


def test_sample_edges_file_in_dataset_with_sample_comparison(
    template, adata_zarr):
    config, _ = _build_config(template(sample_comparison=True))

    filetypes = [file["fileType"] for file in config["datasets"][0]["files"]]
    assert "sampleEdges.anndata.zarr" in filetypes

    sample_edges_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "sampleEdges.anndata.zarr")

    assert "obsType" in sample_edges_file["coordinationValues"]
    assert "sampleType" in sample_edges_file["coordinationValues"]
    assert sample_edges_file["options"]["path"] == "obs/sample"


def test_sample_sets_csv_creation_with_sample_comparison(
    template, data_dir, adata_zarr):
    config, _ = _build_config(template(sample_comparison=True))

    sample_sets_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "sampleSets.csv")

    sample_sets_csv = adata_zarr.replace(".zarr", "_samples.csv")
    assert sample_sets_file["url"] == f"{DATA_URL}/{sample_sets_csv}"
    assert (data_dir / sample_sets_csv).exists()


def test_default_anndata_options(
    template, adata_zarr
):

    config, _ = _build_config(template(sample_comparison=True))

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
    template, adata_zarr
):
    options = {
        "obs_set_paths": ["obs/pred_cell_type_filtered"],
        "obs_set_names": ["Filtered Cell Type"],
        "initial_feature_filter_path": "var/top_highly_variable",
    }
    config, _ = _build_config(template(sample_comparison=True, data=options))

    anndata_file = next(file for file in config["datasets"][0]["files"]
        if file["fileType"] == "anndata.zarr")
    anndata_options = anndata_file["options"]

    assert anndata_options["obsSets"][0]["name"] == "Filtered Cell Type"
    assert anndata_options["obsSets"][0]["path"] == "obs/pred_cell_type_filtered"
    assert anndata_options["obsFeatureMatrix"]["initialFeatureFilterPath"] == "var/top_highly_variable"


@pytest.mark.parametrize("data", "missing", [
    ({"obs_set_paths": ["obs/not_a_column"]}, "obs/not_a_column"),
    ({"obs_embedding_paths": ["obsm/X_pca"]}, "obsm/X_pca"),
    ({"initial_feature_filter_path": "var/nothing"}, "var/nothing")
])
def test_missing_anndata_path_raises(template, data, missing):
    with pytest.raises(DatasetError, match=missing):
        build_config(template(data=data))


def test_missing_sample_column_raises(template):
    with pytest.raises(DatasetError, match="not_a_column"):
        build_config(template(sample_comparison=True, sample_grouping_col="not_a_column"))
