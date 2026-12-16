import anndata as ad
import dask.dataframe as dd
import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Polygon
from spatialdata import SpatialData
from spatialdata.models import PointsModel, ShapesModel, TableModel
from spatialdata.transformations import Scale, get_transformation

from cellxpatient.preprocess import add_global_centroids, prepare_transcripts
from cellxpatient.settings import CENTROIDS_KEY


def test_add_global_centroids_applies_boundaries_transform():
    # Boundaries in microns, drawn at 2 pixels per micron in x and 4 in y
    polygons = gpd.GeoDataFrame(
        geometry=[
            Polygon([(0, 0), (2, 0), (2, 2), (0, 2)]),
            Polygon([(10, 10), (12, 10), (12, 12), (10, 12)]),
        ],
        index=pd.Index(["a", "b"], name="cell_id"),
    )
    shapes = ShapesModel.parse(
        polygons, transformations={"global": Scale([2.0, 4.0], axes=("x", "y"))}
    )
    table = ad.AnnData(
        X=np.ones((2, 1), dtype="float32"),
        obs=pd.DataFrame(
            {"cell_id": ["a", "b"], "region": pd.Categorical(["cells"] * 2)},
            index=["0", "1"],
        ),
        obsm={"spatial": np.array([[1.0, 1.0], [11.0, 11.0]])},
    )
    table = TableModel.parse(
        table, region="cells", region_key="region", instance_key="cell_id"
    )
    sdata = SpatialData(shapes={"cells": shapes}, tables={"table": table})

    scale = add_global_centroids(sdata, "cells")

    assert scale == [2.0, 4.0]
    np.testing.assert_allclose(
        sdata.tables["table"].obsm[CENTROIDS_KEY], [[2.0, 4.0], [22.0, 44.0]]
    )
    # Microns kept for other readers
    np.testing.assert_allclose(
        sdata.tables["table"].obsm["spatial"], [[1.0, 1.0], [11.0, 11.0]]
    )


def test_prepare_transcripts_filters_codes_and_keeps_transform():
    rng = np.random.default_rng(0)
    n = 40
    points = pd.DataFrame(
        {
            "x": rng.uniform(0, 100, n),
            "y": rng.uniform(0, 100, n),
            "z": rng.uniform(0, 10, n),
            "feature_name": pd.Categorical(rng.choice(["B", "A", "NegControl"], n)),
            "qv": rng.uniform(0, 40, n),
            "cell_id": ["c"] * n,
        }
    )
    points["is_gene"] = points["feature_name"] != "NegControl"
    scale = Scale([2.0, 2.0, 1.0], axes=("x", "y", "z"))
    sdata = SpatialData(
        points={
            "transcripts": PointsModel.parse(
                dd.from_pandas(points, npartitions=2),
                feature_key="feature_name",
                transformations={"global": scale},
            )
        }
    )

    n_control, n_low_qv = prepare_transcripts(sdata, pd.Index(["A", "B"]))

    kept = sdata.points["transcripts"].compute()
    is_gene = points["is_gene"]
    assert n_control == (~is_gene).sum()
    assert n_low_qv == (is_gene & (points["qv"] < 20)).sum()  # noqa: PLR2004
    assert len(kept) == (is_gene & (points["qv"] >= 20)).sum()  # noqa: PLR2004
    # Codes index table's var names, whatever order points' categories have
    names = kept["feature_name"].astype(str)
    assert (kept["feature_name_codes"] == names.map({"A": 0, "B": 1})).all()
    # Viewer needs dictionary-encoded columns rightmost
    assert kept.columns[-1] == "feature_name"
    assert get_transformation(sdata.points["transcripts"]) == scale
