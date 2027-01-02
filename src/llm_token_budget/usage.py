"""Streaming LLM usage log parser, attribution, forecast, diff, and anomaly detection (stdlib only)."""

from __future__ import annotations

import csv
import json
import math
import re
import statistics
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

from llm_token_budget.estimator import compute_call_cost, load_pricing

SEVERITY_ORDER = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}


@dataclass
class UsageRecord:
    date: str
    provider: str
    model: str
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cost_usd: float
    batch: bool
    team: str
    feature: str
    env: str
    unknown_model: bool = False


def _to_int(raw: Any) -> int:
    try:
        return int(float(raw))
    except (TypeError, ValueError, OverflowError):
        return 0


def _to_float(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _norm_date(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).date().isoformat()
    except ValueError:
        try:
            return date.fromisoformat(text[:10]).isoformat()
        except ValueError:
            return ""


_DATE_SUFFIX_RE = re.compile(r"-(\d{8}|\d{4}-\d{2}-\d{2})$")


def _resolve_model(raw_model: str, models: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """Match an exact model ID, or one with a trailing release date. Never guess."""
    m = raw_model.strip()
    for candidate in (m, m.lower(), _DATE_SUFFIX_RE.sub("", m.lower())):
        if candidate in models:
            return candidate, models[candidate]
    return m or "unknown", None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _first(*values: Any) -> int:
    for value in values:
        if value not in (None, ""):
            return max(0, _to_int(value))
    return 0


def _normalize_raw_record(raw: dict[str, Any], models: dict[str, Any]) -> UsageRecord:
    # Supports OpenAI, Anthropic, Gemini, and flat generic schemas.
    usage = _dict(raw.get("usage"))
    u_meta = _dict(raw.get("usageMetadata"))
    tags = _dict(raw.get("tags"))

    raw_model = str(raw.get("model") or raw.get("modelVersion") or raw.get("model_id") or "unknown")
    model_key, meta = _resolve_model(raw_model, models)

    in_details = _dict(usage.get("prompt_tokens_details") or usage.get("input_tokens_details"))
    out_details = _dict(
        usage.get("completion_tokens_details") or usage.get("output_tokens_details")
    )
    in_tok = _first(
        raw.get("input_tokens"), raw.get("prompt_tokens"), usage.get("input_tokens"),
        usage.get("prompt_tokens"), u_meta.get("promptTokenCount"),
    )
    cached_tok = _first(
        raw.get("cached_input_tokens"), raw.get("cache_read_input_tokens"),
        usage.get("cache_read_input_tokens"), in_details.get("cached_tokens"),
        u_meta.get("cachedContentTokenCount"),
    )
    write_tok = _first(
        raw.get("cache_write_tokens"), usage.get("cache_creation_input_tokens"),
        in_details.get("cache_write_tokens"),
    )
    # Anthropic reports cache reads and writes outside input_tokens.
    if "cache_read_input_tokens" in usage or "cache_creation_input_tokens" in usage:
        in_tok += cached_tok + write_tok
    out_tok = _first(
        raw.get("output_tokens"), raw.get("completion_tokens"), usage.get("output_tokens"),
        usage.get("completion_tokens"), u_meta.get("candidatesTokenCount"),
    )
    reas_tok = _first(
        raw.get("reasoning_tokens"), raw.get("thinking_tokens"),
        u_meta.get("thoughtsTokenCount"),
    )
    # OpenAI includes reasoning tokens in its output count, so split them out.
    inner = _first(out_details.get("reasoning_tokens"))
    if inner and not reas_tok:
        reas_tok = min(inner, out_tok)
        out_tok -= reas_tok

    batch_raw = raw.get("batch", False)
    batch = str(batch_raw).strip().lower() in {"true", "1", "yes"} if isinstance(batch_raw, str) else bool(batch_raw)

    explicit_cost = _to_float(raw.get("cost_usd"))
    if explicit_cost is not None:
        if not math.isfinite(explicit_cost) or explicit_cost < 0:
            raise ValueError(f"cost_usd must be finite and non-negative, got {explicit_cost}.")
        cost = explicit_cost
    elif meta is not None:
        i_usd, o_usd, r_usd = compute_call_cost(
            meta=meta,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cached_input_tokens=cached_tok,
            reasoning_tokens=reas_tok,
            batch_mode=batch,
            cache_write_tokens=write_tok,
            # Aggregated rows must not trigger per-request long-prompt pricing.
            single_request=bool(raw.get("request_id")),
        )
        cost = i_usd + o_usd + r_usd
    else:
        cost = 0.0

    prov = str(raw.get("provider") or (meta.get("provider") if meta else "") or "Unknown").strip()
    dt = _norm_date(raw.get("date") or raw.get("timestamp") or raw.get("created_at") or "")
    team = str(raw.get("team") or tags.get("team") or "").strip()
    feature = str(raw.get("feature") or tags.get("feature") or "").strip()
    env = str(raw.get("env") or tags.get("env") or "").strip()

    return UsageRecord(
        date=dt,
        provider=prov,
        model=model_key,
        input_tokens=max(0, in_tok),
        cached_input_tokens=max(0, cached_tok),
        output_tokens=max(0, out_tok),
        reasoning_tokens=max(0, reas_tok),
        cost_usd=cost,
        batch=batch,
        team=team,
        feature=feature,
        env=env,
        unknown_model=meta is None and explicit_cost is None,
    )


def iter_usage_records(
    path: str | Path,
    pricing_path: str | Path | None = None,
) -> Iterator[UsageRecord]:
    """Stream JSONL or CSV LLM usage logs row-by-row with O(1) memory."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Usage log not found: {p}")
    catalog = load_pricing(pricing_path)
    models = catalog["models"]
    suffix = p.suffix.lower()

    if suffix == ".csv":
        with p.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                if not row:
                    continue
                yield _normalize_raw_record(row, models)
    else:
        with p.open("r", encoding="utf-8", errors="replace") as fh:
            for line_no, line in enumerate(fh, start=1):
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Malformed JSONL at line {line_no}: {exc.msg}") from exc
                if not isinstance(obj, dict):
                    raise ValueError(f"Expected JSON object at line {line_no}.")
                yield _normalize_raw_record(obj, models)


def analyze_usage(
    path: str | Path,
    group_by: tuple[str, ...] = ("team", "feature", "model"),
    pricing_path: str | Path | None = None,
    required_tags: tuple[str, ...] = ("team", "feature", "env"),
) -> dict[str, Any]:
    """Single-pass streaming attribution, untagged spend, and token summary."""
    rows = 0
    unknown_models = 0
    total_cost = 0.0
    total_in = 0
    total_cached = 0
    total_out = 0
    total_reason = 0
    untagged_spend = 0.0
    groups: dict[str, dict[str, float]] = {}
    daily: dict[str, float] = {}
    daily_tokens: dict[str, int] = {}
    tag_present = {t: 0 for t in required_tags}

    for rec in iter_usage_records(path, pricing_path=pricing_path):
        rows += 1
        if rec.unknown_model:
            unknown_models += 1
        total_cost += rec.cost_usd
        total_in += rec.input_tokens
        total_cached += rec.cached_input_tokens
        total_out += rec.output_tokens
        total_reason += rec.reasoning_tokens

        if rec.date:
            daily[rec.date] = daily.get(rec.date, 0.0) + rec.cost_usd
            daily_tokens[rec.date] = daily_tokens.get(rec.date, 0) + rec.input_tokens + rec.output_tokens + rec.reasoning_tokens

        all_ok = True
        for t in required_tags:
            val = getattr(rec, t, "")
            if val:
                tag_present[t] += 1
            else:
                all_ok = False
        if not all_ok and rec.cost_usd > 0:
            untagged_spend += rec.cost_usd

        for dim in group_by:
            gmap = groups.setdefault(dim, {})
            key = getattr(rec, dim, "") or "untagged"
            gmap[key] = gmap.get(key, 0.0) + rec.cost_usd

    sorted_groups = {
        dim: {k: round(v, 4) for k, v in sorted(gmap.items(), key=lambda x: x[1], reverse=True)}
        for dim, gmap in groups.items()
    }
    coverage = {
        t: round((tag_present[t] / rows * 100.0) if rows > 0 else 0.0, 1)
        for t in required_tags
    }
    return {
        "path": str(path),
        "rows": rows,
        "unknown_model_rows": unknown_models,
        "total_cost_usd": round(total_cost, 4),
        "total_input_tokens": total_in,
        "total_cached_tokens": total_cached,
        "total_output_tokens": total_out,
        "total_reasoning_tokens": total_reason,
        "cache_hit_pct": round((total_cached / total_in * 100.0) if total_in > 0 else 0.0, 1),
        "untagged_spend_usd": round(untagged_spend, 4),
        "tag_coverage_pct": coverage,
        "observed_days": len(daily),
        "daily_cost": {d: round(v, 4) for d, v in sorted(daily.items())},
        "daily_tokens": {d: v for d, v in sorted(daily_tokens.items())},
        "groups": sorted_groups,
    }


def forecast_usage(
    path: str | Path,
    budget_usd: float | None = None,
    days_in_month: int = 30,
    pricing_path: str | Path | None = None,
) -> dict[str, Any]:
    """Compute monthly run-rate projection from historical usage logs."""
    summary = analyze_usage(path, group_by=("provider",), pricing_path=pricing_path)
    days = summary["observed_days"]
    avg = (summary["total_cost_usd"] / days) if days > 0 else 0.0
    projected = avg * days_in_month
    within = True if budget_usd is None else projected <= budget_usd
    return {
        "path": str(path),
        "observed_days": days,
        "unknown_model_rows": summary["unknown_model_rows"],
        "daily_avg_usd": round(avg, 4),
        "projected_monthly_usd": round(projected, 4),
        "budget_usd": budget_usd,
        "within_budget": within,
    }


def diff_usage(
    baseline_path: str | Path,
    current_path: str | Path,
    min_delta_usd: float = 0.0,
    pricing_path: str | Path | None = None,
) -> dict[str, Any]:
    """Compare two usage logs by model and team."""
    b = analyze_usage(baseline_path, group_by=("model",), pricing_path=pricing_path)
    c = analyze_usage(current_path, group_by=("model",), pricing_path=pricing_path)
    b_mod = b["groups"].get("model", {})
    c_mod = c["groups"].get("model", {})
    items = []
    for model in sorted(set(b_mod) | set(c_mod)):
        bv = b_mod.get(model, 0.0)
        cv = c_mod.get(model, 0.0)
        delta = round(cv - bv, 4)
        if abs(delta) >= min_delta_usd:
            pct = round((delta / bv * 100.0), 1) if bv > 0 else None
            items.append({"model": model, "baseline_usd": bv, "current_usd": cv, "delta_usd": delta, "pct_change": pct})
    items.sort(key=lambda x: abs(x["delta_usd"]), reverse=True)
    return {
        "baseline_total_usd": b["total_cost_usd"],
        "current_total_usd": c["total_cost_usd"],
        "net_delta_usd": round(c["total_cost_usd"] - b["total_cost_usd"], 4),
        "models": items,
    }


def detect_usage_anomalies(
    path: str | Path,
    policy_path: str | Path | None = None,
    pricing_path: str | Path | None = None,
    min_delta_usd: float = 10.0,
    z_threshold: float = 3.0,
) -> dict[str, Any]:
    """Detect daily spend spikes (Median/MAD), prompt bloat, and new expensive model adoption."""
    suppressed_models: set[str] = set()
    suppressed_features: set[str] = set()
    if policy_path:
        pol = json.loads(Path(policy_path).read_text(encoding="utf-8"))
        suppressed_models = {str(x).lower() for x in pol.get("suppress_models", [])}
        suppressed_features = {str(x).lower() for x in pol.get("suppress_features", [])}

    unknown_rows = 0
    by_key_date: dict[tuple[str, str], dict[str, float]] = {}
    for rec in iter_usage_records(path, pricing_path=pricing_path):
        unknown_rows += rec.unknown_model
        if not rec.date:
            continue
        k = (rec.model, rec.feature or "default")
        dmap = by_key_date.setdefault(k, {})
        dmap[rec.date] = dmap.get(rec.date, 0.0) + rec.cost_usd

    all_dates = sorted({d for dm in by_key_date.values() for d in dm})
    target_date = all_dates[-1] if all_dates else ""
    anomalies: list[dict[str, Any]] = []
    suppressed = 0

    for (model, feature), dmap in sorted(by_key_date.items()):
        if not target_date or target_date not in dmap:
            continue
        if model.lower() in suppressed_models or feature.lower() in suppressed_features:
            suppressed += 1
            continue
        actual = dmap[target_date]
        history = [v for d, v in sorted(dmap.items()) if d < target_date]
        if len(history) < 3:
            if actual >= min_delta_usd:
                anomalies.append({
                    "date": target_date,
                    "model": model,
                    "feature": feature,
                    "rule": "new_model_adoption",
                    "severity": "HIGH" if actual >= min_delta_usd * 5 else "MEDIUM",
                    "actual_usd": round(actual, 2),
                    "baseline_usd": 0.0,
                    "delta_usd": round(actual, 2),
                    "score": 0.0,
                })
            continue
        med = statistics.median(history)
        mad = statistics.median([abs(x - med) for x in history]) or 0.0
        delta = actual - med
        score = (0.6745 * delta / mad) if mad > 0 else (10.0 if delta > 0 else 0.0)
        if delta >= min_delta_usd and score >= z_threshold:
            sev = "CRITICAL" if delta >= min_delta_usd * 10 else ("HIGH" if delta >= min_delta_usd * 3 else "MEDIUM")
            anomalies.append({
                "date": target_date,
                "model": model,
                "feature": feature,
                "rule": "mad_spend_spike",
                "severity": sev,
                "actual_usd": round(actual, 2),
                "baseline_usd": round(med, 2),
                "delta_usd": round(delta, 2),
                "score": round(score, 2),
            })

    anomalies.sort(key=lambda a: a["delta_usd"], reverse=True)
    return {
        "path": str(path),
        "target_date": target_date,
        "anomaly_count": len(anomalies),
        "suppressed_count": suppressed,
        "unknown_model_rows": unknown_rows,
        "anomalies": anomalies,
    }


def exceeds_fail_on(report: dict[str, Any], fail_on: str | None) -> bool:
    if not fail_on:
        return False
    limit = SEVERITY_ORDER.get(fail_on.upper(), 99)
    return any(SEVERITY_ORDER.get(a["severity"], 0) >= limit for a in report.get("anomalies", []))
