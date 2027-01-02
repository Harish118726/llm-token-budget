import json

from llm_token_budget.cli import main
from llm_token_budget.estimator import compute_call_cost, load_pricing
from llm_token_budget.reporting import format_github_annotations
from llm_token_budget.usage import analyze_usage, iter_usage_records


def _log(tmp_path, row):
    path = tmp_path / "u.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return path


def test_model_ids_are_never_guessed(tmp_path):
    rec = next(iter_usage_records(_log(tmp_path, {"model": "gpt-6-luna-2026-10-01"})))
    assert rec.model == "gpt-6-luna"
    rec = next(iter_usage_records(_log(tmp_path, {"model": "gpt-6-luna-pro"})))
    assert rec.unknown_model


def test_empty_directory_exits_2(tmp_path):
    assert main(["estimate", str(tmp_path), "--model", "gpt-6-luna"]) == 2


def test_long_context_applies_per_request():
    meta = load_pricing()["models"]["claude-haiku-5-5"]
    low = compute_call_cost(meta, 100_000, 0)[0]
    high = compute_call_cost(meta, 100_001, 0)[0]
    assert high > low * 4


def test_anthropic_cache_tokens_are_added_to_input(tmp_path):
    usage = {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 1}
    res = analyze_usage(_log(tmp_path, {"model": "claude-sonnet-5-6", "usage": usage}))
    assert res["total_input_tokens"] == 100


def test_openai_reasoning_is_not_double_counted(tmp_path):
    usage = {"prompt_tokens": 1, "completion_tokens": 100,
             "completion_tokens_details": {"reasoning_tokens": 40}}
    res = analyze_usage(_log(tmp_path, {"model": "gpt-6-luna", "usage": usage}))
    assert (res["total_output_tokens"], res["total_reasoning_tokens"]) == (60, 40)


def test_forecast_gate_rejects_unpriced_rows(tmp_path):
    log = _log(tmp_path, {"date": "2027-01-01", "model": "mystery", "input_tokens": 5})
    assert main(["forecast", str(log), "--budget-usd", "100"]) == 2


def test_negative_cost_is_rejected(tmp_path):
    log = _log(tmp_path, {"model": "gpt-6-luna", "cost_usd": -5})
    assert main(["analyze", str(log)]) == 2


def test_github_annotations_cannot_inject_commands():
    anomaly = {"severity": "HIGH", "rule": "r", "date": "d", "model": "m\n::set-env x::y",
               "feature": "f", "actual_usd": 1, "baseline_usd": 0, "delta_usd": 1}
    assert len(format_github_annotations({"anomalies": [anomaly]}).splitlines()) == 1
