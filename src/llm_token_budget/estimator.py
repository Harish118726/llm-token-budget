"""Deterministic offline token estimation, pricing validation, and cost modeling."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

DEFAULT_EXTENSIONS = {".md", ".txt", ".prompt", ".yaml", ".yml", ".json"}
TOKEN_CHUNK_RE = re.compile(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]")
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection prefixes in exported text cells."""
    text = str(value if value is not None else "")
    if text.startswith(FORMULA_PREFIXES):
        return "'" + text
    return text


@dataclass
class FileEstimate:
    path: str
    chars: int
    estimated_input_tokens: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "chars": self.chars,
            "estimated_input_tokens": self.estimated_input_tokens,
        }


@dataclass
class BudgetReport:
    model: str
    provider: str
    calls_per_month: int
    output_tokens_per_call: int
    input_per_1m: float
    output_per_1m: float
    total_input_tokens_per_call: int
    monthly_input_usd: float
    monthly_output_usd: float
    monthly_total_usd: float
    max_monthly_usd: float | None = None
    cached_ratio: float = 0.0
    reasoning_tokens_per_call: int = 0
    batch_mode: bool = False
    monthly_reasoning_usd: float = 0.0
    context_window: int | None = None
    files: list[FileEstimate] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        if self.max_monthly_usd is None:
            return True
        return self.monthly_total_usd <= self.max_monthly_usd

    @property
    def context_exceeded(self) -> bool:
        if self.context_window is None or self.context_window <= 0:
            return False
        return (self.total_input_tokens_per_call + self.output_tokens_per_call + self.reasoning_tokens_per_call) > self.context_window

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "provider": self.provider,
            "calls_per_month": self.calls_per_month,
            "output_tokens_per_call": self.output_tokens_per_call,
            "reasoning_tokens_per_call": self.reasoning_tokens_per_call,
            "cached_ratio": self.cached_ratio,
            "batch_mode": self.batch_mode,
            "input_per_1m": self.input_per_1m,
            "output_per_1m": self.output_per_1m,
            "total_input_tokens_per_call": self.total_input_tokens_per_call,
            "monthly_input_usd": self.monthly_input_usd,
            "monthly_output_usd": self.monthly_output_usd,
            "monthly_reasoning_usd": self.monthly_reasoning_usd,
            "monthly_total_usd": self.monthly_total_usd,
            "max_monthly_usd": self.max_monthly_usd,
            "context_window": self.context_window,
            "context_exceeded": self.context_exceeded,
            "passed": self.passed,
            "files": [f.to_dict() for f in self.files],
        }


def _validate_rate(value: Any, label: str) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid numeric rate for {label}: {value!r}") from exc
    if not math.isfinite(num) or num < 0:
        raise ValueError(f"Rate for {label} must be finite and non-negative, got {num}.")
    return num


def load_pricing(custom_path: str | Path | None = None) -> dict[str, Any]:
    """Load and validate model pricing catalog from bundled pricing.json or a custom path."""
    path = Path(custom_path) if custom_path else Path(__file__).with_name("pricing.json")
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or "models" not in data or not isinstance(data["models"], dict):
        raise ValueError("Pricing catalog must contain a top-level 'models' object.")
    for model_id, meta in data["models"].items():
        if not isinstance(meta, dict):
            raise ValueError(f"Model entry '{model_id}' must be an object.")
        if "input_per_1m" not in meta or "output_per_1m" not in meta:
            raise ValueError(f"Model '{model_id}' must define input_per_1m and output_per_1m.")
        _validate_rate(meta["input_per_1m"], f"{model_id}.input_per_1m")
        _validate_rate(meta["output_per_1m"], f"{model_id}.output_per_1m")
        if "cached_input_per_1m" in meta:
            _validate_rate(meta["cached_input_per_1m"], f"{model_id}.cached_input_per_1m")
        if "reasoning_per_1m" in meta:
            _validate_rate(meta["reasoning_per_1m"], f"{model_id}.reasoning_per_1m")
        if "cache_write_per_1m" in meta:
            _validate_rate(meta["cache_write_per_1m"], f"{model_id}.cache_write_per_1m")
        if "long_context" in meta:
            tier = meta["long_context"]
            if not isinstance(tier, dict):
                raise ValueError(f"long_context for '{model_id}' must be an object.")
            for key in ("above_input_tokens", "input_per_1m", "output_per_1m"):
                _validate_rate(tier.get(key), f"{model_id}.long_context.{key}")
            for key in ("cached_input_per_1m", "cache_write_per_1m"):
                if key in tier:
                    _validate_rate(tier[key], f"{model_id}.long_context.{key}")
        if "batch_discount_pct" in meta:
            disc = _validate_rate(meta["batch_discount_pct"], f"{model_id}.batch_discount_pct")
            if disc > 100.0:
                raise ValueError(f"batch_discount_pct for '{model_id}' must be <= 100.")
    return data


