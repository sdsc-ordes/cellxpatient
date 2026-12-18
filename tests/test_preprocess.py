import json
from pathlib import Path

import anndata as ad
import dask.dataframe as dd
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import tifffile
from scipy.sparse import csr_matrix
from shapely.geometry import Polygon, box
from spatialdata import SpatialData
from spatialdata.models import PointsModel, ShapesModel, TableModel
from spatialdata.transformations import Scale, get_transformation

from cellxpatient.preprocess import (
    add_global_centroids,
    add_visium_annotations,
    build_he_image,
    build_he_pyramid,
    microns_per_fullres_pixel,
    prepare_transcripts,
    prepare_visium,
    prepare_visium_hd,
    quarter_turn_matrix,
    read_polygons,
    read_spaceranger_analysis,
    read_visium_annotations,
    scan_microns_per_pixel,
)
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


def visium_grid(pitch: float, n_rows: int = 4, n_cols: int = 5) -> np.ndarray:
    # Visium spots: hexagonal grid, each spot pitch away from its neighbours
    return np.array(
        [
            [col * pitch + (row % 2) * pitch / 2, row * pitch * np.sqrt(3) / 2]
            for row in range(n_rows)
            for col in range(n_cols)
        ]
    )


def test_microns_per_fullres_pixel_reads_spot_pitch():
    # 100 micron pitch drawn 50 pixels apart
    assert microns_per_fullres_pixel(visium_grid(50.0)) == pytest.approx(2.0)


def test_build_he_image_converts_floats_to_8_bit_rgb():
    image = build_he_image(np.array([[[0.0, 0.5, 1.0]]], dtype="float32"))

    assert image.dtype == np.uint8
    assert list(image.coords["c"].values) == ["R", "G", "B"]
    assert image.values[:, 0, 0].tolist() == [0, 128, 255]


def test_read_visium_annotations_keeps_one_sample(tmp_path: Path):
    csv_path = tmp_path / "annotations.csv"
    pd.DataFrame(
        {
            "sample": ["S1", "S1", "S2"],
            "cell_id": ["AAA-1", "CCC-1", "AAA-1"],
            "cluster": ["c1", "c2", "c3"],
        }
    ).to_csv(csv_path, index=False)

    spots = read_visium_annotations(csv_path, "S2")

    assert spots.index.tolist() == ["AAA-1"]
    assert spots.columns.tolist() == ["cluster"]
    with pytest.raises(ValueError, match="No rows of sample 'S3'"):
        read_visium_annotations(csv_path, "S3")


def test_add_visium_annotations_splits_embeddings_and_sets():
    spots = pd.DataFrame(
        {
            "umap_1": [1.0, 2.0, 3.0],
            "umap_2": [4.0, 5.0, 6.0],
            "cluster": ["Cluster 10", "Cluster 9", None],
        },
        index=["a", "b", "c"],
    )
    table = ad.AnnData(X=np.zeros((3, 1), dtype="float32"), obs=pd.DataFrame(index=spots.index))

    embeddings = add_visium_annotations(table, spots)

    assert embeddings == ["X_umap"]
    np.testing.assert_allclose(table.obsm["X_umap"], [[1, 4], [2, 5], [3, 6]])
    assert "umap_1" not in table.obs
    # Natural order, missing values last
    assert table.obs["cluster"].cat.categories.tolist() == ["Cluster 9", "Cluster 10", "Unassigned"]
    assert table.obs["cluster"].tolist() == ["Cluster 10", "Cluster 9", "Unassigned"]


def test_add_visium_annotations_keeps_table_columns():
    spots = pd.DataFrame(
        {"cell_id": ["x", "y"], "region": ["r", "r"], "umi_counts": [7, 8], "type": ["A", "B"]},
        index=["a", "b"],
    )
    obs = pd.DataFrame(
        {"cell_id": ["a", "b"], "region": ["spots", "spots"], "umi_counts": [1, 2]},
        index=spots.index,
    )
    table = ad.AnnData(X=np.zeros((2, 1), dtype="float32"), obs=obs)

    add_visium_annotations(table, spots)

    # Table's own columns, barcodes first, are never replaced by annotations
    assert table.obs["cell_id"].tolist() == ["a", "b"]
    assert table.obs["region"].tolist() == ["spots", "spots"]
    assert table.obs["umi_counts"].tolist() == [1, 2]
    assert table.obs["type"].tolist() == ["A", "B"]


