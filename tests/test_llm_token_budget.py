import json
from pathlib import Path

from llm_token_budget.cli import main
from llm_token_budget.estimator import estimate_budget, estimate_tokens

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "prompts"


def test_estimate_tokens_basic():
    assert estimate_tokens("") == 0
    assert estimate_tokens("hello world") >= 2
    longer = estimate_tokens("Cloud billing anomaly detection for BigQuery exports.")
    assert longer > estimate_tokens("hello world")


def test_estimate_budget_directory():
    report = estimate_budget(
        targets=[EXAMPLES],
        model="claude-sonnet-5-6",
        calls_per_month=10000,
        output_tokens_per_call=200,
    )
    assert len(report.files) == 2
    assert report.total_input_tokens_per_call > 0
    assert report.monthly_total_usd > 0
    assert report.passed is True


def test_budget_gate_pass_and_fail():
    assert main(["estimate", str(EXAMPLES), "--model", "gemini-3.8-flash", "--calls-per-month", "1000", "--max-monthly-usd", "50"]) == 0
    assert main(["estimate", str(EXAMPLES), "--model", "claude-opus-5-6", "--calls-per-month", "1000000", "--max-monthly-usd", "1"]) == 1


def test_custom_pricing_override(tmp_path):
    pricing = tmp_path / "custom.json"
    pricing.write_text(
        json.dumps({
            "currency": "USD",
            "models": {
                "my-model": {"provider": "Custom", "input_per_1m": 1.0, "output_per_1m": 2.0}
            },
        }),
        encoding="utf-8",
    )
    report = estimate_budget(
        targets=[EXAMPLES / "support_triage.txt"],
        model="my-model",
        calls_per_month=1_000_000,
        output_tokens_per_call=100,
        pricing_path=pricing,
    )
    assert report.provider == "Custom"
    assert report.monthly_output_usd == 200.0
    assert main(["models", "--pricing", str(pricing)]) == 0
