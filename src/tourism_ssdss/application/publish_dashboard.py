"""Publish an existing TSVO evaluation for the web dashboard."""

import argparse
import json
from pathlib import Path

from tourism_ssdss.application.catalogue import load_divisions
from tourism_ssdss.application.dashboard import prepare_dashboard
from tourism_ssdss.application.published import PublishedResults
from tourism_ssdss.application.settings import boundary_path, results_root


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="Path to a tsvo_evidence_*.trig export")
    parser.add_argument("--results-dir", type=Path, default=results_root(), help="Results directory shared with the API")
    args = parser.parse_args()

    payload = prepare_dashboard(args.export)
    adm3 = boundary_path(3)
    if adm3.is_file():
        division = load_divisions(adm3).get(payload["ds_id"])
        if division:
            payload.update(ds_name=division.name, district=division.district)

    adm4 = boundary_path(4)
    if adm4.is_file():
        document = json.loads(adm4.read_text(encoding="utf-8-sig"))
        names = {}
        for feature in document["features"]:
            props = {key.lower(): value for key, value in feature["properties"].items()}
            gn_id = props.get("gn_pcode") or props.get("adm4_pcode")
            name = props.get("gn_name") or props.get("adm4_name")
            if gn_id and name:
                names[gn_id] = name
        for row in payload["divisions"]:
            if row["gn_name"] == row["gn_id"]:
                row["gn_name"] = names.get(row["gn_id"], row["gn_id"])

    summary = PublishedResults(args.results_dir).publish(payload)
    print(f"#/evaluations/{summary['evaluation_id']}")


if __name__ == "__main__":
    main()