def test_add_visium_annotations_labels_integer_sets_without_decimals():
    # Missing value turns integer column into floats
    spots = pd.DataFrame({"cluster": [1, 10, None]}, index=["a", "b", "c"])
    table = ad.AnnData(X=np.zeros((3, 1), dtype="float32"), obs=pd.DataFrame(index=spots.index))

    add_visium_annotations(table, spots)

    assert table.obs["cluster"].cat.categories.tolist() == ["1", "10", "Unassigned"]


def test_add_visium_annotations_orders_sets_ignoring_case():
    spots = pd.DataFrame({"cell_type": ["Treg", "pDC", "Bcell10", "Bcell2", None]}, index=list("abcde"))
    table = ad.AnnData(X=np.zeros((5, 1), dtype="float32"), obs=pd.DataFrame(index=spots.index))

    add_visium_annotations(table, spots)

    assert table.obs["cell_type"].cat.categories.tolist() == ["Bcell2", "Bcell10", "pDC", "Treg", "Unassigned"]


def test_prepare_visium_writes_spots_in_hires_frame(tmp_path: Path, data_dir: Path):
    # Full-res spots 50 px apart (2 microns per pixel), hires image at half scale
    spot_xy = visium_grid(50.0) + 100
    barcodes = [f"B{i}-1" for i in range(len(spot_xy))]
    adata = ad.AnnData(
        X=csr_matrix(np.ones((len(barcodes), 2), dtype="float32")),
        obs=pd.DataFrame(index=barcodes),
        var=pd.DataFrame({"gene_ids": ["E1", "E2"]}, index=["G1", "G2"]),
        obsm={"spatial": spot_xy},
        uns={
            "spatial": {
                "lib": {
                    "images": {"hires": np.ones((300, 300, 3), dtype="float32")},
                    "scalefactors": {
                        "tissue_hires_scalef": 0.5,
                        "spot_diameter_fullres": 30.0,
                    },
                }
            }
        },
    )
    h5ad_path = tmp_path / "visium.h5ad"
    adata.write_h5ad(h5ad_path)
    # Annotations name 'lib' as sample and leave out last spot
    csv_path = tmp_path / "annotations.csv"
    pd.DataFrame(
        {
            "sample": "lib",
            "barcode": barcodes[:-1],
            "cluster": "c1",
        }
    ).to_csv(csv_path, index=False)

    prepare_visium(h5ad_path, "visium", {"annotations_path": csv_path})

    store = data_dir / "visium.zarr"
    table = ad.read_zarr(store / "tables" / "table")
    assert table.obs_names.tolist() == barcodes[:-1]
    assert table.obs["umi_counts"].dtype == "int32"
    # Both genes counted in every spot
    assert table.obs["genes_detected"].tolist() == [2] * (len(barcodes) - 1)
    assert table.obs["genes_detected"].dtype == "int32"
    assert table.X.format == "csc"
    np.testing.assert_allclose(table.obsm[CENTROIDS_KEY], spot_xy[:-1] * 0.5)
    spots = gpd.read_parquet(store / "shapes" / "spots" / "shapes.parquet")
    # 27.5 micron radius: 13.75 full-res pixels, half that in hires
    assert spots["radius"].iloc[0] == pytest.approx(6.875)
    with open(store / "images" / "he" / "zarr.json") as handle:
        attrs = json.load(handle)["attributes"]
    assert attrs["microns_per_pixel"] == pytest.approx(4.0)


