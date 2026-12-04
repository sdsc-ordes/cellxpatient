import pytest

from cellxpatient import build, datasets, preprocess, serve, settings

        # default

@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    fake_data_dir = tmp_path / "data_dir"
    fake_data_dir.mkdir()
    for module in [settings, serve, datasets, build, preprocess]:
        monkeypatch.setattr(module, "DATA_DIR", fake_data_dir)
    return fake_data_dir
