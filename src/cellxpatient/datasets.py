import json
from pathlib import Path
from typing import Any

import anndata as ad
import pandas as pd
import zarr
from anndata.io import read_elem
from vitessce import (
    AnnDataWrapper,
    SpatialDataWrapper,
    VitessceConfig,
)
from vitessce.config import (
    VitessceConfigDataset,
)

from cellxpatient.settings import CENTROIDS_KEY, DATA_DIR, DATA_URL

ANNDATA_DEFAULTS = {
    "obs_embedding_paths": ["obsm/X_umap"],
    "obs_embedding_names": ["UMAP"],
    "obs_set_paths": ["obs/pred_cell_type"],
    "obs_set_names": ["Cell Type"],
    "obs_feature_matrix_path": "X",
    "initial_feature_filter_path": "var/highly_variable",
}


SPATIALDATA_DEFAULTS = {
    "image_path": "images/morphology_focus",
    "obs_feature_matrix_path": "tables/table/X",
    "obs_seg_paths": [
        "shapes/cell_boundaries",
        "shapes/nucleus_boundaries",
    ]
}


SAMPLE_ID_DEFAULT = "sample"

# featureType keeping metrics apart from genes; also metric channel's obsType,
# which labels its layer row
METRIC_TYPE = "metric"

# Viewer decodes these as BigInt, which its column loader cannot store, so one
# such column silently blanks every metric
UNLOADABLE_DTYPES = {"int64", "uint64"}


class DatasetError(ValueError):
    """The data on disk doesn't match what the template asks for."""


def get_valid_dataset_path(
    options: dict[str, Any],
) -> Path:
    dataset_path = options.get("dataset_path", None)
    if dataset_path is None:
        raise ValueError("dataset_path is required in YAML template per dataset entry.")
    dataset_path = Path(DATA_DIR, dataset_path)
    if not dataset_path.exists():
        raise ValueError(f"Dataset path {dataset_path} does not exist")
    return dataset_path


def check_data_path_consistency(
    zarr_path: Path,
    options: dict[str,Any],
    comparison: dict[str,Any],
    table_path: str = ""
) -> None:

    root = zarr.open_group(zarr_path, mode="r")

    data_paths = []
    for option_name, option in options.items():
        if option is not None and "path" in option_name:
            if isinstance(option, str):
                data_paths.append(option)
            else:
                data_paths.extend(option)

    if comparison:
        sample_col = comparison.get("sample_id_col", SAMPLE_ID_DEFAULT)
        data_paths += [f"{table_path}obs/{c}" for c in [sample_col, *comparison.get("sample_grouping_cols", [])]]

    # Report on all missing or wrong paths at once
    missing = []
    for path in data_paths:
        try:
            root[path]
        except KeyError:
            missing.append(path)
    if missing:
        raise DatasetError(
            f"Referenced data paths in template not found in {zarr_path.name}: {', '.join(missing)}"
        )


# Function to reject metric columns viewer cannot load
def check_metric_dtypes(zarr_path: Path, metric_paths: list[str]) -> None:
    """
    Raise when listed metric column has dtype viewer cannot load.

    Columns are read by Vitessce's obsFeatureColumns loader, which copies them
    into Float32Array: int64 decodes as BigInt there and fails silently,
    blanking every metric of same file definition.

    Parameters:
    -----------
    zarr_path: Path
      Path to SpatialData store holding metric columns.
    metric_paths: list of str
      Store paths of metric columns, as listed in template.
    """
    root = zarr.open_group(zarr_path, mode="r")
    unloadable = [
        path for path in metric_paths
        if str(getattr(root[path], "dtype", "")) in UNLOADABLE_DTYPES
    ]
    if unloadable:
        raise DatasetError(
            f"Metric columns in {zarr_path.name} are 64-bit integers, which viewer cannot load: " +
            f"{', '.join(unloadable)}. Convert store again to downcast them."
        )


def check_sample_level(
    obs: pd.DataFrame,
    sample_col: str,
    grouping_cols: list[str]
) -> None:
    # Check that each sample has one possible value (NaN or else) per grouping column.
    per_sample = obs.groupby(sample_col, observed=True)[grouping_cols].nunique(dropna=False)
    varying = [c for c in grouping_cols if (per_sample[c] > 1).any()]
    if varying:
        raise DatasetError(
            f"Grouping columns vary within a sample: {', '.join(varying)}. " +
            "Only sample-level metadata can be used for grouping."
        )


