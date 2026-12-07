import copy
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from cellxpatient.settings import DATA_DIR, DATA_URL, FRONTEND_DIR, HOST

# Custom comparison column, generated on the fly from the groups built in the UI.
# Sent to Group Builder view as props; its code assumes group keys "A" and "B".
CUSTOM_SET_NAME = "Custom comparison"
CUSTOM_COLUMN = "__custom_comparison__"
GROUP_LABELS = {"A": "Group A", "B": "Group B"}
OTHER_LABEL = "Other"
SAMPLES_ENDPOINT = "/api/samples.csv"


def load_config(
    config_path: Path,
) -> dict[str, Any]:

    with open(config_path) as f:
        return json.load(f)


def resolve_data_path(url: str) -> Path:
    prefix = DATA_URL.rstrip("/") + "/"
    if not url.startswith(prefix):
        raise ValueError(f"Sample sets URL {url!r} is not served under {DATA_URL!r}")
    return Path(DATA_DIR) / url[len(prefix):]


def prepare_custom_groups(
    config_dict: dict[str, Any],
) -> tuple[dict[str, Any], pd.DataFrame | None, dict[str, str]]:
    config = copy.deepcopy(config_dict)

    # Keep in sync the backend/frontend metadata used to build custom groups
    has_group_builder = False
    for view in config.get("layout", []):
        if view.get("component") == "sampleGroupBuilder":
            has_group_builder = True
            view.setdefault("props", {}).update({
                "customSetName": CUSTOM_SET_NAME,
                "groupLabels": GROUP_LABELS,
            })

    # Append custom column to label samples belonging to group A/B
    for dataset in config.get("datasets", []):
        for file in dataset.get("files", []):
            if file.get("fileType") != "sampleSets.csv":
                continue

            options = file.setdefault("options", {})
            sample_sets = options.get("sampleSets", [])

            samples = pd.read_csv(
                resolve_data_path(file["url"]),
                dtype=str,
                keep_default_na=False,
            )

            name_to_column = {entry["name"]: entry["column"] for entry in sample_sets}

            options["sampleSets"] = [
                *sample_sets,
                {"name": CUSTOM_SET_NAME, "column": CUSTOM_COLUMN},
            ]

            # Do not read from csv file anymore but update cached data directly
            file["url"] = SAMPLES_ENDPOINT

            return config, samples, name_to_column

    # Group Builder has nothing to build groups from without sample sets
    if has_group_builder:
        raise ValueError(
            "The config has a sampleGroupBuilder view but no sampleSets.csv file."
        )

    # Config without sample comparison: serve it unchanged
    return config, None, {}


def match_samples(
    samples: pd.DataFrame,
    name_to_column: dict[str, str],
    criteria: dict[str, list[str]],
) -> pd.Series:

    active = {name: values for name, values in criteria.items() if values}

    if not active:
        return pd.Series(False, index=samples.index)

    mask = pd.Series(True, index=samples.index)

    for set_name, values in active.items():
        column = name_to_column.get(set_name)
        if column is None:
            raise HTTPException(400, f"Unknown sample category: {set_name!r}")
        mask &= samples[column].isin([str(v) for v in values])

    return mask


def create_app(
    config_dict: dict[str, Any],
) -> FastAPI:
    app = FastAPI()

    # None lets frontend fill browser window
    app_height = config_dict.get("app", {}).get("height")
    served_config, samples, name_to_column = prepare_custom_groups(config_dict)

    @app.get("/api/config")
    def get_config():
        return {
            "config": served_config,
            "height": app_height,
        }

    def get_samples(groups: str | None = Query(None)):
        table = samples.copy()
        table[CUSTOM_COLUMN] = OTHER_LABEL

        if groups:
            try:
                parsed = json.loads(groups)
            except json.JSONDecodeError as error:
                raise HTTPException(400, f"Invalid groups parameter: {error}")

            masks = {
                key: match_samples(samples, name_to_column, parsed.get(key, {}))
                for key in GROUP_LABELS
            }

            overlap = masks["A"] & masks["B"]
            if overlap.any():
                raise HTTPException(
                    400,
                    f"Groups overlap on {int(overlap.sum())} sample(s).",
                )

            for key, label in GROUP_LABELS.items():
                table.loc[masks[key], CUSTOM_COLUMN] = label

        return Response(
            table.to_csv(index=False),
            media_type="text/csv",
        )

    # Sample table endpoint only exists for configs with sample comparison
    if samples is not None:
        app.add_api_route(SAMPLES_ENDPOINT, get_samples, methods=["GET"])

    # Serve data files.
    app.mount(
        DATA_URL,
        StaticFiles(directory=DATA_DIR),
        name="data",
    )

    app.mount(
        "/",
        StaticFiles(directory=FRONTEND_DIR, html=True),
        name="frontend",
    )

    return app


def serve_config(
    config_path: Path,
    port: int,
) -> None:

    config_dict = load_config(config_path)

    app = create_app(config_dict)

    # Env varibale set in just recipe when launching frontend in dev mode
    dev_flag = os.environ.get("CELLXPATIENT_DEV", "")
    if dev_flag in {"1", "true", "True"}:
        dev_mode = True
    else:
        dev_mode = False

    # Hide uvicorn's startup lines with wrong address in dev mode
    log_level = "info"
    if dev_mode:
        log_level="warning"

    uvicorn.run(
        app,
        host=HOST,
        port=port,
        log_level=log_level
    )