def validate_pricing_freshness(
    custom_path: str | Path | None = None,
    max_age_days: int = 90,
    today: date | None = None,
) -> dict[str, Any]:
    """Validate pricing schema and flag models older than max_age_days."""
    catalog = load_pricing(custom_path)
    ref_day = today or date.today()
    stale: list[dict[str, Any]] = []
    missing_date: list[str] = []
    top_updated = catalog.get("updated_at")
    for model_id, meta in sorted(catalog["models"].items()):
        raw_dt = meta.get("updated_at") or top_updated
        if not raw_dt:
            missing_date.append(model_id)
            continue
        try:
            dt = date.fromisoformat(str(raw_dt)[:10])
        except ValueError:
            missing_date.append(model_id)
            continue
        age = (ref_day - dt).days
        if age > max_age_days:
            stale.append({"model": model_id, "updated_at": dt.isoformat(), "age_days": age})
    return {
        "model_count": len(catalog["models"]),
        "max_age_days": max_age_days,
        "stale_models": stale,
        "missing_date_models": missing_date,
        "ok": not stale and not missing_date,
    }


def estimate_tokens(text: str) -> int:
    """Estimate token count offline using a word/symbol + char-density heuristic."""
    if not text:
        return 0
    chunks = TOKEN_CHUNK_RE.findall(text)
    by_chunks = 0.0
    for c in chunks:
        if len(c) <= 4:
            by_chunks += 1.0
        else:
            by_chunks += math.ceil(len(c) / 4.0)
    by_chars = len(text) / 4.0
    return int(math.ceil(max(by_chunks, by_chars)))


def collect_files(targets: list[str | Path], extensions: set[str] | None = None) -> list[Path]:
    """Expand file and directory targets into a sorted list of unique files."""
    exts = {e.lower() for e in (extensions or DEFAULT_EXTENSIONS)}
    found: dict[Path, None] = {}
    for target in targets:
        p = Path(target)
        if not p.exists():
            raise FileNotFoundError(f"Path not found: {p}")
        if p.is_file():
            found.setdefault(p, None)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in exts:
                    found.setdefault(child, None)
    if not found:
        raise ValueError("No prompt files found. Scanned extensions: " + ", ".join(sorted(exts)))
    return list(found.keys())


def rates_for(meta: dict[str, Any], input_tokens: int) -> dict[str, Any]:
    """Return the rates that apply to one request with this many input tokens."""
    tier = meta.get("long_context")
    if tier and input_tokens > tier["above_input_tokens"]:
        return {**meta, **tier}
    return meta


def compute_call_cost(
    meta: dict[str, Any],
    input_tokens: int,
    output_tokens: int,
    cached_input_tokens: int = 0,
    reasoning_tokens: int = 0,
    batch_mode: bool = False,
    cache_write_tokens: int = 0,
    single_request: bool = True,
) -> tuple[float, float, float]:
    """Return (input_usd, output_usd, reasoning_usd) for a single token payload."""
    if single_request:
        meta = rates_for(meta, input_tokens)
    in_rate = float(meta["input_per_1m"])
    write_rate = float(meta.get("cache_write_per_1m", in_rate))
    cached_rate = float(meta.get("cached_input_per_1m", in_rate))
    out_rate = float(meta["output_per_1m"])
    reason_rate = float(meta.get("reasoning_per_1m", out_rate))
    disc = float(meta.get("batch_discount_pct", 0.0)) if batch_mode else 0.0
    mult = max(0.0, 1.0 - disc / 100.0)

    safe_in = max(0, int(input_tokens))
    safe_cached = max(0, min(int(cached_input_tokens), safe_in))
    safe_write = max(0, min(int(cache_write_tokens), safe_in - safe_cached))
    uncached = safe_in - safe_cached - safe_write
    safe_out = max(0, int(output_tokens))
    safe_reason = max(0, int(reasoning_tokens))

    in_usd = ((uncached * in_rate + safe_cached * cached_rate + safe_write * write_rate) / 1_000_000.0) * mult
    out_usd = (safe_out * out_rate / 1_000_000.0) * mult
    reason_usd = (safe_reason * reason_rate / 1_000_000.0) * mult
    return in_usd, out_usd, reason_usd


