import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

import anndata as ad
import dask
import dask.array as da
import geopandas as gpd
import numpy as np
import pandas as pd
import zarr
from scanpy import read_10x_h5
from scipy.sparse import (
    csc_matrix,
    issparse,
)
from scipy.spatial import cKDTree
from shapely.geometry import Point
from spatialdata import SpatialData
from spatialdata.models import Image2DModel, PointsModel, ShapesModel, TableModel
from spatialdata.transformations import get_transformation, set_transformation
from spatialdata.transformations.transformations import Identity, Scale
from spatialdata_io import visium, xenium
from spatialdata_io._constants._constants import XeniumKeys
from tifffile import TiffFile, imread
from vitessce.data_utils import (
    sdata_morton_sort_points,
    sdata_points_modify_row_group_size,
)

from cellxpatient.settings import CENTROIDS_KEY, DATA_DIR

# Only columns viewer reads. Xenium carries nine more per transcript, and at
# millions of rows dropping them is what keeps sort and store affordable
TRANSCRIPT_COLUMNS = ["x", "y", "z", "feature_name"]

# Xenium Ranger's cell counts, behind gene colouring, keep only calls at or
# above this quality (checked: transcript_counts sum matches exactly)
MIN_TRANSCRIPT_QV = 20

# Row group small enough that browser can fetch spatial tile as byte range
# instead of pulling whole file
TRANSCRIPT_ROW_GROUP_SIZE = 50_000

# Visium slide geometry, identical on every capture area
VISIUM_SPOT_PITCH_UM = 100
VISIUM_SPOT_DIAMETER_UM = 55

# Element names of Visium stores
VISIUM_IMAGE = "he"
VISIUM_SPOTS = "spots"

# Image chunk edge, as viewer fetches images tile by tile
IMAGE_CHUNK = 2048

# Channel names of H&E images
RGB_CHANNELS = ("R", "G", "B")

# Annotation columns holding spot barcodes, and sample of each row
BARCODE_COLUMNS = ("barcode", "cell_id")
SAMPLE_COLUMN = "sample"

# Visium HD cells: Space Ranger's segmentation, and factor shrinking scan
# before pyramid's first level
HD_SEGMENTED = "segmented_outputs"
HD_CELLS = "cell_boundaries"
HD_NUCLEI = "nucleus_boundaries"
HD_DOWNSAMPLE = 2

# Space Ranger's own UMAP and clusters: version 1 paths, then prefixed
# paths of version 2
SPACERANGER_UMAP_PATHS = (
    "analysis/umap/2_components/projection.csv",
    "analysis/umap/gene_expression_2_components/projection.csv",
)
SPACERANGER_CLUSTERS_PATHS = (
    "analysis/clustering/graphclust/clusters.csv",
    "analysis/clustering/gene_expression_graphclust/clusters.csv",
)


def write_with_backup(
    output_path: Path,
    write_func: Any,
) -> None:
    if output_path.exists():
        backup_path = output_path.with_name(f"{output_path.stem}_backup.zarr")
        _ = output_path.rename(backup_path)

        # Recover backed up data if write fails
        try:
            write_func(output_path)
        except Exception:
            if output_path.exists():
                shutil.rmtree(output_path)
            _ = backup_path.rename(output_path)
            raise
        else:
            shutil.rmtree(backup_path)
    else:
        write_func(output_path)


def check_paths(
    source_path: Path, output_path: str | None, options: dict[str, str | None]
) -> Path:
    if not source_path.exists():
        raise FileNotFoundError(f"Input path not found: {source_path}")

    if output_path is None:
        subset = options.get("subset", None)
        if subset is not None:
            _, subset_name = subset
            final_output_path = Path(
                DATA_DIR,
                source_path.stem + f"_{subset_name.lower().replace(' ', '_')}.zarr",
            )
        else:
            final_output_path = Path(DATA_DIR, source_path.stem + "_corrected.zarr")
    else:
        final_output_path = Path(DATA_DIR, output_path).with_suffix(".zarr")

    if final_output_path.exists() and not options.get("overwrite", False):
        raise FileExistsError(
            f"Output already exists: {final_output_path} (use --overwrite to replace it)"
        )
    if final_output_path.resolve() == source_path.resolve():
        raise ValueError("Output path cannot be the same as the source path")

    return final_output_path


def make_sparse_matrix(adata: ad.AnnData) -> None:
    if not (issparse(adata.X) and adata.X.format == "csc"):
        adata.X = csc_matrix(adata.X)


def make_valid_column_names(adata: ad.AnnData) -> None:
    obs_names: list[str] = list(adata.obs.columns)

    new_names: list[str] = []
    for name in obs_names:
        if "/" in name:
            print(f"Warning: Invalid column name: {name}")
            new_names.append(name.replace("/", "_"))
        else:
            new_names.append(name)
    adata.obs.columns = new_names


def handle_nullable_string_index(adata: ad.AnnData) -> None:
    # Handle nullable string indexes for compatibility with older pandas versions.
    adata.var.index = pd.Index(
        adata.var.index.astype(str).to_numpy(),
        dtype=object,
    )
    adata.obs.index = pd.Index(
        adata.obs.index.astype(str).to_numpy(),
        dtype=object,
    )
    ad.settings.allow_write_nullable_strings = False


def read_anndata(source_path: Path) -> ad.AnnData:
    if source_path.suffix == ".zarr":
        adata = ad.read_zarr(source_path)
    elif source_path.suffix == ".h5ad":
        adata = ad.read_h5ad(source_path)
    else:
        raise ValueError(f"Unsupported file format: {source_path}")
    return adata


def clean_up_anndata(
    source_path: Path,
) -> ad.AnnData:
    adata = read_anndata(source_path)

    # Clean up Anndata if necessary
    make_valid_column_names(adata)
    make_sparse_matrix(adata)
    handle_nullable_string_index(adata)

    return adata


def prepare_subset(
    source_path: Path, output_path: Path, options: dict[str, str]
) -> None:
    """
    Prepare a subset of the AnnData object based on the condition column and name.
    """
    adata = clean_up_anndata(source_path)

    condition_col, condition_name = options.get("subset", (None, None))
    if condition_col is None:
        raise ValueError("Condition column is required with subset option")
    if "/" in condition_col:
        condition_col = condition_col.replace("/", "_")
    if condition_col not in adata.obs.columns:
        raise ValueError(f"Condition column not found: {condition_col}")

    mask = adata.obs[condition_col] == condition_name
    if not mask.any():
        raise ValueError(
            f"No cells with condition {condition_col} == '{condition_name}'.\nPossible values: "
            + ", ".join(adata.obs[condition_col].unique())
        )
    subset_adata = adata[mask].copy()

    make_sparse_matrix(subset_adata)

    if output_path.exists() and options.get("overwrite", False):
        write_with_backup(output_path, subset_adata.write_zarr)
    else:
        subset_adata.write_zarr(
            store=output_path
        )


