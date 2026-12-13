import pytest

from tourism_ssdss.application.rank_explanation import comparison_division, explain_comparison, factor_breakdown


@pytest.mark.parametrize(("gn", "expected"), [("A", "C"), ("B", "C"), ("C", "A"), ("D", "C"), ("E", None)])
def test_comparison_uses_adjacent_distinct_rank(gn, expected):
    rows = [dict(gn_id=name, rank=rank) for name, rank in zip("ABCDE", (1, 1, 3, 4, None))]
    row = comparison_division(rows, gn)
    assert (row["gn_id"] if row else None) == expected


def test_comparison_uses_weighted_differences_including_zero():
    current = {
        "explanation": "Assessment. Weighted contributions: accessibility_aggregate: 0.5 x 0.2 = 0.1, "
                       "direct_competitor_density: 0 x 0.8 = 0.",
        "indicators": [{"id": "accessibility_aggregate", "value": 20}, {"id": "direct_competitor_density", "value": 8}],
    }
    peer = {
        "explanation": "Assessment. Weighted contributions: accessibility_aggregate: 0 × 0.2 = 0, "
                       "direct_competitor_density: 1 × 0.8 = 0.8.",
        "indicators": [{"id": "accessibility_aggregate", "value": 50}, {"id": "direct_competitor_density", "value": 2}],
    }
    assert explain_comparison(current, peer, {"gn_name": "Example", "rank": 1}) == {
        "gn_name": "Example", "rank": 1, "score": None,
        "advantages": [{"id": "accessibility_aggregate", "relation": "lower"}],
        "disadvantages": [{"id": "direct_competitor_density", "relation": "higher"}],
    }
    assert explain_comparison(current, {**peer, "explanation": None}, {"gn_name": "Example", "rank": 1}) is None
    assert factor_breakdown(current, peer)["direct_competitor_density"] == {
        "points": 0, "peer_points": 80, "peer_value": 2,
    }
