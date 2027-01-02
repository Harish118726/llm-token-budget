"""Command-line interface for llm-token-budget (v0.2.0)."""

from __future__ import annotations

import argparse
import json
import math
import sys

from llm_token_budget import __version__
from llm_token_budget.dashboard import write_dashboard
from llm_token_budget.estimator import (
    compare_models,
    estimate_budget,
    load_pricing,
    validate_pricing_freshness,
)
from llm_token_budget.reporting import (
    anomalies_to_sarif,
    format_discord_payload,
    format_github_annotations,
    format_slack_payload,
    init_config,
    load_auto_config,
)
from llm_token_budget.usage import (
    analyze_usage,
    detect_usage_anomalies,
    diff_usage,
    exceeds_fail_on,
    forecast_usage,
)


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


def _warn_unpriced(count: int) -> None:
    if count:
        print(f"WARNING: {count} row(s) use unknown models and are counted as $0.", file=sys.stderr)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="llm-token-budget",
        description="Estimate LLM prompt tokens, analyze usage logs, guard budgets, and render offline dashboards.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    est = sub.add_parser("estimate", help="Estimate tokens and monthly USD cost for prompt files.")
    est.add_argument("paths", nargs="+", help="Prompt files or directories to scan.")
    est.add_argument("--model", required=True, help="Model ID from pricing catalog.")
    est.add_argument("--calls-per-month", type=_count, default=10000, help="Projected monthly calls.")
    est.add_argument("--output-tokens", type=_count, default=300, help="Projected output tokens per call.")
    est.add_argument("--cached-ratio", type=float, default=0.0, help="Fraction of input tokens served from cache (0.0-1.0).")
    est.add_argument("--reasoning-tokens", type=_count, default=0, help="Projected reasoning/thinking tokens per call.")
    est.add_argument("--batch", action="store_true", help="Apply model batch discount percentage.")
    est.add_argument("--max-monthly-usd", type=_usd, default=None, help="Fail with exit code 1 if exceeded.")
    est.add_argument("--pricing", default=None, help="Path to custom pricing JSON file.")
    est.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")

    cmp_p = sub.add_parser("compare", help="Compare prompt cost across every model in the catalog.")
    cmp_p.add_argument("paths", nargs="+", help="Prompt files or directories to scan.")
    cmp_p.add_argument("--calls-per-month", type=_count, default=10000)
    cmp_p.add_argument("--output-tokens", type=_count, default=300)
    cmp_p.add_argument("--cached-ratio", type=float, default=0.0)
    cmp_p.add_argument("--reasoning-tokens", type=_count, default=0)
    cmp_p.add_argument("--batch", action="store_true")
    cmp_p.add_argument("--baseline-model", default=None)
    cmp_p.add_argument("--pricing", default=None)
    cmp_p.add_argument("--format", choices=("text", "json"), default="text")

    mod = sub.add_parser("models", help="List available models and reference rates.")
    mod.add_argument("--pricing", default=None, help="Path to custom pricing JSON file.")
    mod.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")

    vp = sub.add_parser("validate-pricing", help="Validate pricing JSON schema and freshness.")
    vp.add_argument("--pricing", default=None)
    vp.add_argument("--max-age-days", type=int, default=90)
    vp.add_argument("--format", choices=("text", "json"), default="text")

    init_p = sub.add_parser("init", help="Generate starter .llm-token-budget.json preset for a tier.")
    init_p.add_argument("--tier", choices=("individual", "smb", "enterprise"), default="smb")
    init_p.add_argument("--output", default=".llm-token-budget.json")

    ana = sub.add_parser("analyze", help="Analyze OpenAI/Anthropic/Gemini/CSV/JSONL usage logs.")
    ana.add_argument("file", help="Usage log path (.jsonl or .csv).")
    ana.add_argument("--group-by", default="team,feature,model")
    ana.add_argument("--required-tags", default="team,feature,env")
    ana.add_argument("--pricing", default=None)
    ana.add_argument("--format", choices=("text", "json"), default="text")

    fc = sub.add_parser("forecast", help="Forecast 30-day LLM spend from historical usage logs.")
    fc.add_argument("file")
    fc.add_argument("--budget-usd", type=_usd, default=None)
    fc.add_argument("--days-in-month", type=_count, default=30)
    fc.add_argument("--pricing", default=None)
    fc.add_argument("--format", choices=("text", "json"), default="text")

    df = sub.add_parser("diff", help="Diff two usage logs period-over-period by model.")
    df.add_argument("baseline")
    df.add_argument("current")
    df.add_argument("--min-delta-usd", type=_usd, default=0.0)
    df.add_argument("--pricing", default=None)
    df.add_argument("--format", choices=("text", "json"), default="text")

    anom = sub.add_parser("anomalies", help="Detect daily token-spend spikes and new expensive models.")
    anom.add_argument("file")
    anom.add_argument("--policy", default=None)
    anom.add_argument("--pricing", default=None)
    anom.add_argument("--min-delta-usd", type=_usd, default=10.0)
    anom.add_argument("--z-threshold", type=float, default=3.0)
    anom.add_argument("--fail-on", choices=("low", "medium", "high", "critical"), default=None)
    anom.add_argument("--format", choices=("text", "json", "github", "sarif", "slack", "discord"), default="text")

    dash = sub.add_parser("dashboard", help="Render self-contained offline HTML FinOps dashboard.")
    dash.add_argument("file")
    dash.add_argument("--output", default="llm-dashboard.html")
    dash.add_argument("--budget-usd", type=_usd, default=None)
    dash.add_argument("--required-tags", default="team,feature,env")
    dash.add_argument("--policy", default=None)
    dash.add_argument("--pricing", default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        cfg = load_auto_config()

        if args.command == "models":
            catalog = load_pricing(args.pricing)
            if args.format == "json":
                print(json.dumps(catalog, indent=2))
            else:
                print(f"Model Pricing Catalog ({catalog.get('currency', 'USD')} per 1M tokens)")
                for model_id, meta in sorted(catalog["models"].items()):
                    c_rate = meta.get("cached_input_per_1m", meta["input_per_1m"])
                    print(
                        f"  - {model_id:22s} ({meta.get('provider', '?'):9s}) "
                        f"in=${meta['input_per_1m']:.2f}  cached=${c_rate:.3f}  out=${meta['output_per_1m']:.2f}"
                    )
            return 0

        if args.command == "validate-pricing":
            res = validate_pricing_freshness(args.pricing, max_age_days=args.max_age_days)
            if args.format == "json":
                print(json.dumps(res, indent=2))
            else:
                status = "PASS" if res["ok"] else "WARN"
                print(f"{status} | models={res['model_count']} stale={len(res['stale_models'])} missing_date={len(res['missing_date_models'])}")
            return 0 if res["ok"] else 1

        if args.command == "init":
            out = init_config(tier=args.tier, output_path=args.output)
            print(f"INIT | Created {args.tier} preset -> {out}")
            return 0

        if args.command == "estimate":
            max_bud = args.max_monthly_usd if args.max_monthly_usd is not None else cfg.get("max_monthly_usd")
            report = estimate_budget(
                targets=args.paths,
                model=args.model,
                calls_per_month=args.calls_per_month,
                output_tokens_per_call=args.output_tokens,
                max_monthly_usd=max_bud,
                pricing_path=args.pricing,
                cached_ratio=args.cached_ratio,
                reasoning_tokens_per_call=args.reasoning_tokens,
                batch_mode=args.batch,
            )
            if args.format == "json":
                print(json.dumps(report.to_dict(), indent=2))
            else:
                status = "PASS" if report.passed else "FAIL"
                b_str = f" / max=${report.max_monthly_usd:.2f}" if report.max_monthly_usd is not None else ""
                print(f"{status} | model={report.model} ({report.provider}) | est=${report.monthly_total_usd:.2f}/mo{b_str}")
                print(f"  Input tokens/call:  {report.total_input_tokens_per_call} (${report.monthly_input_usd:.2f}/mo at {report.calls_per_month:,} calls)")
                print(f"  Output tokens/call: {report.output_tokens_per_call} (${report.monthly_output_usd:.2f}/mo at {report.calls_per_month:,} calls)")
                if report.reasoning_tokens_per_call:
                    print(f"  Reasoning/call:     {report.reasoning_tokens_per_call} (${report.monthly_reasoning_usd:.2f}/mo)")
                print("  Files:")
                for f in report.files:
                    print(f"    - {f.path}: ~{f.estimated_input_tokens} tokens ({f.chars} chars)")
            return 0 if report.passed else 1

        if args.command == "compare":
            rows = compare_models(
                targets=args.paths,
                calls_per_month=args.calls_per_month,
                output_tokens_per_call=args.output_tokens,
                pricing_path=args.pricing,
                cached_ratio=args.cached_ratio,
                reasoning_tokens_per_call=args.reasoning_tokens,
                batch_mode=args.batch,
                baseline_model=args.baseline_model,
            )
            if args.format == "json":
                print(json.dumps(rows, indent=2))
            else:
                print(f"Model Cost Comparison ({args.calls_per_month:,} calls/mo, {args.output_tokens} out tok)")
                for r in rows:
                    print(
                        f"  - {r['model']:22s} ({r['provider']:9s}) "
                        f"${r['monthly_usd']:>10.2f}/mo | ${r['per_1k_calls_usd']:.4f}/1k | save=${r['savings_vs_baseline_usd']:.2f}"
                    )
            return 0

        if args.command == "analyze":
            gb = tuple(x.strip() for x in args.group_by.split(",") if x.strip())
            rt = tuple(x.strip() for x in args.required_tags.split(",") if x.strip())
            res = analyze_usage(args.file, group_by=gb, pricing_path=args.pricing, required_tags=rt)
            if args.format == "json":
                print(json.dumps(res, indent=2))
            else:
                _warn_unpriced(res["unknown_model_rows"])
                print(
                    f"ANALYZE | rows={res['rows']} total=${res['total_cost_usd']:.2f} "
                    f"cache_hit={res['cache_hit_pct']}% untagged=${res['untagged_spend_usd']:.2f} unknown_models={res['unknown_model_rows']}"
                )
                for dim, gmap in res["groups"].items():
                    print(f"  By {dim}:")
                    for k, v in list(gmap.items())[:8]:
                        print(f"    - {k}: ${v:.2f}")
            return 0

        if args.command == "forecast":
            bud = args.budget_usd if args.budget_usd is not None else cfg.get("max_monthly_usd")
            res = forecast_usage(args.file, budget_usd=bud, days_in_month=args.days_in_month, pricing_path=args.pricing)
            _warn_unpriced(res["unknown_model_rows"])
            if args.format == "json":
                print(json.dumps(res, indent=2))
            else:
                st = "PASS" if res["within_budget"] else "FAIL"
                b_str = f" / budget=${res['budget_usd']:.2f}" if res["budget_usd"] is not None else ""
                print(f"{st} | FORECAST | days={res['observed_days']} avg=${res['daily_avg_usd']:.2f}/day projected=${res['projected_monthly_usd']:.2f}/mo{b_str}")
            # A budget gate must not pass when part of the spend could not be priced.
            if bud is not None and res["unknown_model_rows"]:
                return 2
            return 0 if res["within_budget"] else 1

        if args.command == "diff":
            res = diff_usage(args.baseline, args.current, min_delta_usd=args.min_delta_usd, pricing_path=args.pricing)
            if args.format == "json":
                print(json.dumps(res, indent=2))
            else:
                print(f"DIFF | base=${res['baseline_total_usd']:.2f} curr=${res['current_total_usd']:.2f} net_delta={res['net_delta_usd']:+.2f}")
                for m in res["models"]:
                    print(f"  - {m['model']}: ${m['baseline_usd']:.2f} -> ${m['current_usd']:.2f} ({m['delta_usd']:+.2f})")
            return 0

        if args.command == "anomalies":
            fail_on = args.fail_on or cfg.get("fail_on")
            rep = detect_usage_anomalies(
                args.file,
                policy_path=args.policy,
                pricing_path=args.pricing,
                min_delta_usd=args.min_delta_usd,
                z_threshold=args.z_threshold,
            )
            _warn_unpriced(rep["unknown_model_rows"])
            if args.format == "json":
                print(json.dumps(rep, indent=2))
            elif args.format == "github":
                txt = format_github_annotations(rep)
                if txt:
                    print(txt)
            elif args.format == "sarif":
                print(json.dumps(anomalies_to_sarif(rep), indent=2))
            elif args.format == "slack":
                print(json.dumps(format_slack_payload(rep), indent=2))
            elif args.format == "discord":
                print(json.dumps(format_discord_payload(rep), indent=2))
            else:
                print(f"ANOMALIES | date={rep['target_date']} found={rep['anomaly_count']} suppressed={rep['suppressed_count']}")
                for a in rep["anomalies"]:
                    print(
                        f"  [{a['severity']}] {a['model']} / {a['feature']} ({a['rule']}): "
                        f"actual=${a['actual_usd']:.2f} base=${a['baseline_usd']:.2f} delta=+${a['delta_usd']:.2f}"
                    )
            return 1 if exceeds_fail_on(rep, fail_on) else 0

        if args.command == "dashboard":
            rt = tuple(x.strip() for x in args.required_tags.split(",") if x.strip())
            out = write_dashboard(
                input_path=args.file,
                output_path=args.output,
                budget_usd=args.budget_usd,
                required_tags=rt,
                policy_path=args.policy,
                pricing_path=args.pricing,
            )
            print(f"DASHBOARD | Generated offline HTML report -> {out}")
            return 0

        return 2
    except (FileNotFoundError, ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