def prepare_anndata(
    source_path: Path, output_path: str | None, options: dict[str, Any]
) -> None:
    final_output_path = check_paths(source_path, output_path, options)

    subset = options.get("subset", None)
    if subset is not None:
        prepare_subset(source_path, final_output_path, options)
    else:
        adata = clean_up_anndata(source_path)
        write_with_backup(final_output_path, adata.write_zarr)


def get_morpho_channels(source_path) -> tuple[list[Path], list[str]]:
    morphology_focus_dir = source_path / XeniumKeys.MORPHOLOGY_FOCUS_DIR
    files = [
        f for f in morphology_focus_dir.glob("*.ome.tif") if not f.name.startswith("._")
    ]
    filenames = {file.name for file in files}
    if XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_IMAGE.value.format(0) in filenames:
        if len(filenames) not in [1, 4]:
            raise ValueError(
                "Expected 1 (no segmentation kit) or 4 (segmentation kit) files in the morphology focus directory, "
                f"found {len(files)}: {files}"
            )
        if filenames != {
            XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_IMAGE.value.format(i)
            for i in range(len(files))
        }:
            raise ValueError(
                "Expected files in the morphology focus directory to be named as "
                f"{XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_IMAGE.value.format(0)} to "
                f"{XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_IMAGE.value.format(len(filenames) - 1)}, found {filenames}"
            )
        if len(filenames) == 1:
            channel_names = {
                0: XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_0.value,
            }
        else:
            channel_names = {
                0: XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_0.value,
                1: XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_1.value,
                2: XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_2.value,
                3: XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_3.value,
            }
    else:
        raise ValueError(
            f"Unexpected file name format for the morphology focus image. "
            f"Expected: {XeniumKeys.MORPHOLOGY_FOCUS_CHANNEL_IMAGE.value.format(0)} "
            f"Got: {filenames}"
        )
    return files, list(channel_names.values())


def lazily_load_morpho_focus(
    source_path: Path,
):
    # Reuse channel names of spatialdata-io.xenium
    channel_paths, channel_names = get_morpho_channels(source_path)

    image_models_kwargs = {}
    image_models_kwargs["c_coords"] = channel_names
    channel_dims = ('y', 'x')
    image_dims = ('c', *channel_dims)

    # Align chunksize to that of the OME TIFF images
    with TiffFile(channel_paths[0]) as tif:
        tif_image = tif.pages[0]
        if tif_image.is_tiled:
            chunksize = (1, tif_image.tilelength, tif_image.tilewidth)
        else:
            chunksize = (1, 1024, 1024)
    image_models_kwargs["chunks"] = chunksize
    image_models_kwargs["scale_factors"] = [2, 2, 2, 2]

    # Lazily load all channels of the morphology focus Ome-Tiff(s)
    dask_channels = []
    for channel_path in channel_paths:
        root = zarr.open(imread(channel_path, return_as="zarr"))
        channel = da.from_zarr(root["0"])
        if channel.ndim != (len(channel_dims)):
            raise ValueError(
                "Expected a 2D (y, x) morphology focus image, got shape " +
                f"{channel.shape} in {channel_path.name}"
            )
        dask_channels.append(channel)
    dask_image = da.stack(dask_channels, axis=0)

    return Image2DModel.parse(
        dask_image,
        transformations={"global": Identity()},
        dims=image_dims,
        rgb=None,
        **image_models_kwargs,
    )


# Function to point table at segmentation element that was written
def retarget_table_region(sdata: SpatialData, region: str) -> None:
    """
    Repoint table's annotated region at element held by store.

    Xenium reader annotates table against 'cell_labels' even when that raster
    mask is not loaded, as here where polygon boundaries are used instead.
    SpatialData tools join table to segmentations through region name, so
    dangling reference leaves table unlinked from cell boundaries.

    Parameters:
    -----------
    sdata: spatialdata.SpatialData
      Object whose table should be repointed.
    region: str
      Name of element annotated by table.

    Returns:
    --------
    None
    """
    table = sdata.tables["table"]
    table.obs["region"] = pd.Categorical([region] * table.n_obs)
    TableModel.parse(
        table,
        region=region,
        region_key="region",
        instance_key="cell_id",
        overwrite_metadata=True,
    )


# Function to index nucleus polygons by cell they belong to
def reindex_nucleus_boundaries(sdata: SpatialData) -> int:
    """
    Replace nucleus boundaries' positional index with their cell id.

    Xenium reader leaves nuclei on meaningless integer range with cell id in
    ordinary column, so parquet records '__index_level_0__' as index column.
    Vitessce reads that metadata for its obs index whenever file def carries no
    tablePath, which is how segmentations are served, so ids there must mean
    something. Cells are already indexed by cell id, so this mirrors them.

    Index is deliberately left non-unique: cells carrying several nucleus
    polygons repeat their id, and dropping those polygons would lose real data.

    Parameters:
    -----------
    sdata: spatialdata.SpatialData
      Object whose 'nucleus_boundaries' element is reindexed in place.

    Returns:
    --------
    n_duplicated: int
      Number of nuclei whose cell id is shared with another nucleus.
    """
    nuclei = sdata.shapes["nucleus_boundaries"]

    # Assigned in place: set_index returns new frame, losing transform in .attrs
    nuclei.index = pd.Index(nuclei["cell_id"])
    del nuclei["cell_id"]

    return int(nuclei.index.duplicated().sum())


# Function to remove cells without any detected transcript
def drop_empty_cells(sdata: SpatialData) -> int:
    """
    Drop cells with no counts from table and from cell and nucleus boundaries.

    Xenium Ranger reports them as empty cells and leaves them out of its UMAP
    and clustering; they carry no expression for any view, and some are
    segmentation artefacts (isolated or duplicated nuclei). Boundaries must
    lose them too, as cell polygons take table ids by position.

    Parameters:
    -----------
    sdata: spatialdata.SpatialData
      Object with 'table' and boundaries indexed by cell id, edited in place.

    Returns:
    --------
    n_dropped: int
      Number of cells removed.
    """
    table = sdata.tables["table"]
    empty = np.asarray(table.X.sum(axis=1)).ravel() == 0
    n_dropped = int(empty.sum())
    if n_dropped == 0:
        return 0

    sdata.tables["table"] = table[~empty].copy()
    kept_ids = sdata.tables["table"].obs["cell_id"]
    for name in ("cell_boundaries", "nucleus_boundaries"):
        if name in sdata.shapes:
            shapes = sdata.shapes[name]
            # Boolean selection keeps transform stored in .attrs
            sdata.shapes[name] = shapes[shapes.index.isin(kept_ids)]

    return n_dropped