def get_dataset_data(
    dataset_data: dict[str, Any],
    defaults: dict[str, Any]
) -> dict[str, Any]:
    return {**defaults, **dataset_data}


def build_data_url(path: Path) -> str:
    return (
        f"{DATA_URL}/"
        f"{path.relative_to(DATA_DIR).as_posix()}"
    )


def write_sample_sets(
    adata_obs: pd.DataFrame,
    sample_id: str,
    sample_categories: list[str],
    samples_path: Path
):
    columns_subset = [*sample_categories, sample_id]
    samples_metadata = pd.DataFrame(adata_obs[columns_subset].copy())
    check_sample_level(samples_metadata, sample_id, sample_categories)
    samples_metadata = samples_metadata.drop_duplicates(
        subset=sample_id).set_index(sample_id)
    samples_metadata.to_csv(samples_path)


def prepare_comparison_metadata(
    adata_path: Path,
    comparison_config: dict[str, Any]
)-> list[dict[str,Any]]:

    dataset_path = Path(str(adata_path).split(".zarr")[0])
    samples_path = dataset_path.parent / (dataset_path.stem + "_samples.csv")

    adata_obs = pd.DataFrame(ad.read_zarr(adata_path).obs)
    sample_col = comparison_config.get("sample_id_col", SAMPLE_ID_DEFAULT)
    comparison_categories = comparison_config.get("sample_grouping_cols", [])
    write_sample_sets(adata_obs, sample_col, comparison_categories, samples_path)

    url = build_data_url(samples_path)
    comparison_files_config = [
        {
            "file_type": "sampleSets.csv",
            "url": url,
            "coordination_values": {
                "sampleType": "sample"
            },
            "options": {
                "sampleIndex": sample_col,
                "sampleSets": [{"name": comparison_cat, "column": comparison_cat}
                for comparison_cat in comparison_categories]
            }
        }
    ]
    url = build_data_url(adata_path)
    comparison_files_config.append(
        {
            "file_type": "sampleEdges.anndata.zarr",
            "url": url,
            "coordination_values": {
                "obsType": "cell",
                "sampleType": "sample"
            },
            "options": {
                "path": f"obs/{sample_col}"
            }
        }
    )
    return comparison_files_config


def add_anndata_dataset(
    vc: VitessceConfig,
    dataset_name: str,
    dataset: dict[str, Any],
) -> dict[str, VitessceConfigDataset]:

    options = get_dataset_data(dataset.get("data", {}), ANNDATA_DEFAULTS)
    adata_path = get_valid_dataset_path(dataset)
    comparison = dataset.get("sample_comparison", {})

    check_data_path_consistency(adata_path, options, comparison)

    # Add datasets to the widget (dataset = container for file per data type)
    vit_dataset = vc.add_dataset(
        name=dataset_name)

    # Use AnnDataWrapper to automatically handle pahts to relevant data
    _ = vit_dataset.add_object(
        AnnDataWrapper(
            adata_path=adata_path.relative_to(DATA_DIR),
            **options
        )
    )

    if comparison:
        comparison_files = prepare_comparison_metadata(
            adata_path, comparison)
        for file_info in comparison_files:
            _ = vit_dataset.add_file(
                file_type=file_info["file_type"],
                url=file_info["url"],
                options=file_info["options"],
                coordination_values=file_info["coordination_values"]
            )
    return {dataset_name: vit_dataset}


