# llm-token-budget

Zero-dependency local LLM token estimator, streaming multi-provider usage FinOps analyzer, anomaly guard, and offline HTML dashboard (Python 3.9+ stdlib only, MIT License, $0 runtime cost).

> Token counts are **heuristic estimates**, not vendor tokenizers. Bundled prices are list prices checked on 2027-01-02.

## Install
```bash
pip install git+https://github.com/Harish118726/llm-token-budget@v0.2.0
# or with Docker, from a clone
docker build -t llm-token-budget .
docker run --rm -v "$PWD:/work" llm-token-budget compare examples/prompts
```

## Exit codes
`0` within budget, `1` budget or severity gate failed, `2` usage or input error.

## Accuracy notes
- Log rows are treated as aggregates. Long-prompt rates apply only to rows with a `request_id`.
- Flat log fields `cached_input_tokens` and `cache_write_tokens` are counted as part of `input_tokens`.
- Cache storage fees, regional uplifts and tool fees are not modelled.

## Tier Quickstarts

### Individual (Solo Devs & Prompt Engineers)
```bash
pip install -e .
llm-token-budget init --tier individual
llm-token-budget compare examples/prompts --calls-per-month 10000 --output-tokens 300
llm-token-budget estimate examples/prompts --model gemini-3.8-flash --cached-ratio 0.5 --batch
```

### SMB (Product Teams Without a Dedicated FinOps Analyst)
```bash
llm-token-budget init --tier smb
llm-token-budget analyze examples/sample_usage_45d.jsonl --group-by team,feature,model
llm-token-budget forecast examples/sample_usage_45d.jsonl --budget-usd 500
llm-token-budget dashboard examples/sample_usage_45d.jsonl --output llm-dashboard.html
```

### Enterprise (Multi-Provider Governance & CI/CD)
```bash
llm-token-budget init --tier enterprise
llm-token-budget validate-pricing --max-age-days 90
llm-token-budget anomalies examples/sample_usage_45d.jsonl --format sarif > llm-anomalies.sarif
llm-token-budget anomalies examples/sample_usage_45d.jsonl --format github --fail-on high
llm-token-budget anomalies examples/sample_usage_45d.jsonl --format slack
llm-token-budget diff prev_month.jsonl curr_month.jsonl --min-delta-usd 25
```

## Zero-Cost Automations Included
- **Reusable GitHub Action:** `action.yml`
- **Pre-commit hook:** `.pre-commit-hooks.yaml` (validates `pricing.json` schema & freshness)
- **Weekly FinOps digest template:** `examples/workflows/weekly-finops.yml`
- **GitHub Pages dashboard template:** `examples/workflows/dashboard-pages.yml`

## Development & Tests
```bash
pip install -e ".[dev]"
ruff check src tests scripts
pytest -v
python3 scripts/benchmark.py
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License
MIT © 2026 Harish Rettangi