# Function to store cell centroids in coordinates cell boundaries are drawn in
def add_global_centroids(sdata: SpatialData, region: str) -> list[float]:
    """
    Copy table's cell centroids into obsm, transformed like region's polygons.

    Vitessce's lasso and its crosshair for cells hovered in other views use
    cell locations. Its AnnData loader applies no coordinate transform, while
    its shapes loader applies element's transform to polygons, so centroids are
    stored already transformed. Xenium writes them in microns, so transform is
    read from region instead of assumed.

    Parameters:
    -----------
    sdata: spatialdata.SpatialData
      Object holding 'table' and shapes element it annotates, edited in place.
    region: str
      Name of that shapes element (e.g. 'cell_boundaries').

    Returns:
    --------
    scale: list of float
      x and y scale factors of transform, for logging.
    """
    table = sdata.tables["table"]
    affine = get_transformation(sdata.shapes[region]).to_affine_matrix(
        input_axes=("x", "y"), output_axes=("x", "y")
    )
    centroids = np.asarray(table.obsm["spatial"], dtype="float64")
    homogeneous = np.column_stack([centroids, np.ones(len(centroids))])
    table.obsm[CENTROIDS_KEY] = (homogeneous @ affine.T)[:, :2]

    return [float(affine[0, 0]), float(affine[1, 1])]


# Function to attach Xenium Ranger graph clusters as cell sets
def add_clusters(table: ad.AnnData, csv_path: Path) -> int:
    """
    Attach Xenium Ranger cluster labels to SpatialData table as categories.

    Cells missing from clustering are labelled 'Unassigned' rather than left
    as NaN, which turns labels into floats and shows as 'NaN' set in viewer.
    Categories keep numeric cluster order.

    Parameters:
    -----------
    table: anndata.AnnData
      Table element of SpatialData object, with 'cell_id' obs column.
    csv_path: pathlib.Path
      Path to Xenium Ranger's clusters.csv (barcode index, integer 'Cluster').

    Returns:
    --------
    n_unassigned: int
      Number of cells without cluster.
    """
    clusters = pd.read_csv(csv_path, index_col=0)["Cluster"]
    categories = [str(c) for c in sorted(clusters.unique())]
    mapped = table.obs["cell_id"].map(clusters.astype(str))
    n_unassigned = int(mapped.isna().sum())
    if n_unassigned:
        categories.append("Unassigned")
    table.obs["clusters"] = pd.Categorical(
        mapped.fillna("Unassigned"), categories=categories
    )

    return n_unassigned


# Function to count genes detected per cell
def add_genes_detected(table: ad.AnnData) -> None:
    """
    Store number of genes with non-zero count per cell as obs column.

    Viewer offers it as metric beside counts. 10x matrices hold no explicit
    zeros, so stored entries per row are genes detected.

    Parameters:
    -----------
    table: anndata.AnnData
      Table with sparse counts in X; obs gains 'genes_detected' in place.

    Returns:
    --------
    None
    """
    table.obs["genes_detected"] = table.X.getnnz(axis=1).astype("int32")


# Function to make integer obs columns loadable as viewer metrics
def downcast_int64_obs(table: ad.AnnData) -> list[str]:
    """
    Rewrite int64 obs columns as int32 when their values fit.

    Zarr reader in viewer returns int64 as BigInt64Array, which its obs column
    loader cannot copy into Float32Array: load throws and every metric sharing
    that file definition comes up blank. Xenium counts peak in low thousands.

    Parameters:
    -----------
    table: anndata.AnnData
      Table element whose obs columns are rewritten in place.

    Returns:
    --------
    converted: list of str
      Names of obs columns that were downcast.
    """
    info = np.iinfo("int32")
    converted = []
    for column in table.obs.columns:
        values = table.obs[column]
        if values.dtype != "int64":
            continue
        # Out-of-range column stays int64
        if values.min() < info.min or values.max() > info.max:
            continue
        table.obs[column] = values.astype("int32")
        converted.append(column)

    return converted


# Function to re-parse points element without losing its coordinate transform
def parse_points_keeping_transform(points, transformations):
    """
    Parse points element and restore coordinate transform afterwards.

    PointsModel.parse refuses transformations passed alongside element that
    already carries one, and applies identity when none is given. Setting it
    after parsing sidesteps both, and identity here would place transcripts in
    microns while image and shapes are in pixels.

    Parameters:
    -----------
    points: dask.dataframe.DataFrame
      Points to parse.
    transformations: dict
      Coordinate-system name to transformation, as captured before parsing.

    Returns:
    --------
    parsed: dask.dataframe.DataFrame
      Parsed points element carrying original transform.
    """
    parsed = PointsModel.parse(points, feature_key="feature_name")
    set_transformation(parsed, transformations, set_all=True)

    return parsed


# Function to make transcripts spatially queryable by viewer
def prepare_transcripts(sdata, var_names):
    """
    Rewrite transcripts point cloud in form Vitessce can query by region.

    Viewer fetches points for visible rectangle only when store carries
    Morton (Z-order) code per point and rows are sorted by it. It also needs
    integer index into table's var names per point, since it colours points by
    gene without reading gene strings. Dictionary-encoded columns must be
    rightmost, which is why columns are reordered last.

    Parameters:
    -----------
    sdata: spatialdata.SpatialData
      Object whose 'transcripts' element is rewritten in place.
    var_names: pandas.Index
      Gene names of annotating table, defining feature index per point.

    Returns:
    --------
    n_dropped: int
      Number of control-probe detections removed.
    n_low_qv: int
      Number of gene transcripts removed for quality below MIN_TRANSCRIPT_QV.
    """
    points = sdata.points["transcripts"]

    # Captured because morton sort re-parses element without them, which would
    # silently reset micron-to-pixel scale to identity
    transformations = get_transformation(points, get_all=True)

    # Control probes are absent from var names, so they cannot carry feature
    # index; dropping beats writing them with sentinel code
    is_gene = points["is_gene"]
    # Low-quality calls are not counted, so layer would show uncounted molecules
    passes_qv = points["qv"] >= MIN_TRANSCRIPT_QV
    n_dropped, n_low_qv = dask.compute((~is_gene).sum(), (is_gene & ~passes_qv).sum())
    points = points[is_gene & passes_qv][TRANSCRIPT_COLUMNS]

    # Map through categories rather than per-row lookup: millions of lookups
    # against list is minutes, this is one pass over ~500 categories
    points["feature_name"] = points["feature_name"].cat.as_known()
    lookup = pd.Series(
        [
            var_names.get_loc(name) if name in var_names else -1
            for name in points["feature_name"].cat.categories
        ],
        dtype="int32",
    )
    points["feature_name_codes"] = (
        points["feature_name"]
        .cat.codes.map(lookup, meta=("feature_name_codes", "int32"))
        .astype("int32")
    )

    sdata.points["transcripts"] = parse_points_keeping_transform(
        points, transformations
    )
    sdata_morton_sort_points(sdata, "transcripts")

    # Reordered after sort because sort appends its own numeric columns
    sorted_points = sdata.points["transcripts"]
    ordered = [
        name
        for name in sorted_points.columns
        if not isinstance(sorted_points[name].dtype, pd.CategoricalDtype)
    ]
    ordered += [name for name in sorted_points.columns if name not in ordered]
    sdata.points["transcripts"] = parse_points_keeping_transform(
        sorted_points[ordered], transformations
    )

    return int(n_dropped), int(n_low_qv)


