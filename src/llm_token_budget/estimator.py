"""Deterministic offline token estimation and monthly cost calculation."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_EXTENSIONS = {".md", ".txt", ".prompt", ".yaml", ".yml", ".json"}
TOKEN_CHUNK_RE = re.compile(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]")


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
    files: list[FileEstimate] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        if self.max_monthly_usd is None:
            return True
        return self.monthly_total_usd <= self.max_monthly_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "provider": self.provider,
            "calls_per_month": self.calls_per_month,
            "output_tokens_per_call": self.output_tokens_per_call,
            "input_per_1m": self.input_per_1m,
            "output_per_1m": self.output_per_1m,
            "total_input_tokens_per_call": self.total_input_tokens_per_call,
            "monthly_input_usd": self.monthly_input_usd,
            "monthly_output_usd": self.monthly_output_usd,
            "monthly_total_usd": self.monthly_total_usd,
            "max_monthly_usd": self.max_monthly_usd,
            "passed": self.passed,
            "files": [f.to_dict() for f in self.files],
        }


def _number(value: Any, label: str) -> float:
    """Return value as a finite, non-negative float, or raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number.")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{label} must be finite and non-negative.")
    return float(value)


def load_pricing(custom_path: str | Path | None = None) -> dict[str, Any]:
    """Load and validate the bundled pricing catalog or a custom one."""
    path = Path(custom_path) if custom_path else Path(__file__).with_name("pricing.json")
    with path.open("r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, dict) or not models:
        raise ValueError("Pricing catalog must contain a non-empty top-level 'models' object.")
    for model_id, meta in models.items():
        if not isinstance(meta, dict):
            raise ValueError(f"Model '{model_id}' must be an object.")
        tiers = [meta]
        if "long_context" in meta:
            tier = meta["long_context"]
            if not isinstance(tier, dict):
                raise ValueError(f"Model '{model_id}': long_context must be an object.")
            _number(tier.get("above_input_tokens"), f"{model_id}.above_input_tokens")
            tiers.append(tier)
        for tier in tiers:
            for key in ("input_per_1m", "output_per_1m"):
                _number(tier.get(key), f"{model_id}.{key}")
    return data


def estimate_tokens(text: str) -> int:
    """Estimate token count offline using a word/symbol + char-density heuristic."""
    if not text:
        return 0
    chunks = TOKEN_CHUNK_RE.findall(text)
    # Approximate subword splitting for longer identifiers/words (~4 chars per token floor).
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


def estimate_budget(
    targets: list[str | Path],
    model: str,
    calls_per_month: int = 10000,
    output_tokens_per_call: int = 300,
    max_monthly_usd: float | None = None,
    pricing_path: str | Path | None = None,
) -> BudgetReport:
    """Estimate monthly spend across prompt files for a model and check optional budget."""
    if calls_per_month < 0 or output_tokens_per_call < 0:
        raise ValueError("calls_per_month and output_tokens_per_call must be non-negative.")

    if max_monthly_usd is not None:
        _number(max_monthly_usd, "max_monthly_usd")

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

    # Some vendors charge a higher rate for the whole request above a prompt-size threshold.
    tier = meta.get("long_context")
    rates = tier if tier and total_input > tier["above_input_tokens"] else meta
    in_rate = float(rates["input_per_1m"])
    out_rate = float(rates["output_per_1m"])

    monthly_in_usd = (total_input * calls_per_month / 1_000_000.0) * in_rate
    monthly_out_usd = (output_tokens_per_call * calls_per_month / 1_000_000.0) * out_rate
    monthly_total_usd = monthly_in_usd + monthly_out_usd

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
        files=file_estimates,
    )
