"""Comprehensive QA, security, and edge-case tests for llm-token-budget v0.2.0."""

import json
import re
from datetime import date
from pathlib import Path

from llm_token_budget.cli import main
from llm_token_budget.dashboard import build_dashboard_html
from llm_token_budget.estimator import (
    compare_models,
    estimate_budget,
    sanitize_cell,
    validate_pricing_freshness,
)
from llm_token_budget.reporting import (
    anomalies_to_sarif,
    format_discord_payload,
    format_github_annotations,
    format_slack_payload,
)
from llm_token_budget.usage import (
    analyze_usage,
    detect_usage_anomalies,
    diff_usage,
    forecast_usage,
)

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "examples" / "prompts"
USAGE = ROOT / "examples" / "sample_usage_45d.jsonl"
POLICY = ROOT / "examples" / "sample_policy.json"


def test_cached_reasoning_batch_math():
    base = estimate_budget([PROMPTS], model="claude-sonnet-5-6", calls_per_month=10000, output_tokens_per_call=300)
    cached = estimate_budget([PROMPTS], model="claude-sonnet-5-6", calls_per_month=10000, output_tokens_per_call=300, cached_ratio=0.5)
    batch = estimate_budget([PROMPTS], model="claude-sonnet-5-6", calls_per_month=10000, output_tokens_per_call=300, batch_mode=True)
    reas = estimate_budget([PROMPTS], model="claude-sonnet-5-6", calls_per_month=10000, output_tokens_per_call=300, reasoning_tokens_per_call=200)
    assert cached.monthly_input_usd < base.monthly_input_usd
    assert abs(batch.monthly_total_usd - base.monthly_total_usd * 0.5) < 0.01
    assert reas.monthly_reasoning_usd > 0 and reas.monthly_total_usd > base.monthly_total_usd


def test_compare_models_sorted_and_savings():
    rows = compare_models([PROMPTS], calls_per_month=50000, output_tokens_per_call=300, baseline_model="claude-opus-5-6")
    assert len(rows) >= 5
    costs = [r["monthly_usd"] for r in rows]
    assert costs == sorted(costs)
    assert rows[0]["savings_vs_baseline_usd"] > 0


def test_pricing_freshness_validator(tmp_path):
    ok = validate_pricing_freshness(today=date(2026, 12, 31))
    assert ok["ok"] is True
    stale_p = tmp_path / "stale.json"
    stale_p.write_text(
        json.dumps({"models": {"m": {"provider": "X", "input_per_1m": 1, "output_per_1m": 2, "updated_at": "2020-01-01"}}}),
        encoding="utf-8",
    )
    bad = validate_pricing_freshness(stale_p, max_age_days=90, today=date(2026, 12, 31))
    assert bad["ok"] is False and len(bad["stale_models"]) == 1


def test_analyze_forecast_diff_and_anomalies():
    ana = analyze_usage(USAGE)
    assert ana["rows"] == 136
    assert ana["cache_hit_pct"] > 0
    assert ana["untagged_spend_usd"] > 0
    fc = forecast_usage(USAGE, budget_usd=100.0)
    assert fc["within_budget"] is False
    df = diff_usage(USAGE, USAGE)
    assert df["net_delta_usd"] == 0.0
    rep = detect_usage_anomalies(USAGE, policy_path=POLICY)
    assert rep["anomaly_count"] >= 2
    assert any(a["rule"] == "new_model_adoption" for a in rep["anomalies"])


def test_csv_parsing_and_edge_cases(tmp_path):
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    assert analyze_usage(empty)["rows"] == 0

    csv_f = tmp_path / "usage.csv"
    csv_f.write_text(
        "date,provider,model,input_tokens,output_tokens,team,feature,env\n"
        "2026-12-01,OpenAI,gpt-6-luna,1000000,500000,core,chat,prod\n"
        "2026-12-02,Custom,unknown-xyz,1000,500,core,chat,prod\n",
        encoding="utf-8",
    )
    res = analyze_usage(csv_f)
    assert res["rows"] == 2
    assert res["unknown_model_rows"] == 1
    assert res["total_cost_usd"] > 0


def test_formatters_sarif_github_slack_discord():
    rep = detect_usage_anomalies(USAGE)
    gh = format_github_annotations(rep)
    assert "::error" in gh or "::warning" in gh
    sarif = anomalies_to_sarif(rep)
    assert sarif["version"] == "2.1.0"
    rule_ids = {r["id"] for r in sarif["runs"][0]["tool"]["driver"]["rules"]}
    assert all(res["ruleId"] in rule_ids for res in sarif["runs"][0]["results"])
    slack = format_slack_payload(rep)
    discord = format_discord_payload(rep)
    assert "blocks" in slack and len(slack["blocks"]) >= 2
    assert "embeds" in discord and len(discord["embeds"][0]["fields"]) == 3


def test_dashboard_csp_xss_and_size(tmp_path):
    evil = tmp_path / "evil.jsonl"
    evil.write_text(
        json.dumps({
            "date": "2026-12-01",
            "provider": "OpenAI",
            "model": "</script><script>alert(1)</script>",
            "input_tokens": 5000,
            "output_tokens": 1000,
            "team": "=CMD('calc')",
            "feature": "<img src=x onerror=alert(2)>",
            "env": "prod",
        })
        + "\n",
        encoding="utf-8",
    )
    h = build_dashboard_html(evil, budget_usd=50.0)
    assert "Content-Security-Policy" in h
    assert not re.search(r'(src|href)\s*=\s*["\']https?://', h, re.I)
    m = re.search(r'<script id="rawData" type="application/json">(.*?)</script>', h, re.S)
    assert m is not None
    raw = m.group(1)
    assert "</script>" not in raw.lower()
    assert "<img" not in raw.lower()
    assert r"\u003c/script\u003e" in raw
    assert len(h.encode("utf-8")) < 60 * 1024
    assert sanitize_cell("=SUM(A1)") == "'=SUM(A1)"


def test_cli_commands_and_exit_code_2(tmp_path):
    assert main(["estimate", "does-not-exist-xyz", "--model", "gpt-6-luna"]) == 2
    assert main(["init", "--tier", "enterprise", "--output", str(tmp_path / ".llm-token-budget.json")]) == 0
    assert main(["compare", str(PROMPTS), "--calls-per-month", "10000"]) == 0
    assert main(["validate-pricing"]) == 0
    assert main(["anomalies", str(USAGE), "--format", "sarif"]) == 0
    assert main(["anomalies", str(USAGE), "--fail-on", "high"]) == 1
    out_html = tmp_path / "llm.html"
    assert main(["dashboard", str(USAGE), "--output", str(out_html)]) == 0
    assert out_html.exists()