def prepare_xenium(
    source_path: Path, output_path: str | None, options: dict[str, Any]
) -> None:

    if options.get("single_threaded", False):
        dask.config.set(scheduler="synchronous")

    final_output_path = check_paths(source_path, output_path, options)

    # Manually load morphology image to bypass full Ome-Tif in memory
    sdata = xenium(
        source_path,
        transcripts=True,
        nucleus_labels=False,
        cells_labels=False,
        morphology_mip=False,
        morphology_focus=False,
    )

    retarget_table_region(sdata, "cell_boundaries")

    if "nucleus_boundaries" in sdata.shapes:
        n_duplicated = reindex_nucleus_boundaries(sdata)
        print(f"Nuclei reindexed by cell id ({n_duplicated} duplicate ids)")

    n_dropped = drop_empty_cells(sdata)
    print(f"Dropped {n_dropped} cells without transcripts")

    # After dropping, so centroids follow kept cells
    scale = add_global_centroids(sdata, "cell_boundaries")
    print(f"Centroids scaled by {scale} into cell boundary coordinates")

    # Add UMAP embeddings and cell clusters from Xenium output
    adata = sdata.tables["table"]

    umap_path = options.get("umap_path", None)
    if umap_path is not None and Path(source_path, umap_path).exists():
        umap_data = pd.read_csv(source_path / umap_path, index_col=0)
        umap_data_full = pd.DataFrame(index=adata.obs["cell_id"])
        umap_data_full.loc[umap_data.index, ["UMAP-1", "UMAP-2"]] = umap_data.loc[
            umap_data.index, ["UMAP-1", "UMAP-2"]
        ]
        adata.obsm["X_umap"] = umap_data_full.to_numpy(np.float32)

    clusters_path = options.get("clusters_path", None)
    if clusters_path is not None and Path(source_path, clusters_path).exists():
        n_unassigned = add_clusters(adata, source_path / clusters_path)
        print(f"Clusters attached ({n_unassigned} cells unassigned)")

    handle_nullable_string_index(adata)

    converted = downcast_int64_obs(adata)
    if converted:
        print(f"int64 obs downcast: {', '.join(converted)}")

    # Write X as sparse matrix
    make_sparse_matrix(adata)
    add_genes_detected(adata)
    sdata.tables["table"] = adata

    # Manually load the OME TIFF in a chunkwise manner
    sdata.images["morphology_focus"] = lazily_load_morpho_focus(source_path)

    n_control, n_low_qv = prepare_transcripts(sdata, adata.var.index)
    print(
        f"Transcripts prepared ({n_control} control-probe detections and "
        f"{n_low_qv} below qv {MIN_TRANSCRIPT_QV} dropped)"
    )

    # Write using SpatialData write function
    write_with_backup(final_output_path, sdata.write)

    # Rewritten on disk, as dask writes one row group per partition
    sdata_points_modify_row_group_size(sdata, "transcripts", TRANSCRIPT_ROW_GROUP_SIZE)


# Function to make string columns readable by viewer
def normalise_string_dtypes(table: ad.AnnData) -> list[str]:
    """
    Rewrite pandas string-dtype columns as plain object columns.

    AnnData writes pandas `str` dtype as 'nullable-string-array', which is zarr
    group of mask and values arrays. Vitessce only reads plain 'string-array',
    so gene names and any string annotation stored like this load as empty and
    heatmap/gene list render nothing.

    Parameters:
    -----------
    table: anndata.AnnData
      Table whose var index and obs/var columns are rewritten in place.

    Returns:
    --------
    converted: list of str
      Names of columns that were rewritten ('var index' for index).
    """
    converted = []
    if table.var.index.dtype != object:
        table.var.index = pd.Index(table.var.index.astype(object))
        converted.append("var index")
    for frame_name, frame in (("obs", table.obs), ("var", table.var)):
        for column in frame.columns:
            dtype = frame[column].dtype
            # Categoricals already write their categories as plain string-array,
            # and SpatialData requires region column to stay categorical
            if isinstance(dtype, pd.CategoricalDtype) or dtype == object:
                continue
            if pd.api.types.is_string_dtype(frame[column]):
                frame[column] = frame[column].astype(object)
                converted.append(f"{frame_name}/{column}")

    return converted


# Function to sort labels with embedded numbers in numeric order
def natural_sort_key(label: str) -> list[Any]:
    """
    Split label into text and integer parts for natural sorting.

    Keeps 'Cluster 10' after 'Cluster 9', where plain string sort puts it
    after 'Cluster 1'. Text parts ignore case, so 'pDC' sorts among 'P'
    names, not after 'Z'.

    Parameters:
    -----------
    label: str
      Label to sort.

    Returns:
    --------
    key: list
      Alternating text and integer parts of label.
    """
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", label)]


