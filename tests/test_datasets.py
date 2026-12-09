import json

import pytest

from cellxpatient.datasets import read_microns_per_unit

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
