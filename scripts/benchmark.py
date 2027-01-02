"""Live latency and peak memory benchmarks for llm-token-budget (1k / 10k / 100k rows)."""

from __future__ import annotations

import json
import tempfile
import time
import tracemalloc
from pathlib import Path

from llm_token_budget.dashboard import build_dashboard_html
from llm_token_budget.usage import analyze_usage, detect_usage_anomalies


def _generate_jsonl(path: Path, n: int) -> None:
    models = [
        ("OpenAI", "gpt-6-luna"),
        ("Anthropic", "claude-sonnet-5-6"),
        ("Google", "gemini-3.8-flash"),
    ]
    with path.open("w", encoding="utf-8") as fh:
        for i in range(n):
            day = (i % 28) + 1
            prov, model = models[i % 3]
            in_tok = 1500 + (i % 40) * 50
            cached = int(in_tok * 0.4)
            out_tok = 400
            if day == 28 and model == "claude-sonnet-5-6":
                in_tok *= 6
                out_tok *= 5
            fh.write(
                json.dumps({
                    "date": f"2026-11-{day:02d}",
                    "provider": prov,
                    "model": model,
                    "input_tokens": in_tok,
                    "cached_input_tokens": cached,
                    "output_tokens": out_tok,
                    "team": f"team-{i % 4}",
                    "feature": f"feat-{i % 5}",
                    "env": "prod" if i % 5 else "staging",
                })
                + "\n"
            )


def _measure(fn) -> tuple[float, float]:
    tracemalloc.start()
    t0 = time.perf_counter()
    fn()
    dt = time.perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return dt, peak / (1024 * 1024)


def main() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        for n in (1000, 10000, 100000):
            f = tmp / f"usage_{n}.jsonl"
            _generate_jsonl(f, n)
            t_ana, m_ana = _measure(lambda: analyze_usage(f))
            t_ano, m_ano = _measure(lambda: detect_usage_anomalies(f))
            html_out: list[str] = []
            t_dsh, m_dsh = _measure(lambda: html_out.append(build_dashboard_html(f, budget_usd=5000.0)))
            kb = len(html_out[0].encode("utf-8")) / 1024.0
            print(
                f"n={n:>6} | analyze={t_ana:.3f}s ({m_ana:.2f} MB) | "
                f"anomalies={t_ano:.3f}s ({m_ano:.2f} MB) | "
                f"dashboard={t_dsh:.3f}s ({m_dsh:.2f} MB, {kb:.1f} KB)"
            )


if __name__ == "__main__":
    main()
