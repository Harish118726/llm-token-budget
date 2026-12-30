import contextlib
import io
import json
from pathlib import Path

from llm_token_budget.cli import main
from llm_token_budget.estimator import collect_files, estimate_budget, estimate_tokens

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "prompts"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(a) for a in args])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def catalog(tmp_path, **model):
    path = tmp_path / "custom.json"
    model = model or {"provider": "Custom", "input_per_1m": 1.0, "output_per_1m": 2.0}
    path.write_text(json.dumps({"models": {"m": model}}), encoding="utf-8")
    return path


def test_token_estimate():
    assert estimate_tokens("") == 0
    assert estimate_tokens("hello world") == 4
    assert estimate_tokens("Cloud billing anomaly detection.") > 4


def test_directory_scan_filters_recurses_and_dedupes(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.md").write_text("a", encoding="utf-8")
    (tmp_path / "sub" / "b.YAML").write_text("b", encoding="utf-8")
    (tmp_path / "skip.py").write_text("c", encoding="utf-8")
    files = collect_files([tmp_path, tmp_path / "a.md"])
    assert sorted(f.name for f in files) == ["a.md", "b.YAML"]


def test_budget_exit_codes():
    base = ["estimate", EXAMPLES, "--model", "claude-sonnet-5-6", "--calls-per-month", "1000"]
    assert run(*base, "--max-monthly-usd", "50")[0] == 0
    assert run(*base, "--max-monthly-usd", "0.01")[0] == 1


def test_custom_pricing_and_json_output(tmp_path):
    code, out, _ = run(
        "estimate", EXAMPLES, "--model", "m", "--pricing", catalog(tmp_path),
        "--calls-per-month", "1000000", "--output-tokens", "100", "--format", "json",
    )
    report = json.loads(out)
    assert code == 0
    assert report["monthly_output_usd"] == 200.0
    assert report["passed"] is True


def test_long_context_tier(tmp_path):
    tier = {"above_input_tokens": 10, "input_per_1m": 5.0, "output_per_1m": 9.0}
    path = catalog(tmp_path, input_per_1m=1.0, output_per_1m=2.0, long_context=tier)
    assert estimate_budget([EXAMPLES], "m", pricing_path=path).input_per_1m == 5.0


def test_models_lists_bundled_catalog():
    code, out, _ = run("models")
    assert code == 0
    assert "gemini-3.8-flash" in out


def test_errors_exit_2(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    bad = [
        ["estimate", EXAMPLES, "--model", "nope"],
        ["estimate", tmp_path / "missing", "--model", "gpt-6-luna"],
        ["estimate", empty, "--model", "gpt-6-luna"],
        ["estimate", EXAMPLES, "--model", "gpt-6-luna", "--calls-per-month", "-1"],
        ["estimate", EXAMPLES, "--model", "gpt-6-luna", "--output-tokens", "-1"],
        ["estimate", EXAMPLES, "--model", "gpt-6-luna", "--max-monthly-usd", "nan"],
        ["models", "--pricing", catalog(tmp_path, input_per_1m=-1, output_per_1m=1)],
    ]
    for args in bad:
        code, _, err = run(*args)
        assert code == 2, args
        assert "error" in err
