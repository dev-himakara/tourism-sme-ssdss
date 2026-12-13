"""Invoke the pipeline in a fresh workspace and read its publication receipt."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from tourism_ssdss.application.settings import boundary_path, pipeline_root


class CollectionBudgetExceeded(RuntimeError):
    """The collector exited using the request-budget status from run_for_dss."""


def collect_and_publish(ds_id: str, *, progress_path: Path | None = None) -> str:
    root = pipeline_root()
    ds_boundary, gn_boundary = boundary_path(3), boundary_path(4)
    for boundary in (ds_boundary, gn_boundary):
        if not boundary.is_file():
            raise FileNotFoundError(f"Missing administrative boundary file: {boundary}")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    env["PYTHONUTF8"] = "1"
    for name in ("DSS_JOBS_DSN", "DSS_SUPABASE_DSN"):
        env.pop(name, None)

    with TemporaryDirectory(prefix="tourism-collection-") as directory:
        workspace = Path(directory)
        shutil.copytree(root / "config", workspace / "config", ignore=shutil.ignore_patterns("__pycache__"))
        inputs = workspace / "input"
        inputs.mkdir()
        for name in ("category_queries.csv", "ds_division_selection.csv"):
            shutil.copy2(root / "input" / name, inputs / name)
        receipt_path = workspace / "publication.json"

        command = [
            sys.executable, "-m", "src.run_for_dss",
            "--ds-id", ds_id, "--ds-boundary", str(ds_boundary), "--gn-boundary", str(gn_boundary),
            "--receipt", str(receipt_path),
        ]
        if progress_path is not None:
            command.extend(["--progress-file", str(progress_path.resolve())])
        process = subprocess.run(command, cwd=workspace, env=env, timeout=3600)
        if process.returncode == 20:
            raise CollectionBudgetExceeded("The configured Google Places request budget was insufficient.")
        process.check_returncode()

        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        pipeline_run_id = receipt.get("pipeline_run_id")
        if receipt.get("ds_id") != ds_id or not isinstance(pipeline_run_id, str) or not re.fullmatch(
            r"RUN-[a-f0-9]{32}", pipeline_run_id
        ):
            raise ValueError("The pipeline did not confirm the requested DS publication.")
        return pipeline_run_id
