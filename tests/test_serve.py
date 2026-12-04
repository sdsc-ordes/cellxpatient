import io
import json

import pandas as pd
import pytest
from fastapi import status
from fastapi.testclient import TestClient

from cellxpatient import serve
from cellxpatient.build import VITESSCE_SCHEMA_VERSION
from cellxpatient.settings import DATA_URL


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Monkeypatch the data directory mounted to the app."""

    fake_data_dir = tmp_path / "data_dir"
    fake_data_dir.mkdir()
    monkeypatch.setattr(serve, "DATA_DIR", fake_data_dir)

    return fake_data_dir


@pytest.fixture
def frontend_dir(tmp_path, monkeypatch):
    """Monkeypatch the frontend directory mounted to the app."""

    fake_frontend_dir = tmp_path / "frontend"
    fake_frontend_dir.mkdir()
    monkeypatch.setattr(serve, "FRONTEND_DIR", fake_frontend_dir)

    return fake_frontend_dir


@pytest.fixture
def group_builder_config(data_dir):
    """Config with a group builder component and samples CSV in data dir."""
    samples = pd.DataFrame({"sample": ["S1", "S2"], "disease": ["diseaseA", "healthy"]})
    samples.to_csv(data_dir / "samples.csv", index=False)
    files = [{
        "fileType": "sampleSets.csv",
        "url": f"{DATA_URL}/samples.csv",
        "options": {"sampleSets": [{"name": "Disease", "column": "disease"}]},
    }]
    return minimal_test_config("sampleGroupBuilder", files)


def minimal_test_config(
    view_component: str = "description",
    files: list | None = None
) -> dict:
    """Config with minimal format."""
    if files is None:
        files = []
    minimal_config = {
        "version": VITESSCE_SCHEMA_VERSION,
        "name": "Minimal",
        "datasets": [{"files": files}],
        "layout": [{"component": view_component, "x": 0, "y": 0, "w": 2, "h": 2}],
    }
    return minimal_config


def test_serve_minimal_config(data_dir, frontend_dir):
    """Test serve behaviour with minimal config."""
    minimal_config = minimal_test_config()
    app = serve.create_app(minimal_config)
    client = TestClient(app)
    response = client.get("/api/config")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["height"] is None
    assert response.json()["config"] == minimal_config


def test_serve_config_with_app_height(data_dir, frontend_dir):
    """Test that app.height from config is sent as page height."""
    app_height = 1600
    config = minimal_test_config()
    config["app"] = {"height": app_height}
    client = TestClient(serve.create_app(config))
    response = client.get("/api/config")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["height"] == app_height


def test_serve_config_with_group_builder_with_sample_csv(group_builder_config, frontend_dir):
    """Test serve behaviour with config with group builder in view components."""

    app = serve.create_app(group_builder_config)
    client = TestClient(app)
    response = client.get("/api/config")
    config = response.json()["config"]

    group_builder_view = config["layout"][0]
    assert group_builder_view["props"]["customSetName"] == serve.CUSTOM_SET_NAME
    assert group_builder_view["props"]["groupLabels"] == serve.GROUP_LABELS

    file = config["datasets"][0]["files"][0]
    assert {"name": serve.CUSTOM_SET_NAME, "column": serve.CUSTOM_COLUMN} in file["options"]["sampleSets"]
    assert file["url"] == serve.SAMPLES_ENDPOINT


def test_serve_config_with_group_builder_without_sample_csv(data_dir, frontend_dir):
    """Test error raising in the absence of sample sets CSV but group builder in config."""

    with pytest.raises(ValueError, match=r"no sampleSets\.csv"):
        _ = serve.create_app(minimal_test_config(view_component="sampleGroupBuilder"))


def test_samples_endpoint_without_groups(group_builder_config, frontend_dir):
    """Samples endpoint without marked groups should label all samples with OTHER_LABEL."""

    client = TestClient(serve.create_app(group_builder_config))
    response = client.get(serve.SAMPLES_ENDPOINT)

    assert response.status_code == status.HTTP_200_OK
    table = pd.read_csv(io.StringIO(response.text))
    assert table[serve.CUSTOM_COLUMN].tolist() == [serve.OTHER_LABEL] * 2


def test_samples_endpoint_with_groups(group_builder_config, frontend_dir):
    """Samples endpoint should label samples according to the groups."""
    client = TestClient(serve.create_app(group_builder_config))
    groups = {"A": {"Disease": ["diseaseA"]}, "B": {"Disease": ["healthy"]}}
    response = client.get(serve.SAMPLES_ENDPOINT, params={"groups": json.dumps(groups)})

    assert response.status_code == status.HTTP_200_OK, response.text
    table = pd.read_csv(io.StringIO(response.text))
    assert table[serve.CUSTOM_COLUMN].tolist() == ["Group A", "Group B"]


@pytest.mark.parametrize("groups", [
    "not json",
    json.dumps({"A": {"Unknown": ["x"]}}),
    json.dumps({"A": {"Disease": ["healthy"]}, "B": {"Disease": ["healthy"]}}),
])
def test_samples_endpoint_rejects_invalid_groups(group_builder_config, frontend_dir, groups):
    """Samples endpoint should return 400 for incorrect group formatting."""
    client = TestClient(serve.create_app(group_builder_config))
    response = client.get(serve.SAMPLES_ENDPOINT, params={"groups": groups})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