def add_spatial_dataset(
    vc: VitessceConfig,
    dataset_name: str,
    dataset: dict[str, Any],
) -> dict[str, VitessceConfigDataset]:

    options = get_dataset_data(dataset.get("data", {}), SPATIALDATA_DEFAULTS)
    spatialzarr_path = get_valid_dataset_path(dataset)
    comparison_metadata = dataset.get("sample_comparison", {})
    check_data_path_consistency(spatialzarr_path, options, comparison_metadata, table_path="tables/table/")

    # Add datasets to the widget (dataset = container for file per data type)
    vitessce_dataset = vc.add_dataset(
        name=dataset_name)

    # Spots (Visium) get own obsType, which names their layer in viewer
    spots = bool(options.get("obs_spots_path"))
    # Own file def below, not SpatialDataWrapper option
    metric_paths = options.pop("obs_metric_paths", None)
    if metric_paths:
        check_metric_dtypes(spatialzarr_path, metric_paths)
    _ = vitessce_dataset.add_object(
        SpatialDataWrapper(
            sdata_path=str(spatialzarr_path.relative_to(DATA_DIR)),
            **options,
            coordination_values={
                "obsType": "spot" if spots else "cell",
                "featureType": "gene",
                "featureValueType": "expression",
            }
        )
    )

    obs_seg_paths = options.pop("obs_seg_paths")
    for seg_path in obs_seg_paths:
        url = f"{DATA_URL}/{spatialzarr_path.relative_to(DATA_DIR).as_posix()}"
        if 'cell' in seg_path:
            seg_type = "cell"
        elif 'nucleus' in seg_path:
            seg_type = "nucleus"
        else:
            seg_type = "cell"
        # No tablePath: ids come from element's own index, not table by position
        _ = vitessce_dataset.add_file(
            file_type = "shapes.spatialdata.zarr",
            url=url,
            coordination_values={
                "obsType": seg_type,
                "fileUid": seg_type
            },
            options={"path": seg_path}
        )

    # Transcripts get own obsType, or viewer would name their layer "Cell";
    # stores converted before transcripts were written have none
    if (spatialzarr_path / "points" / "transcripts").is_dir():
        _ = vitessce_dataset.add_object(
            SpatialDataWrapper(
                sdata_path=str(spatialzarr_path.relative_to(DATA_DIR)),
                obs_points_path="points/transcripts",
                # Named so viewer reads by region instead of fetching whole file
                obs_points_feature_index_column="feature_name_codes",
                obs_points_morton_code_column="morton_code_2d",
                coordination_values={"obsType": "transcript"},
            )
        )

    # No SpatialData file type carries cell locations, so table is added again
    # as plain AnnData; stores converted before centroids were written have none.
    # Spot layer builds own lasso index from spots, so needs none
    table_path = spatialzarr_path / "tables" / "table"
    if not spots and (table_path / "obsm" / CENTROIDS_KEY).is_dir():
        _ = vitessce_dataset.add_object(
            AnnDataWrapper(
                adata_path=str(table_path.relative_to(DATA_DIR)),
                obs_locations_path=f"obsm/{CENTROIDS_KEY}",
                coordination_values={"obsType": "cell"},
            )
        )

    # Metric colours own layer of cell polygons; its channel finds values by
    # featureType, kept apart from genes
    if metric_paths:
        # SpatialDataWrapper drops obs_feature_column_paths, hence plain AnnData
        _ = vitessce_dataset.add_object(
            AnnDataWrapper(
                adata_path=str(table_path.relative_to(DATA_DIR)),
                obs_feature_column_paths=[
                    path.removeprefix("tables/table/") for path in metric_paths
                ],
                coordination_values={
                    "obsType": METRIC_TYPE,
                    "featureType": METRIC_TYPE,
                },
            )
        )

    if comparison_metadata:
        comparison_files = prepare_comparison_metadata(
            table_path, comparison_metadata)
        for file_info in comparison_files:
            _ = vitessce_dataset.add_file(
                file_type=file_info["file_type"],
                url=file_info["url"],
                options=file_info["options"],
                coordination_values=file_info["coordination_values"]
            )

    return { dataset_name: vitessce_dataset }


# Function to read size of viewer's world unit in microns
def read_microns_per_unit(
    spatialzarr_path: Path,
    image_path: str,
    seg_path: str,
) -> float | None:
    """
    Read how many microns one unit of store's coordinate frame spans.

    Viewer's scale bar needs it: frame unit is image pixel, not micron.
    Image attribute 'microns_per_pixel' wins when present; otherwise shapes'
    scale is used, as Xenium stores keep polygons in microns, scaled to
    image pixels.

    Parameters:
    -----------
    spatialzarr_path: pathlib.Path
      Path to SpatialData .zarr store on disk.
    image_path: str
      Image element path within store (e.g. 'images/morphology_focus').
    seg_path: str
      Segmentation element path within store (e.g. 'shapes/cell_boundaries').

    Returns:
    --------
    microns: float or None
      Microns per unit, or None when store gives no way to tell.
    """
    meta_path = spatialzarr_path / image_path / "zarr.json"
    if meta_path.is_file():
        with open(meta_path) as handle:
            attrs = json.load(handle).get("attributes", {})
        if attrs.get("microns_per_pixel"):
            return float(attrs["microns_per_pixel"])

    if not seg_path.startswith("shapes/"):
        return None
    meta_path = spatialzarr_path / seg_path / "zarr.json"
    if not meta_path.is_file():
        return None
    with open(meta_path) as handle:
        attrs = json.load(handle).get("attributes", {})
    for transform in attrs.get("coordinateTransformations", []):
        scale = transform.get("scale")
        if transform.get("type") == "scale" and scale and scale[0] == scale[-1]:
            return 1 / scale[0]

    return None


