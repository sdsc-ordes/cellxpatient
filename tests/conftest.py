import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anndata as ad
import numpy as np
import pandas as pd
import pytest
import yaml
import zarr
from scipy.sparse import csc_matrix

from cellxpatient import build, datasets, preprocess, serve, settings


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    fake_data_dir = tmp_path / "data_dir"
    fake_data_dir.mkdir()
    for module in [settings, serve, datasets, build, preprocess]:
        monkeypatch.setattr(module, "DATA_DIR", fake_data_dir)
    return fake_data_dir


@pytest.fixture
def adata(
) -> ad.AnnData:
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
    return adata


@pytest.fixture
def adata_zarr(
    adata: ad.AnnData,
    data_dir: Path
) -> str:
    adata.write_zarr(data_dir / "anndata_test.zarr")
    return "anndata_test.zarr"


@pytest.fixture
def spatial_zarr(
    adata: ad.AnnData,
    data_dir: Path
) -> str:
    root_path = data_dir / "spatial_test.zarr"
    root = zarr.open_group(root_path, mode="w")
    for group in ["images/morphology_focus", "images/another_image", "shapes/cell_boundaries", "shapes/nucleus_boundaries"]:
        root.require_group(group)
    adata.write_zarr(root_path / "tables" / "table")
    return "spatial_test.zarr"


@pytest.fixture
def template(
    data_dir: Path,
    adata_zarr: str,
    spatial_zarr: str,
) -> Callable[..., Path]:

    def _make_template(  # noqa: PLR0913
        *,
        dataset_type: str = "anndata_zarr",
        sample_comparison: bool = False,
        sample_grouping_col: str = "disease",
        data: dict[str, Any] | None = None,
        views: dict[str, Any] | None = None,
        coordination: dict[str, Any] | None = None,
        grid_offset: list[int] | None = None,
        additional_datasets: dict[str, Any] | None = None,
    ) -> Path:
        if dataset_type == "anndata_zarr":
            path = adata_zarr
        else:
            path = spatial_zarr
        template: dict[str,Any] = {
            "name": "Test",
            "description": "Test template",
            "datasets":
            {
                "dataset_test": {
                    "dataset_path": path,
                    "type": dataset_type,
                }
            },
            "views": views if views else {},
            "coordination":
                coordination if coordination else {}
        }
        if data:
            template["datasets"]["dataset_test"]["data"] = data

        if grid_offset:
            template["datasets"]["dataset_test"]["grid_offset_xy"] = grid_offset

        if sample_comparison:
            template["datasets"]["dataset_test"]["sample_comparison"] = {
                "sample_id_col": "sample",
                "sample_grouping_cols": [sample_grouping_col]
            }

        if additional_datasets:
            base = template["datasets"].pop("dataset_test")
            template["datasets"] = {
                name: {**base, **kwargs}
                for name, kwargs in additional_datasets.items()
            }

        template_path = data_dir / "template.yaml"
        with open(template_path, 'w') as f:
            yaml.safe_dump(template, f)

        return template_path

    return _make_template


@pytest.fixture
def build_config(
) -> Callable[[Path], dict[str,Any]]:
    def _build(
        template_path: Path
    ) -> dict[str,Any]:
        config_path = build.build_config(template_path)
        with open(config_path, "r") as f:
            config = json.load(f)
        return config
    return _build
