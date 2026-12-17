import json

import numpy as np
import pandas as pd
import pytest
import zarr
from anndata.io import write_elem

from cellxpatient.datasets import read_microns_per_unit, read_set_order

IMAGE_MICRONS = 0.5


def write_attrs(path, attrs):
    path.mkdir(parents=True)
    (path / "zarr.json").write_text(json.dumps({"attributes": attrs}))


def scale_transform(scale):
    return {"coordinateTransformations": [{"type": "scale", "scale": scale}]}


def test_read_microns_per_unit_inverts_shapes_scale(tmp_path):
    write_attrs(tmp_path / "shapes" / "cells", scale_transform([4.0, 4.0]))

    microns = read_microns_per_unit(tmp_path, "images/none", "shapes/cells")

    assert microns == pytest.approx(0.25)


def test_read_microns_per_unit_prefers_image_attribute(tmp_path):
    write_attrs(tmp_path / "images" / "he", {"microns_per_pixel": IMAGE_MICRONS})
    write_attrs(tmp_path / "shapes" / "cells", scale_transform([4.0, 4.0]))

    microns = read_microns_per_unit(tmp_path, "images/he", "shapes/cells")

    assert microns == IMAGE_MICRONS


@pytest.mark.parametrize(
    "attrs",
    [
        {"coordinateTransformations": [{"type": "identity"}]},
        scale_transform([4.0, 2.0]),
    ],
)
def test_read_microns_per_unit_without_uniform_scale(tmp_path, attrs):
    write_attrs(tmp_path / "shapes" / "cells", attrs)

    assert read_microns_per_unit(tmp_path, "images/none", "shapes/cells") is None


def write_column(path, values):
    group = zarr.open_group(path.parent, mode="a")
    write_elem(group, path.name, values)


def test_read_set_order_keeps_category_order_of_present_sets(tmp_path):
    column = pd.Categorical(
        ["10", "2", None, "2"], categories=["2", "5", "10"], ordered=False
    )
    write_column(tmp_path / "obs" / "clusters", column)

    assert read_set_order(tmp_path / "obs" / "clusters") == ["2", "10"]


@pytest.mark.parametrize(
    "values",
    [
        pd.array(["b", "a", None, "b"]),
        # Stored as array; categorical and nullable columns are groups
        np.array(["b", "a", "b"], dtype=object),
    ],
)
def test_read_set_order_sorts_plain_strings(tmp_path, values):
    write_column(tmp_path / "obs" / "types", values)

    assert read_set_order(tmp_path / "obs" / "types") == ["a", "b"]
