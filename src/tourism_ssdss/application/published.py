"""Store immutable, independently readable dashboard responses."""

import hashlib
import json
from pathlib import Path
import shutil
from uuid import UUID, uuid4


class PublishedResults:
    def __init__(self, root: Path):
        self.root = root / "published"
        self.progress_root = root / "progress"

    def collection_progress_path(self, evaluation_id: UUID) -> Path:
        return self.progress_root / f"{evaluation_id}.json"

    def collection_progress(self, evaluation_id: UUID) -> dict | None:
        try:
            return self._read(self.collection_progress_path(evaluation_id))
        except (OSError, ValueError):
            return None

    @staticmethod
    def _detail_name(gn_id: str) -> str:
        return hashlib.sha256(gn_id.encode("utf-8")).hexdigest() + ".json"

    def publish(self, payload: dict) -> dict:
        evaluation_id = UUID(payload["evaluation_id"])
        existing = self.summary(evaluation_id)
        if existing is not None:
            return existing

        summary = {key: value for key, value in payload.items() if key != "gn_details"}
        target = self.root / str(evaluation_id)
        staging = self.root / f".staging-{uuid4()}"
        staging.mkdir(parents=True)
        try:
            self._write(staging / "summary.json", summary)
            for gn_id, detail in payload["gn_details"].items():
                self._write(staging / self._detail_name(gn_id), detail)
            try:
                staging.rename(target)
            except OSError:
                existing = self.summary(evaluation_id)
                if existing is None:
                    raise
                return existing
            return summary
        finally:
            if staging.exists():
                shutil.rmtree(staging)

    @staticmethod
    def _write(path: Path, payload: dict) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")

    @staticmethod
    def _read(path: Path) -> dict | None:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def summary(self, evaluation_id: UUID) -> dict | None:
        return self._read(self.root / str(evaluation_id) / "summary.json")

    def has_evaluation(self, evaluation_id: UUID) -> bool:
        return (self.root / str(evaluation_id) / "summary.json").is_file()

    def gn_detail(self, evaluation_id: UUID, gn_id: str) -> dict | None:
        return self._read(self.root / str(evaluation_id) / self._detail_name(gn_id))
