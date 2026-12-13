"""The official DS catalogue and the supported assessment configurations."""

from dataclasses import dataclass
import json
from pathlib import Path
import re

DS_ID_PATTERN = r"^LK[0-9]{4}$"


@dataclass(frozen=True)
class Division:
    ds_id: str
    name: str
    district: str


@dataclass(frozen=True)
class AssessmentModel:
    business_category: str
    rule_set_version: str
    scenario_id: str


MODELS = {
    "Accommodation": AssessmentModel("Accommodation", "0.2.0", "baseline_equal_weight_v3"),
}


def load_divisions(path: Path) -> dict[str, Division]:
    """Read DS metadata from the same ADM3 file supplied to collection."""
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if document.get("type") != "FeatureCollection":
        raise ValueError("ADM3 boundaries must be a GeoJSON FeatureCollection.")

    divisions = {}
    for feature in document["features"]:
        properties = {key.lower(): value for key, value in feature["properties"].items()}
        ds_id = str(properties.get("ds_pcode") or properties.get("adm3_pcode") or properties.get("pcode") or "")
        ds_id = ds_id.strip().upper()
        name = str(properties.get("ds_name") or properties.get("adm3_name") or properties.get("name") or "").strip()
        district = str(properties.get("district_name") or properties.get("adm2_name") or "").strip()
        if not re.fullmatch(DS_ID_PATTERN, ds_id) or not name or ds_id in divisions:
            raise ValueError(f"Invalid or duplicate ADM3 catalogue entry for {ds_id!r}.")
        divisions[ds_id] = Division(ds_id, name, district)
    if not divisions:
        raise ValueError("The ADM3 catalogue is empty.")
    return divisions