# Function to find microns per world unit shared by template's spatial datasets
def read_config_microns_per_unit(
    datasets: dict[str, Any],
) -> float | None:
    """
    Read microns per world unit of every spatial dataset of template.

    Config carries one value for its scale bars, so it is kept only when all
    spatial datasets agree on it.

    Parameters:
    -----------
    datasets: dict
      Template's datasets section, keyed by dataset ID.

    Returns:
    --------
    microns: float or None
      Shared microns per unit, or None without spatial dataset, when one
      gives no value, or when they differ.
    """
    values = set()
    for dataset in datasets.values():
        if dataset["type"] != "spatialdata_zarr":
            continue
        options = get_dataset_data(dataset.get("data", {}), SPATIALDATA_DEFAULTS)
        # Spot stores may list no segmentation; their image holds the value
        values.add(
            read_microns_per_unit(
                get_valid_dataset_path(dataset),
                options["image_path"],
                next(iter(options["obs_seg_paths"]), ""),
            )
        )

    return values.pop() if len(values) == 1 else None


# Function to read radius spot layer draws spots with
def read_spot_radius(dataset: dict[str, Any]) -> float:
    """
    Read spot radius of spatial dataset's spots element.

    Viewer's spot layer takes one radius for all spots, in units of store's
    frame; Visium converter writes same radius on every spot.

    Parameters:
    -----------
    dataset: dict
      Template's dataset entry, with 'obs_spots_path' in its data.

    Returns:
    --------
    radius: float
      Radius of first spot.
    """
    spots_path = dataset["data"]["obs_spots_path"]
    shapes = pd.read_parquet(
        get_valid_dataset_path(dataset) / spots_path / "shapes.parquet",
        columns=["radius"],
    )

    return float(shapes["radius"].iloc[0])


# Function to list obs column's set names in order Vitessce colours them
def read_set_order(column_path: Path) -> list[str]:
    """
    List set names of obs column in palette order.

    Vitessce gives each set palette colour of its position among values present
    in table: category order for categorical columns, sorted names otherwise.
    Writing that order into config lets viewer keep it when sets change.

    Parameters:
    -----------
    column_path: pathlib.Path
      Path to obs column within zarr store (e.g. '.../tables/table/obs/x').

    Returns:
    --------
    names: list of str
      Set names present in column, in palette order; missing values excluded.
    """
    values = read_elem(zarr.open(column_path, mode="r"))
    present = pd.Series(values).dropna()
    if isinstance(present.dtype, pd.CategoricalDtype):
        used = set(present.unique())
        return [str(name) for name in present.cat.categories if name in used]

    return sorted(present.astype(str).unique())


# Function to collect set order of every cell set hierarchy in template
def read_config_set_order(
    datasets: dict[str, Any],
) -> dict[str, list[str]]:
    """
    Read set names in palette order for each obs set column of template.

    Parameters:
    -----------
    datasets: dict
      Template's datasets section, keyed by dataset ID.

    Returns:
    --------
    order: dict
      Set names in palette order, keyed by hierarchy name ('obs_set_names').
    """
    order = {}
    for dataset in datasets.values():
        defaults = (
            ANNDATA_DEFAULTS
            if dataset["type"] == "anndata_zarr"
            else SPATIALDATA_DEFAULTS
        )
        options = get_dataset_data(dataset.get("data", {}), defaults)
        dataset_path = get_valid_dataset_path(dataset)
        for path, name in zip(
            options.get("obs_set_paths", []),
            options.get("obs_set_names", []),
            strict=True,
        ):
            order[name] = read_set_order(dataset_path / path)

    return order


def prepare_datasets(
    vc: VitessceConfig,
    datasets: dict[str, Any]
) -> dict[str, VitessceConfigDataset]:

    vitessce_datasets: dict[str, VitessceConfigDataset] = {}
    for dataset_name, dataset in datasets.items():
        if dataset["type"] == "anndata_zarr":
            vit_dataset = add_anndata_dataset(vc, dataset_name, dataset)
            vitessce_datasets.update(vit_dataset)
        if dataset["type"] == "spatialdata_zarr":
            vit_dataset = add_spatial_dataset(vc, dataset_name, dataset)
            vitessce_datasets.update(vit_dataset)
    return vitessce_datasets
