import anndata as ad
import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Polygon
from spatialdata import SpatialData
from spatialdata.models import ShapesModel, TableModel
from spatialdata.transformations import Scale

from cellxpatient.preprocess import add_global_centroids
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
