"""CLI wiring tests for `lab pipeline answer`.

The researcher→verifier body lives in `lab.bodies.research_pipeline`; here we pin
the CLI wiring: it prints the answer + citations + notes to stdout on success,
and exits 1 (with the failing stage) when the pipeline did not complete. The body
`answer()` is patched at its resolution name so no model is loaded.
"""

from __future__ import annotations

from unittest.mock import patch

from typer.testing import CliRunner

from lab.bodies.research_pipeline import PipelineAnswer
from lab.cli import app
from lab.cli.pipeline import pipeline_app

runner = CliRunner()

# `pipeline` has a single command (`answer`), so Typer collapses it when the
# sub-app is invoked directly. Real invocations go through the assembled root
# `app` (also exercising the `name="pipeline"` mount); --help stays on the sub-app.


def test_help_shows_model_flags() -> None:
    from typer.main import get_command

    cmd = get_command(pipeline_app)
    opts = {o for prm in cmd.params for o in prm.opts}
    for sub in getattr(cmd, "commands", {}).values():
        opts.update(o for prm in sub.params for o in prm.opts)
    assert "--researcher-model" in opts
    assert "--verifier-model" in opts


def test_answer_prints_answer_citations_notes() -> None:
    out = PipelineAnswer(
        answer="Paris is the capital of France.",
        citations=["https://example.org/france"],
        researcher_output={"answer": "..."},
        verifier_output={"verified_answer": "..."},
        pipeline_ok=True,
        verified=True,
        notes=["verifier ran clean"],
    )
    with patch("lab.bodies.research_pipeline.answer", return_value=out) as ans:
        result = runner.invoke(app, ["pipeline", "answer", "What is the capital of France?"])
    assert result.exit_code == 0, result.output
    ans.assert_called_once()
    assert "Paris is the capital of France." in result.output
    assert "https://example.org/france" in result.output
    assert "verifier ran clean" in result.output


def test_answer_pipeline_failure_exits_1() -> None:
    out = PipelineAnswer(
        answer="",
        citations=[],
        researcher_output={},
        verifier_output=None,
        pipeline_ok=False,
        error="model timeout",
        error_stage="researcher",
    )
    with patch("lab.bodies.research_pipeline.answer", return_value=out):
        result = runner.invoke(app, ["pipeline", "answer", "anything"])
    assert result.exit_code == 1
    assert "researcher" in result.output
    assert "model timeout" in result.output