# Function to read one sample's spot annotations from CSV
def read_visium_annotations(csv_path: Path, sample: str) -> pd.DataFrame:
    """
    Read spot annotations of one sample, indexed by barcode.

    Classic Visium slides share one barcode list, so CSV holding several
    samples is filtered by its 'sample' column; CSV without that column is
    taken as sample's own.

    Parameters:
    -----------
    csv_path: pathlib.Path
      CSV with 'barcode' or 'cell_id' column, optional 'sample' column, and
      annotation columns.
    sample: str
      Value of 'sample' column selecting this sample's rows.

    Returns:
    --------
    spots: pandas.DataFrame
      Annotation columns, indexed by barcode.
    """
    annotations = pd.read_csv(csv_path)
    barcode_columns = [c for c in BARCODE_COLUMNS if c in annotations.columns]
    if not barcode_columns:
        raise ValueError(
            f"No barcode column in {csv_path}: expected one of {', '.join(BARCODE_COLUMNS)}"
        )
    if SAMPLE_COLUMN in annotations.columns:
        annotations = annotations[annotations[SAMPLE_COLUMN] == sample]
        annotations = annotations.drop(columns=SAMPLE_COLUMN)
        if annotations.empty:
            raise ValueError(f"No rows of sample '{sample}' in {csv_path}")
    spots = annotations.set_index(barcode_columns[0])
    if not spots.index.is_unique:
        raise ValueError(f"Duplicate barcodes for sample '{sample}' in {csv_path}")

    return spots


# Function to split annotations into embeddings and set lists
def add_visium_annotations(table: ad.AnnData, spots: pd.DataFrame) -> list[str]:
    """
    Copy annotation columns into table as embeddings and cell set lists.

    Column pairs '<name>_1' and '<name>_2' become embedding 'X_<name>'; every
    other column becomes categorical set list, in natural order, with
    missing values labelled 'Unassigned' and listed last. Barcode columns and
    columns table already has are skipped.

    Parameters:
    -----------
    table: anndata.AnnData
      Table whose obs index holds same barcodes as spots, in same order;
      edited in place.
    spots: pandas.DataFrame
      Annotation columns, indexed by barcode.

    Returns:
    --------
    embeddings: list of str
      obsm keys added.
    """
    embeddings = []
    paired = set()
    for column in spots.columns:
        name = column.removesuffix("_1")
        if column == name or f"{name}_2" not in spots.columns:
            continue
        table.obsm[f"X_{name}"] = spots[[column, f"{name}_2"]].to_numpy("float32")
        embeddings.append(f"X_{name}")
        paired.update([column, f"{name}_2"])

    for column in spots.columns:
        # Table's own columns (barcodes, region, counts) are not set lists
        if column in paired or column in BARCODE_COLUMNS or column in table.obs:
            continue
        column_values = spots[column]
        # Missing values make integer columns float; label 1, not 1.0
        known = column_values.dropna()
        if pd.api.types.is_float_dtype(column_values) and (known == known.round()).all():
            column_values = column_values.astype("Int64")
        values = column_values.astype(object).where(column_values.notna())
        labels = values.dropna().astype(str)
        # Names equal but for case keep text order
        categories = sorted(labels.unique(), key=lambda label: (natural_sort_key(label), label))
        if labels.size < values.size:
            categories.append("Unassigned")
        table.obs[column] = pd.Categorical(
            values.astype(str).where(values.notna(), "Unassigned").to_numpy(),
            categories=categories,
        )

    return embeddings


# Function to measure full-resolution pixel size from spot spacing
def microns_per_fullres_pixel(spot_xy: np.ndarray) -> float:
    """
    Derive microns per full-resolution pixel from spot centre spacing.

    Space Ranger's spot_diameter_fullres does not match spots' 55 microns,
    while centre-to-centre pitch is 100 microns on every Visium slide.

    Parameters:
    -----------
    spot_xy: numpy.ndarray
      (n, 2) spot centres in full-resolution pixels.

    Returns:
    --------
    microns: float
      Microns per full-resolution pixel.
    """
    distances, _ = cKDTree(spot_xy).query(spot_xy, k=2)

    return VISIUM_SPOT_PITCH_UM / float(np.median(distances[:, 1]))


# Function to wrap H&E image as image element
def build_he_image(image: np.ndarray):
    """
    Convert (y, x, 3) H&E image to 8-bit RGB image element.

    Parameters:
    -----------
    image: numpy.ndarray
      (y, x, 3) image, floats in 0-1 or 8-bit integers.

    Returns:
    --------
    element: xarray.DataArray
      Single-scale image on identity transform.
    """
    if image.shape != (*image.shape[:2], len(RGB_CHANNELS)):
        raise ValueError(f"Expected (y, x, 3) RGB image, got {image.shape}")
    if image.dtype != np.uint8:
        image = np.round(np.clip(image, 0, 1) * 255).astype("uint8")

    return Image2DModel.parse(
        image.transpose(2, 0, 1),
        dims=("c", "y", "x"),
        c_coords=list(RGB_CHANNELS),
        chunks=(1, IMAGE_CHUNK, IMAGE_CHUNK),
        transformations={"global": Identity()},
    )


# Function to build circles element of spots
def build_spots(spot_xy: np.ndarray, spot_ids: np.ndarray, radius: float):
    """
    Build circles element of spots in image's pixel frame.

    Parameters:
    -----------
    spot_xy: numpy.ndarray
      (n, 2) spot centres in image pixels.
    spot_ids: numpy.ndarray
      Spot barcodes, in same order.
    radius: float
      Spot radius in image pixels.

    Returns:
    --------
    shapes: geopandas.GeoDataFrame
      Parsed shapes element indexed by barcode.
    """
    frame = gpd.GeoDataFrame(
        {"radius": np.full(len(spot_ids), radius)},
        geometry=[Point(x, y) for x, y in spot_xy],
        index=pd.Index(spot_ids, name="cell_id"),
    )

    return ShapesModel.parse(frame, transformations={"global": Identity()})


# Function to set image channels' colours so H&E renders in its own colours
def set_rgb_channel_rendering(store_path: Path, image_name: str) -> None:
    """
    Give image's R, G, B channels pure colours and full 0-255 windows.

    Viewer initialises each channel's colour and contrast from these OME
    'omero' fields; without them it uses its fluorescence palette and H&E
    turns violet. Rendered additively, they reproduce scan's colours, while
    each channel keeps own row, toggle and contrast slider.

    Parameters:
    -----------
    store_path: pathlib.Path
      SpatialData .zarr store.
    image_name: str
      Image element name.

    Returns:
    --------
    None
    """
    group = zarr.open_group(store_path / "images" / image_name, mode="r+")
    ome = dict(group.attrs["ome"])
    for channel, label, colour in zip(
        ome["omero"]["channels"],
        RGB_CHANNELS,
        ("FF0000", "00FF00", "0000FF"),
        strict=True,
    ):
        channel["label"] = label
        channel["color"] = colour
        channel["window"] = {"start": 0, "end": 255, "min": 0, "max": 255}
    # Layer row's name in viewer, 'Image' otherwise
    ome["omero"]["name"] = "H&E"
    group.attrs.update(ome=ome)


