import shutil
from pathlib import Path
from typing import Any

import anndata as ad
import dask
import dask.array as da
import numpy as np
import pandas as pd
import zarr
from scipy.sparse import (
    csc_matrix,
    issparse,
)
from spatialdata import SpatialData
from spatialdata.models import Image2DModel, PointsModel, TableModel
from spatialdata.transformations import get_transformation, set_transformation
from spatialdata.transformations.transformations import Identity
from spatialdata_io import xenium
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
