"""CI/CD formatters (GitHub annotations, SARIF v2.1.0, Slack, Discord) and tier init presets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from llm_token_budget import __version__


TIER_PRESETS: dict[str, dict[str, Any]] = {
    "individual": {
        "tier": "individual",
        "model": "gemini-3.8-flash",
        "calls_per_month": 5000,
        "output_tokens": 300,
        "max_monthly_usd": 25.0,
        "required_tags": ["feature"],
    },
    "smb": {
        "tier": "smb",
        "model": "claude-sonnet-5-6",
        "calls_per_month": 100000,
        "output_tokens": 400,
        "max_monthly_usd": 500.0,
        "required_tags": ["team", "feature"],
    },
    "enterprise": {
        "tier": "enterprise",
        "model": "claude-sonnet-5-6",
        "calls_per_month": 1000000,
        "output_tokens": 500,
        "max_monthly_usd": 5000.0,
        "required_tags": ["team", "feature", "env"],
        "fail_on": "high",
    },
}


def init_config(tier: str = "smb", output_path: str | Path = ".llm-token-budget.json") -> Path:
    """Write a starter .llm-token-budget.json preset for the selected tier."""
    key = tier.lower()
    if key not in TIER_PRESETS:
        raise ValueError(f"Unknown tier '{tier}'. Choose: individual, smb, enterprise.")
    out = Path(output_path)
    out.write_text(json.dumps(TIER_PRESETS[key], indent=2) + "\n", encoding="utf-8")
    return out


def load_auto_config(start_dir: str | Path | None = None) -> dict[str, Any]:
    """Load .llm-token-budget.json from the working directory if present."""
    p = (Path(start_dir) if start_dir else Path.cwd()) / ".llm-token-budget.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _gh_escape(text: Any, prop: bool = False) -> str:
    """Stop log values from injecting GitHub workflow commands."""
    out = str(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return out.replace(":", "%3A").replace(",", "%2C") if prop else out


def format_github_annotations(report: dict[str, Any]) -> str:
    lines: list[str] = []
    path = report.get("path", "usage.jsonl")
    for a in report.get("anomalies", []):
        lvl = "error" if a["severity"] in {"CRITICAL", "HIGH"} else "warning"
        lines.append(
            f"::{lvl} file={_gh_escape(path, True)},title={a['rule']} ({a['severity']})::"
            + _gh_escape(
                f"[{a['date']}] {a['model']} / {a['feature']} actual=${a['actual_usd']:.2f} "
                f"base=${a['baseline_usd']:.2f} delta=+${a['delta_usd']:.2f}"
            )
        )
    return "\n".join(lines)


def anomalies_to_sarif(report: dict[str, Any]) -> dict[str, Any]:
    """Convert anomaly report to spec-compliant SARIF v2.1.0."""
    rules_map: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    uri = str(report.get("path", "usage.jsonl"))

    for a in report.get("anomalies", []):
        rid = str(a["rule"])
        lvl = "error" if a["severity"] in {"CRITICAL", "HIGH"} else "warning"
        if rid not in rules_map:
            rules_map[rid] = {
                "id": rid,
                "shortDescription": {"text": rid.replace("_", " ").title()},
                "defaultConfiguration": {"level": lvl},
            }
        results.append({
            "ruleId": rid,
            "level": lvl,
            "message": {
                "text": (
                    f"[{a['severity']}] {a['date']} {a['model']} / {a['feature']}: "
                    f"actual=${a['actual_usd']:.2f} base=${a['baseline_usd']:.2f} delta=+${a['delta_usd']:.2f}"
                )
            },
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": 1},
                }
            }],
        })

    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": "llm-token-budget",
                    "version": __version__,
                    "informationUri": "https://github.com/Harish118726/llm-token-budget",
                    "rules": list(rules_map.values()),
                }
            },
            "results": results,
        }],
    }


def format_slack_payload(report: dict[str, Any]) -> dict[str, Any]:
    anoms = report.get("anomalies", [])
    tot = sum(a["delta_usd"] for a in anoms)
    blocks: list[dict[str, Any]] = [{
        "type": "header",
        "text": {"type": "plain_text", "text": f"LLM Token Budget Alert ({len(anoms)} anomalies)"},
    }, {
        "type": "section",
        "text": {"type": "mrkdwn", "text": f"*Target date:* `{report.get('target_date', '-')}` | *Total delta:* `${tot:,.2f}`"},
    }]
    for a in anoms[:5]:
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*{a['severity']}* `{a['model']}` / `{a['feature']}` — actual `${a['actual_usd']:.2f}` (+`${a['delta_usd']:.2f}`)",
            },
        })
    return {"blocks": blocks}


def format_discord_payload(report: dict[str, Any]) -> dict[str, Any]:
    anoms = report.get("anomalies", [])
    tot = sum(a["delta_usd"] for a in anoms)
    color = 15548997 if any(a["severity"] in {"CRITICAL", "HIGH"} for a in anoms) else 5763719
    return {
        "embeds": [{
            "title": "LLM Token Budget Anomaly Digest",
            "color": color,
            "fields": [
                {"name": "Anomalies", "value": str(len(anoms)), "inline": True},
                {"name": "Target Date", "value": str(report.get("target_date", "-")), "inline": True},
                {"name": "Delta USD", "value": f"${tot:,.2f}", "inline": True},
            ],
        }]
    }