@pytest.mark.parametrize(
    ("umap_dir", "clusters_dir"),
    [("2_components", "graphclust"), ("gene_expression_2_components", "gene_expression_graphclust")],
)
def test_read_spaceranger_analysis_finds_umap_and_clusters(
    tmp_path: Path, umap_dir: str, clusters_dir: str
):
    umap_path = tmp_path / "analysis" / "umap" / umap_dir / "projection.csv"
    clusters_path = tmp_path / "analysis" / "clustering" / clusters_dir / "clusters.csv"
    for path in (umap_path, clusters_path):
        path.parent.mkdir(parents=True)
    pd.DataFrame(
        {"Barcode": ["A-1", "B-1"], "UMAP-1": [1.0, 2.0], "UMAP-2": [3.0, 4.0]}
    ).to_csv(umap_path, index=False)
    pd.DataFrame({"Barcode": ["B-1", "A-1"], "Cluster": [2, 1]}).to_csv(clusters_path, index=False)

    spots = read_spaceranger_analysis(tmp_path)

    # Named as annotation CSV columns, so same path turns them into UMAP and sets
    assert spots.columns.tolist() == ["umap_1", "umap_2", "clusters"]
    assert spots.loc["A-1"].tolist() == [1.0, 3.0, 1]


def test_read_spaceranger_analysis_without_analysis(tmp_path: Path):
    assert read_spaceranger_analysis(tmp_path) is None


def test_prepare_visium_needs_sample_for_folder(tmp_path: Path):
    with pytest.raises(ValueError, match="sample name is required"):
        prepare_visium(tmp_path, "visium", {})


def test_read_polygons_keeps_given_cells_in_pixels(tmp_path: Path):
    geojson_path = tmp_path / "cells.geojson"
    cells = gpd.GeoDataFrame(
        {"cell_id": [1, 2, 3]},
        geometry=[box(0, 0, 4, 4), box(10, 0, 14, 4), box(20, 0, 24, 4)],
        crs="EPSG:4326",
    )
    cells.to_file(geojson_path, driver="GeoJSON")

    scale = 0.5
    shapes = read_polygons(
        geojson_path, pd.Index(["cellid_000000001-1", "cellid_000000003-1"]), scale
    )

    assert shapes.index.tolist() == ["cellid_000000001-1", "cellid_000000003-1"]
    # GeoJSON's implied world coordinates dropped: these are pixels
    assert shapes.crs is None
    assert get_transformation(shapes, "global").to_affine_matrix(
        input_axes=("x", "y"), output_axes=("x", "y")
    )[0, 0] == scale


def test_build_he_pyramid_downsamples_rgb_scan(tmp_path: Path):
    he_path = tmp_path / "he.tif"
    scan = np.zeros((8, 12, 3), dtype="uint8")
    scan[:, :6] = 200
    tifffile.imwrite(he_path, scan, tile=(16, 16))

    image = build_he_pyramid(he_path, 2)

    level = image["scale0"]["image"]
    assert level.dims == ("c", "y", "x")
    assert level.shape == (3, 4, 6)
    assert level.dtype == np.uint8
    assert level.values[0, 0].tolist() == [200, 200, 200, 0, 0, 0]


def test_scan_microns_per_pixel_scales_by_downsample(tmp_path: Path):
    spatial = tmp_path / "segmented_outputs" / "spatial"
    spatial.mkdir(parents=True)
    microns = 0.25
    (spatial / "scalefactors_json.json").write_text(json.dumps({"microns_per_pixel": microns}))

    assert scan_microns_per_pixel(tmp_path, 2) == 2 * microns


def test_prepare_visium_hd_needs_sample_with_annotations(tmp_path: Path):
    csv_path = tmp_path / "annotations.csv"
    csv_path.write_text("cell_id,sample,cluster\n")
    with pytest.raises(ValueError, match="sample name is required"):
        prepare_visium_hd(tmp_path, "visium_hd", {"annotations_path": csv_path})


@pytest.mark.parametrize("degrees", [90, 180, 270])
def test_quarter_turn_matrix_follows_rotated_image(tmp_path: Path, degrees: int):
    he_path = tmp_path / "he.tif"
    height, width, row, col, marked = 4, 6, 1, 4, 255
    scan = np.zeros((height, width, 3), dtype="uint8")
    scan[row, col] = marked
    tifffile.imwrite(he_path, scan, tile=(16, 16))

    image = build_he_pyramid(he_path, 1, degrees)
    x, y, _ = quarter_turn_matrix(degrees, width, height) @ [col + 0.5, row + 0.5, 1.0]

    # Marked pixel's centre lands on same pixel of rotated image
    rotated = image["scale0"]["image"].values[0]
    assert rotated[int(y), int(x)] == marked
    assert rotated.sum() == marked