def estimate_budget(
    targets: list[str | Path],
    model: str,
    calls_per_month: int = 10000,
    output_tokens_per_call: int = 300,
    max_monthly_usd: float | None = None,
    pricing_path: str | Path | None = None,
    cached_ratio: float = 0.0,
    reasoning_tokens_per_call: int = 0,
    batch_mode: bool = False,
) -> BudgetReport:
    """Estimate monthly spend across prompt files for a model and check optional budget."""
    if calls_per_month < 0 or output_tokens_per_call < 0 or reasoning_tokens_per_call < 0:
        raise ValueError("Token counts and calls_per_month must be non-negative.")
    if not (0.0 <= cached_ratio <= 1.0):
        raise ValueError("cached_ratio must be between 0.0 and 1.0.")

    if max_monthly_usd is not None:
        max_monthly_usd = _validate_rate(max_monthly_usd, "max_monthly_usd")

    catalog = load_pricing(pricing_path)
    models = catalog["models"]
    if model not in models:
        available = ", ".join(sorted(models.keys()))
        raise ValueError(f"Unknown model '{model}'. Available: {available}")

    meta = models[model]
    files = collect_files(targets)
    file_estimates: list[FileEstimate] = []
    total_input = 0
    for f in files:
        content = f.read_text(encoding="utf-8", errors="replace")
        toks = estimate_tokens(content)
        total_input += toks
        file_estimates.append(FileEstimate(str(f), len(content), toks))

    rates = rates_for(meta, total_input)
    in_rate = float(rates["input_per_1m"])
    out_rate = float(rates["output_per_1m"])

    cached_toks = int(round(total_input * cached_ratio))
    in_1, out_1, reas_1 = compute_call_cost(
        meta=meta,
        input_tokens=total_input,
        output_tokens=output_tokens_per_call,
        cached_input_tokens=cached_toks,
        reasoning_tokens=reasoning_tokens_per_call,
        batch_mode=batch_mode,
    )
    monthly_in_usd = in_1 * calls_per_month
    monthly_out_usd = out_1 * calls_per_month
    monthly_reas_usd = reas_1 * calls_per_month
    monthly_total_usd = monthly_in_usd + monthly_out_usd + monthly_reas_usd

    ctx_raw = meta.get("context_window")
    ctx_win = int(ctx_raw) if isinstance(ctx_raw, (int, float)) and ctx_raw > 0 else None

    return BudgetReport(
        model=model,
        provider=str(meta.get("provider", "Unknown")),
        calls_per_month=calls_per_month,
        output_tokens_per_call=output_tokens_per_call,
        input_per_1m=in_rate,
        output_per_1m=out_rate,
        total_input_tokens_per_call=total_input,
        monthly_input_usd=round(monthly_in_usd, 4),
        monthly_output_usd=round(monthly_out_usd, 4),
        monthly_total_usd=round(monthly_total_usd, 4),
        max_monthly_usd=max_monthly_usd,
        cached_ratio=cached_ratio,
        reasoning_tokens_per_call=reasoning_tokens_per_call,
        batch_mode=batch_mode,
        monthly_reasoning_usd=round(monthly_reas_usd, 4),
        context_window=ctx_win,
        files=file_estimates,
    )


def compare_models(
    targets: list[str | Path],
    calls_per_month: int = 10000,
    output_tokens_per_call: int = 300,
    pricing_path: str | Path | None = None,
    cached_ratio: float = 0.0,
    reasoning_tokens_per_call: int = 0,
    batch_mode: bool = False,
    baseline_model: str | None = None,
) -> list[dict[str, Any]]:
    """Compare prompt cost across every model in the catalog, sorted cheapest first."""
    catalog = load_pricing(pricing_path)
    results: list[BudgetReport] = []
    for model_id in catalog["models"]:
        results.append(
            estimate_budget(
                targets=targets,
                model=model_id,
                calls_per_month=calls_per_month,
                output_tokens_per_call=output_tokens_per_call,
                pricing_path=pricing_path,
                cached_ratio=cached_ratio,
                reasoning_tokens_per_call=reasoning_tokens_per_call,
                batch_mode=batch_mode,
            )
        )
    results.sort(key=lambda r: r.monthly_total_usd)
    if baseline_model and baseline_model not in catalog["models"]:
        raise ValueError(f"Unknown baseline model '{baseline_model}'.")
    base_cost = None
    if baseline_model:
        for r in results:
            if r.model == baseline_model:
                base_cost = r.monthly_total_usd
                break
    if base_cost is None and results:
        base_cost = results[-1].monthly_total_usd
    rows: list[dict[str, Any]] = []
    for r in results:
        savings = round((base_cost or 0.0) - r.monthly_total_usd, 4)
        rows.append({
            "model": r.model,
            "provider": r.provider,
            "input_tokens": r.total_input_tokens_per_call,
            "output_tokens": r.output_tokens_per_call,
            "monthly_usd": r.monthly_total_usd,
            "per_1k_calls_usd": round(r.monthly_total_usd / max(calls_per_month, 1) * 1000.0, 4),
            "savings_vs_baseline_usd": savings,
            "context_exceeded": r.context_exceeded,
        })
    return rows
