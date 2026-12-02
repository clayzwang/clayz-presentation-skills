import json

import pytest

from scripts.verify_iteration_upgrade import file_ref, tree, verify_upgrade


def test_both_upgraded_packages_must_match_the_immediate_predecessor(tmp_path):
    baseline = {}
    revised = {}
    next_round = {}
    for side, target in (("baseline", baseline), ("optimized", revised), ("next", next_round)):
        for component in ("skill", "knowledge-pack"):
            root = tmp_path / side / component
            root.mkdir(parents=True)
            text = f"{component} {'original' if side == 'baseline' else 'updated'}"
            (root / "method.md").write_text(text, encoding="utf-8")
            target[component] = {"root": str(root), "files": tree(root)}
    validation = tmp_path / "synthetic-validation.log"
    validation.write_text("Synthetic fixture for package identity", encoding="utf-8")
    record = tmp_path / "upgrade.json"
    record.write_text(json.dumps({
        "schema": "recursive-iteration-upgrade/1.0",
        "status": "locally-validated-development-source",
        "source_round": 1,
        "baseline": baseline,
        "optimized": revised,
        "changes": {"skill": ["method.md"], "knowledge-pack": ["method.md"]},
        "validation_evidence": {"fixture": file_ref(validation)},
    }), encoding="utf-8")
    skill, knowledge = (next_round[key]["root"] for key in ("skill", "knowledge-pack"))
    assert verify_upgrade(record, 1, skill, knowledge)["inherited_bytes_checked"]
    (tmp_path / "next" / "knowledge-pack" / "method.md").write_text("knowledge-pack original", encoding="utf-8")
    with pytest.raises(ValueError, match="did not inherit optimized knowledge-pack"):
        verify_upgrade(record, 1, skill, knowledge)
    with pytest.raises(ValueError, match="immediate preceding company"):
        verify_upgrade(record, 2, skill, knowledge)