# Function to build spots table with counts, metrics, sets and embeddings
def build_visium_table(
    adata: ad.AnnData,
    spots: pd.DataFrame | None,
    image_xy: np.ndarray,
    region: str = VISIUM_SPOTS,
) -> tuple[ad.AnnData, list[str]]:
    """
    Build table annotating spots or cells element, from those kept in adata.

    Parameters:
    -----------
    adata: anndata.AnnData
      Kept spots, raw counts in X, centres in full-resolution pixels in
      obsm['spatial'].
    spots: pandas.DataFrame or None
      Annotations of kept spots in same order, or None.
    image_xy: numpy.ndarray
      (n, 2) centres of kept spots in image pixels.
    region: str
      Name of shapes element table annotates.

    Returns:
    --------
    table: anndata.AnnData
      Parsed table element.
    embeddings: list of str
      obsm keys of embeddings read from annotations.
    """
    # CSC: viewer reads one gene's slice; CSR makes it densify whole matrix
    counts = csc_matrix(adata.X, dtype="float32")

    obs = pd.DataFrame(index=pd.Index(adata.obs_names.to_numpy(dtype=object)))
    obs["cell_id"] = obs.index.to_numpy()
    obs["region"] = pd.Categorical([region] * len(obs))
    obs["umi_counts"] = np.asarray(counts.sum(axis=1)).ravel().astype("int64")

    var_columns = [c for c in ("gene_ids", "feature_types") if c in adata.var]
    table = ad.AnnData(X=counts, obs=obs, var=adata.var[var_columns].copy())
    add_genes_detected(table)
    embeddings = add_visium_annotations(table, spots) if spots is not None else []
    table.obsm["spatial"] = np.asarray(adata.obsm["spatial"], dtype="float64")
    table.obsm[CENTROIDS_KEY] = image_xy

    handle_nullable_string_index(table)
    normalise_string_dtypes(table)
    downcast_int64_obs(table)

    return (
        TableModel.parse(
            table, region=region, region_key="region", instance_key="cell_id"
        ),
        embeddings,
    )


# Function to read Visium sample from scanpy-style .h5ad
def read_visium_h5ad(
    source_path: Path,
) -> tuple[ad.AnnData, np.ndarray, dict[str, float], str]:
    """
    Read counts, hires image and scale factors of scanpy-style Visium .h5ad.

    Parameters:
    -----------
    source_path: pathlib.Path
      .h5ad with raw counts in X, spot centres in full-resolution pixels in
      obsm['spatial'] and one library in uns['spatial'].

    Returns:
    --------
    adata: anndata.AnnData
      Spots with counts and centres.
    hires: numpy.ndarray
      (y, x, 3) hires image.
    scalefactors: dict
      Space Ranger's scale factors.
    library_id: str
      Library name in uns['spatial'].
    """
    adata = ad.read_h5ad(source_path)
    libraries = list(adata.uns["spatial"])
    if len(libraries) != 1:
        raise ValueError(f"Expected one library in uns['spatial'], got {libraries}")
    library = adata.uns["spatial"][libraries[0]]

    return adata, library["images"]["hires"], library["scalefactors"], libraries[0]


# Function to read Visium sample from Space Ranger output folder
def read_visium_folder(
    source_path: Path, sample: str
) -> tuple[ad.AnnData, np.ndarray, dict[str, float]]:
    """
    Read counts, hires image and scale factors of Space Ranger output folder.

    Parameters:
    -----------
    source_path: pathlib.Path
      Space Ranger 'outs' folder.
    sample: str
      Sample name, used by reader to name elements.

    Returns:
    --------
    adata: anndata.AnnData
      Spots with counts and centres in full-resolution pixels.
    hires: numpy.ndarray
      (y, x, 3) hires image.
    scalefactors: dict
      Space Ranger's scale factors.
    """
    sdata = visium(source_path, dataset_id=sample)
    hires = sdata.images[f"{sample}_hires_image"].values.transpose(1, 2, 0)
    # Reader keeps no scale factors, so they come from Space Ranger's file
    with open(source_path / "spatial" / "scalefactors_json.json") as handle:
        scalefactors = json.load(handle)

    return sdata.tables["table"], hires, scalefactors


# Function to read Space Ranger's own UMAP and clusters as annotations
def read_spaceranger_analysis(source_path: Path) -> pd.DataFrame | None:
    """
    Read Space Ranger's UMAP and graph-based clusters, indexed by barcode.

    Columns are named as annotation CSV's would be: 'umap_1', 'umap_2' and
    'clusters', so both go through same path.

    Parameters:
    -----------
    source_path: pathlib.Path
      Space Ranger 'outs' folder.

    Returns:
    --------
    spots: pandas.DataFrame or None
      UMAP and cluster columns found, or None when folder has neither.
    """
    columns = []
    for paths, names in (
        (SPACERANGER_UMAP_PATHS, {"UMAP-1": "umap_1", "UMAP-2": "umap_2"}),
        (SPACERANGER_CLUSTERS_PATHS, {"Cluster": "clusters"}),
    ):
        found = [source_path / path for path in paths if (source_path / path).is_file()]
        if found:
            columns.append(pd.read_csv(found[0], index_col="Barcode").rename(columns=names))

    return pd.concat(columns, axis=1) if columns else None


