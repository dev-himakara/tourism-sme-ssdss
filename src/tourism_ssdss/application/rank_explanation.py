"""Identify the recorded factors that separate two GNs in one assessment."""

from math import isclose, isfinite
import re

NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?"
CONTRIBUTION = re.compile(rf"([\w-]+): {NUMBER} [x×] {NUMBER} = ({NUMBER})", re.ASCII | re.IGNORECASE)


def _contributions(detail: dict) -> dict[str, float]:
    # Published exports record their weighted contributions in this explanation block.
    _, marker, block = (detail.get("explanation") or "").partition(" Weighted contributions: ")
    if not marker:
        return {}

    contributions = {}
    for entry in block.removesuffix(".").split(", "):
        match = CONTRIBUTION.fullmatch(entry)
        if match is None:
            return {}
        feature, value = match.groups()
        number = float(value)
        if feature in contributions or not isfinite(number):
            return {}
        contributions[feature] = number
    return contributions


def comparison_division(divisions: list[dict], gn_id: str) -> dict | None:
    """Choose the closest higher rank, or the closest lower rank for a leader."""
    current = next((row for row in divisions if row["gn_id"] == gn_id), None)
    if current is None or current["rank"] is None:
        return None

    rank = current["rank"]
    higher = [row for row in divisions if row["rank"] is not None and row["rank"] < rank]
    if higher:
        return max(higher, key=lambda row: row["rank"])
    lower = [row for row in divisions if row["rank"] is not None and row["rank"] > rank]
    return min(lower, key=lambda row: row["rank"], default=None)


def explain_comparison(detail: dict, other: dict, other_row: dict) -> dict | None:
    current, reference = _contributions(detail), _contributions(other)
    if not current or current.keys() != reference.keys():
        return None

    values = {indicator["id"]: indicator["value"] for indicator in detail["indicators"]}
    reference_values = {indicator["id"]: indicator["value"] for indicator in other["indicators"]}
    differences = sorted(
        ((feature, value - reference[feature]) for feature, value in current.items()
         if not isclose(value, reference[feature], abs_tol=1e-6)),
        key=lambda pair: (-abs(pair[1]), pair[0]),
    )

    def factor(feature: str) -> dict:
        value, benchmark = values.get(feature), reference_values.get(feature)
        relation = None
        if value is not None and benchmark is not None and value != benchmark:
            relation = "lower" if value < benchmark else "higher"
        return {"id": feature, "relation": relation}

    if not differences:
        return None
    return {
        "gn_name": other_row["gn_name"],
        "rank": other_row["rank"],
        "score": other_row.get("score"),
        "advantages": [factor(feature) for feature, change in differences if change > 0][:2],
        "disadvantages": [factor(feature) for feature, change in differences if change < 0][:2],
    }


def factor_breakdown(detail: dict, other: dict | None) -> dict:
    current = _contributions(detail)
    reference = _contributions(other) if other is not None else {}
    peer_values = {item["id"]: item["value"] for item in other["indicators"]} if other is not None else {}
    return {
        item["id"]: {
            "points": current[item["id"]] * 100 if item["id"] in current else None,
            "peer_points": reference[item["id"]] * 100 if item["id"] in reference else None,
            "peer_value": peer_values.get(item["id"]),
        }
        for item in detail["indicators"]
    }
