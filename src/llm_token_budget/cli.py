"""Command-line interface for llm-token-budget."""

from __future__ import annotations

import argparse
import json
import math
import sys

from llm_token_budget import __version__
from llm_token_budget.estimator import estimate_budget, load_pricing


def _count(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or greater")
    return value


def _usd(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("must be a finite amount, 0 or greater")
    return value


def _rate(value: float) -> str:
    text = f"{value:.4f}".rstrip("0")
    whole, _, frac = text.partition(".")
    return f"${whole}.{frac.ljust(2, '0')}"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="llm-token-budget",
        description="Estimate LLM prompt tokens and monthly API spend offline with CI budget gates.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    est = sub.add_parser("estimate", help="Estimate tokens and monthly USD cost for prompt files.")
    est.add_argument("paths", nargs="+", help="Prompt files or directories to scan.")
    est.add_argument("--model", required=True, help="Model ID from pricing catalog.")
    est.add_argument(
        "--calls-per-month", type=_count, default=10000, help="Projected monthly calls."
    )
    est.add_argument(
        "--output-tokens", type=_count, default=300, help="Projected output tokens per call."
    )
    est.add_argument(
        "--max-monthly-usd", type=_usd, default=None, help="Fail with exit code 1 if exceeded."
    )
    est.add_argument("--pricing", default=None, help="Path to custom pricing JSON file.")
    est.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")

    mod = sub.add_parser("models", help="List available models and reference rates.")
    mod.add_argument("--pricing", default=None, help="Path to custom pricing JSON file.")
    mod.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 within budget, 1 budget exceeded, 2 usage or input error."""
    args = _build_parser().parse_args(argv)
    try:
        return _run(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace) -> int:
    if args.command == "models":
        catalog = load_pricing(args.pricing)
        if args.format == "json":
            print(json.dumps(catalog, indent=2))
        else:
            print(f"Model Pricing Catalog ({catalog.get('currency', 'USD')} per 1M tokens)")
            for model_id, meta in sorted(catalog["models"].items()):
                print(
                    f"  - {model_id:22s} ({meta.get('provider', '?'):9s}) "
                    f"in={_rate(meta['input_per_1m'])}  out={_rate(meta['output_per_1m'])}"
                )
        return 0

    if args.command == "estimate":
        report = estimate_budget(
            targets=args.paths,
            model=args.model,
            calls_per_month=args.calls_per_month,
            output_tokens_per_call=args.output_tokens,
            max_monthly_usd=args.max_monthly_usd,
            pricing_path=args.pricing,
        )
        if args.format == "json":
            print(json.dumps(report.to_dict(), indent=2))
        else:
            status = "PASS" if report.passed else "FAIL"
            budget_str = ""
            if report.max_monthly_usd is not None:
                budget_str = f" / max=${report.max_monthly_usd:.2f}"
            print(
                f"{status} | model={report.model} ({report.provider}) | "
                f"est=${report.monthly_total_usd:.2f}/mo{budget_str}"
            )
            print(
                f"  Input tokens/call:  {report.total_input_tokens_per_call} "
                f"(${report.monthly_input_usd:.2f}/mo at {report.calls_per_month:,} calls)"
            )
            print(
                f"  Output tokens/call: {report.output_tokens_per_call} "
                f"(${report.monthly_output_usd:.2f}/mo at {report.calls_per_month:,} calls)"
            )
            print("  Files:")
            for f in report.files:
                print(f"    - {f.path}: ~{f.estimated_input_tokens} tokens ({f.chars} chars)")
        return 0 if report.passed else 1

    raise ValueError(f"Unknown command: {args.command}")


if __name__ == "__main__":
    sys.exit(main())