def prepare_visium(
    source_path: Path, output_path: str | None, options: dict[str, Any]
) -> None:
    """
    Convert one classic Visium sample to SpatialData.

    Input is Space Ranger output folder, or scanpy-style .h5ad as
    scanpy.read_visium writes. Store's frame is hires image's pixels, so image
    and spots need no transform. Annotations CSV adds embeddings and set lists
    and keeps only spots it lists; without it, folder input takes Space
    Ranger's own UMAP and clusters.

    Parameters:
    -----------
    source_path: pathlib.Path
      Space Ranger 'outs' folder or scanpy-style Visium .h5ad file.
    output_path: str or None
      Output store, relative to data directory.
    options: dict
      'annotations_path' (CSV or None), 'sample' (sample's value in CSV's
      'sample' column; required for folder, else defaults to library id) and
      'overwrite'.

    Returns:
    --------
    None
    """
    sample = options.get("sample", None)
    if source_path.is_dir() and not sample:
        raise ValueError("A sample name is required for a Space Ranger folder")
    final_output_path = check_paths(source_path, output_path, options)

    if source_path.is_dir():
        adata, hires, scalefactors = read_visium_folder(source_path, sample)
    else:
        adata, hires, scalefactors, library_id = read_visium_h5ad(source_path)
        sample = sample or library_id
    adata.var_names_make_unique()
    hires_scale = scalefactors["tissue_hires_scalef"]

    # Pitch measured on every spot, before annotations drop any
    microns = microns_per_fullres_pixel(np.asarray(adata.obsm["spatial"]))
    print(
        f"{microns:.4f} microns per full-res pixel: spot diameter "
        f"{VISIUM_SPOT_DIAMETER_UM / microns:.1f} px, Space Ranger's "
        f"{scalefactors['spot_diameter_fullres']:.1f} px"
    )

    annotations_path = options.get("annotations_path", None)
    if annotations_path is not None:
        spots = read_visium_annotations(annotations_path, sample)
    elif source_path.is_dir():
        spots = read_spaceranger_analysis(source_path)
    else:
        spots = None
    if spots is not None:
        missing = spots.index.difference(adata.obs_names)
        if len(missing):
            raise ValueError(
                f"{len(missing)} annotated spots of sample '{sample}' absent from {source_path}"
            )
        n_dropped = adata.n_obs - len(spots)
        adata = adata[spots.index].copy()
        print(f"Kept {adata.n_obs} annotated spots, dropped {n_dropped}")

    image_xy = np.asarray(adata.obsm["spatial"], dtype="float64") * hires_scale
    radius = VISIUM_SPOT_DIAMETER_UM / 2 / microns * hires_scale
    table, embeddings = build_visium_table(adata, spots, image_xy)
    print(f"Spots: {table.n_obs}, genes: {table.n_vars}, embeddings: {embeddings}")

    sdata = SpatialData(
        images={VISIUM_IMAGE: build_he_image(hires)},
        shapes={VISIUM_SPOTS: build_spots(image_xy, table.obs_names.to_numpy(), radius)},
        tables={"table": table},
    )
    write_with_backup(final_output_path, sdata.write)

    set_rgb_channel_rendering(final_output_path, VISIUM_IMAGE)
    # Hires pixel spans full-res pixel divided by its scale
    image_group = zarr.open_group(final_output_path / "images" / VISIUM_IMAGE, mode="r+")
    image_group.attrs.update(microns_per_pixel=microns / hires_scale)
    # Consolidated metadata written by sdata.write predates attributes above
    zarr.consolidate_metadata(str(final_output_path))


# Function to build clockwise quarter-turn rotation of image frame
def quarter_turn_matrix(degrees: int, width: int, height: int) -> np.ndarray:
    """
    Build affine matrix rotating global pixel frame clockwise by quarter turns.

    y axis points down, so clockwise on screen. Translation keeps rotated
    image in positive quadrant with origin at its top-left corner, so image
    stays on identity transform.

    Parameters:
    -----------
    degrees: int
      Clockwise rotation: 90, 180 or 270.
    width: int
      Image width in global pixels, before rotation.
    height: int
      Image height in global pixels, before rotation.

    Returns:
    --------
    matrix: numpy.ndarray
      3x3 affine matrix acting on (x, y, 1) column vectors.
    """
    matrices = {
        90: [[0, -1, height], [1, 0, 0], [0, 0, 1]],
        180: [[-1, 0, width], [0, -1, height], [0, 0, 1]],
        270: [[0, 1, 0], [-1, 0, width], [0, 0, 1]],
    }

    return np.array(matrices[degrees], dtype="float64")


# Function to apply 3x3 affine matrix to polygons
def transform_geometry(geometry: gpd.GeoSeries, matrix: np.ndarray) -> gpd.GeoSeries:
    """
    Apply affine matrix acting on (x, y, 1) to shapely geometries.

    Parameters:
    -----------
    geometry: geopandas.GeoSeries
      Polygons to transform.
    matrix: numpy.ndarray
      3x3 affine matrix, e.g. from quarter_turn_matrix().

    Returns:
    --------
    transformed: geopandas.GeoSeries
      Transformed polygons, same index.
    """
    m = matrix

    # shapely order: x' = a x + b y + xoff, y' = d x + e y + yoff
    return geometry.affine_transform([
        m[0, 0],
        m[0, 1],
        m[1, 0],
        m[1, 1],
        m[0, 2],
        m[1, 2],
    ])


# Function to read Space Ranger polygons of kept cells
def read_polygons(
    geojson_path: Path,
    cell_ids: pd.Index,
    scale: float,
    rotation: np.ndarray | None = None,
):
    """
    Read Space Ranger cell or nucleus polygons, keeping only given cells.

    Parameters:
    -----------
    geojson_path: pathlib.Path
      Space Ranger segmentation GeoJSON (full-resolution pixel coordinates).
    cell_ids: pandas.Index
      Cell ids to keep ('cellid_...-1').
    scale: float
      Factor from full-resolution pixels to global frame.
    rotation: numpy.ndarray or None
      3x3 affine matrix turning full-resolution coordinates with sample.

    Returns:
    --------
    shapes: geopandas.GeoDataFrame
      Parsed shapes element indexed by cell id; nuclei may repeat ids.
    """
    frame = gpd.read_file(geojson_path)
    ids = frame["cell_id"].map(lambda n: f"cellid_{int(n):09d}-1")
    frame = frame[ids.isin(cell_ids)]
    ids = ids[frame.index]
    geometry = frame.geometry
    if rotation is not None:
        geometry = transform_geometry(geometry, rotation)
    # GeoJSON implies world coordinates (WGS 84); these are pixels
    frame = gpd.GeoDataFrame(
        geometry=geometry.values,
        index=pd.Index(ids.to_numpy(dtype=object), name="cell_id"),
    ).set_crs(None, allow_override=True)

    return ShapesModel.parse(
        frame, transformations={"global": Scale([scale, scale], axes=("x", "y"))}
    )


