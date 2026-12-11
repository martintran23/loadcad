import json
from pathlib import Path

from loadcad.jobs.store import prepare_job, result_record, write_json
from loadcad.postprocess.summary import summary_text


def test_summary_copies_a_stored_safety_factor(tmp_path: Path):
    paths = prepare_job(tmp_path)
    write_json(
        paths["results"] / "results.json",
        result_record(
            decision_metric="max_nodal_von_mises",
            estimated_safety_factor=10.665976946254995,
            max_nodal_von_mises_mpa=25.876673219034874,
        ),
    )
    text = summary_text(tmp_path)
    assert "Decision metric: max_nodal_von_mises" in text
    assert "Safety factor: 10.665976946254995" in text
    assert "Stored nodal peak, MPa: 25.876673219034874" in text
    assert "STL coordinate unit is not recorded in this job." in text


def test_summary_refuses_a_destination_outside_the_job(tmp_path: Path):
    from loadcad.postprocess.summary import write_results_summary

    paths = prepare_job(tmp_path / "job")
    write_json(paths["results"] / "results.json", result_record(max_nodal_von_mises_mpa=1.0))
    outside = tmp_path / "outside.txt"
    try:
        write_results_summary(paths["root"], outside)
    except ValueError as exc:
        assert "outside" in str(exc)
    else:
        raise AssertionError("expected ValueError")
    assert not outside.exists()
    assert json.loads((paths["results"] / "results.json").read_text(encoding="utf-8"))
