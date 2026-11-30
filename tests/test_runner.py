from __future__ import annotations

from lookup.config import Config
from lookup.io_input import NameEntry
from lookup.runner import Runner


def test_no_resume_starts_with_empty_checkpoint_state(tmp_path, monkeypatch):
    def mark_zero(_self, _entry, outcome):
        outcome.status = "zero"

    monkeypatch.setattr(Runner, "_process_name", mark_zero)
    runner = Runner(
        Config(name_delay=0),
        run_dir=tmp_path / "run",
        live=False,
        use_cache=False,
        resume=False,
    )

    _, outcomes, _ = runner.run([NameEntry(name="Example Owner")])

    assert outcomes[0].status == "zero"
    assert runner.state["Example Owner"]["status"] == "zero"