# Function to build RGB pyramid of H&E scan
def build_he_pyramid(he_path: Path, downsample: int, rotate: int = 0):
    """
    Read H&E TIFF lazily and wrap it as multiscale RGB image element.

    Parameters:
    -----------
    he_path: pathlib.Path
      Full-resolution (OME or Big) TIFF used by Space Ranger as tissue image.
    downsample: int
      Integer factor applied before level s0.
    rotate: int
      Clockwise rotation: 0, 90, 180 or 270.

    Returns:
    --------
    element: xarray.DataTree
      Multiscale image on identity transform.
    """
    store = imread(he_path, aszarr=True, level=0)
    image = da.from_zarr(zarr.open(store, mode="r"))
    if image.shape[2:] != (len(RGB_CHANNELS),):
        raise ValueError(f"Expected (y, x, 3) RGB image, got {image.shape}.")
    # TIFF tiles are 256 or 512 px; larger blocks keep task graph small
    image = image.rechunk((IMAGE_CHUNK * 2, IMAGE_CHUNK * 2, len(RGB_CHANNELS)))
    if downsample > 1:
        image = da.coarsen(
            np.mean, image, {0: downsample, 1: downsample}, trim_excess=True
        )
        image = da.round(image).astype("uint8")
    if rotate:
        image = da.rot90(image, k=-rotate // 90, axes=(0, 1))
    image = image.transpose(2, 0, 1).rechunk((1, IMAGE_CHUNK, IMAGE_CHUNK))

    # Halve until longest side fits one tile
    n_extra = max(0, math.ceil(math.log2(max(image.shape[1:]) / IMAGE_CHUNK)))

    return Image2DModel.parse(
        image,
        dims=("c", "y", "x"),
        c_coords=list(RGB_CHANNELS),
        scale_factors=[2] * n_extra,
        chunks=(1, IMAGE_CHUNK, IMAGE_CHUNK),
        transformations={"global": Identity()},
    )


# Function to read pixel size of image's level s0 from Space Ranger
def scan_microns_per_pixel(outs: Path, downsample: int) -> float:
    """
    Compute microns per pixel of image's level s0 from Space Ranger's scale
    factors, for viewer's scale bar.

    Space Ranger shapes are in pixels, not microns, so it cannot be derived
    from them as for Xenium.

    Parameters:
    -----------
    outs: pathlib.Path
      Space Ranger outs directory, whose scale factors give scan's size.
    downsample: int
      Factor applied to scan before level s0.

    Returns:
    --------
    microns: float
      Microns per pixel of level s0.
    """
    factors_path = outs / HD_SEGMENTED / "spatial" / "scalefactors_json.json"
    with open(factors_path) as handle:
        return json.load(handle)["microns_per_pixel"] * downsample


def prepare_visium_hd(
    source_path: Path, output_path: str | None, options: dict[str, Any]
) -> None:
    """
    Convert one Visium HD sample, segmented into cells by Space Ranger, to
    SpatialData.

    Reads Space Ranger's 'segmented_outputs' and full-resolution H&E scan,
    which Space Ranger keeps outside its output. Store's frame is pixels of
    pyramid's first level, scan shrunk HD_DOWNSAMPLE times; polygons stay in
    full-resolution pixels under Scale. Rotation turns image and polygons
    alike, since viewer cannot rotate sample. Annotations CSV adds embeddings and
    set lists and keeps only cells it lists; without it, Space Ranger's own
    UMAP and clusters are used.

    Parameters:
    -----------
    source_path: pathlib.Path
      Space Ranger 'outs' folder.
    output_path: str or None
      Output store, relative to data directory.
    options: dict
      'image_path' (full-resolution H&E TIFF), 'annotations_path' (CSV or
      None), 'sample' (sample's value in CSV's 'sample' column, required with
      CSV), 'rotate' (clockwise degrees: 0, 90, 180 or 270) and 'overwrite'.

    Returns:
    --------
    None
    """
    annotations_path = options.get("annotations_path", None)
    sample = options.get("sample", None)
    if annotations_path is not None and not sample:
        raise ValueError("A sample name is required with an annotations CSV")
    final_output_path = check_paths(source_path, output_path, options)
    segmented = source_path / HD_SEGMENTED
    scale = 1 / HD_DOWNSAMPLE

    adata = read_10x_h5(segmented / "filtered_feature_cell_matrix.h5")
    adata.var_names_make_unique()

    if annotations_path is not None:
        cells = read_visium_annotations(annotations_path, sample)
    else:
        cells = read_spaceranger_analysis(segmented)
    if cells is not None:
        missing = cells.index.difference(adata.obs_names)
        if len(missing):
            raise ValueError(f"{len(missing)} annotated cells absent from {segmented}")
        n_dropped = adata.n_obs - len(cells)
        adata = adata[cells.index].copy()
        print(f"Kept {adata.n_obs} annotated cells, dropped {n_dropped}")

    # Lazy; built first, as geometry turns within its frame
    rotate = options.get("rotate", 0)
    image = build_he_pyramid(options["image_path"], HD_DOWNSAMPLE, rotate)
    rotation = None
    if rotate:
        _, height, width = image["scale0"]["image"].shape
        if rotate in (90, 270):
            width, height = height, width
        # Rotation of image frame, conjugated to full-resolution pixels
        to_frame = np.diag([scale, scale, 1.0])
        rotation = (
            np.linalg.inv(to_frame) @ quarter_turn_matrix(rotate, width, height) @ to_frame
        )
        print(f"Rotated {rotate} degrees clockwise")

    cell_shapes = read_polygons(
        segmented / "cell_segmentations.geojson", adata.obs_names, scale, rotation
    )
    nuclei = read_polygons(
        segmented / "nucleus_segmentations.geojson", adata.obs_names, scale, rotation
    )
    if len(cell_shapes) != adata.n_obs or not cell_shapes.index.is_unique:
        raise ValueError(f"{len(cell_shapes)} cell polygons for {adata.n_obs} cells")
    print(f"{len(cell_shapes)} cell and {len(nuclei)} nucleus polygons")

    # Centroids in full-resolution pixels, and in frame polygons are drawn in
    centroids = cell_shapes.geometry.centroid.reindex(adata.obs_names)
    adata.obsm["spatial"] = np.column_stack([centroids.x, centroids.y])
    table, embeddings = build_visium_table(
        adata, cells, adata.obsm["spatial"] * scale, region=HD_CELLS
    )
    print(f"Cells: {table.n_obs}, genes: {table.n_vars}, embeddings: {embeddings}")

    sdata = SpatialData(
        images={VISIUM_IMAGE: image},
        shapes={HD_CELLS: cell_shapes, HD_NUCLEI: nuclei},
        tables={"table": table},
    )
    # Few threads bound memory while image is read and written tile by tile
    with dask.config.set(scheduler="threads", num_workers=4):
        write_with_backup(final_output_path, sdata.write)

    set_rgb_channel_rendering(final_output_path, VISIUM_IMAGE)
    image_group = zarr.open_group(final_output_path / "images" / VISIUM_IMAGE, mode="r+")
    image_group.attrs.update(
        microns_per_pixel=scan_microns_per_pixel(source_path, HD_DOWNSAMPLE)
    )
    # Consolidated metadata written by sdata.write predates attributes above
    zarr.consolidate_metadata(str(final_output_path))
