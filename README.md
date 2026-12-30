# llm-token-budget

Offline LLM token and monthly spend estimator that fails your CI build when prompts exceed a budget. No runtime dependencies, API keys or network calls.

> Token counts are **heuristic estimates**, not vendor BPE tokenizers. Use them as guardrails, not invoice totals.

## Quickstart

```bash
pip install git+https://github.com/Harish118726/llm-token-budget@v0.1.0
llm-token-budget models
llm-token-budget estimate prompts/ --model claude-sonnet-5-6 --calls-per-month 50000 --max-monthly-usd 200
```

## Example output

```text
$ llm-token-budget models
Model Pricing Catalog (USD per 1M tokens)
  - claude-fable-5-2       (Anthropic) in=$8.00  out=$40.00
  - claude-haiku-5-5       (Anthropic) in=$0.10  out=$0.50
  - claude-opus-5-6        (Anthropic) in=$4.00  out=$20.00
  - claude-sonnet-5-6      (Anthropic) in=$2.00  out=$10.00
  - gemini-3.1-pro-preview (Google   ) in=$2.00  out=$12.00
  - gemini-3.5-flash-lite  (Google   ) in=$0.30  out=$2.50
  - gemini-3.8-flash       (Google   ) in=$1.50  out=$7.50
  - gemini-4-carbon        (Google   ) in=$4.00  out=$20.00
  - gemini-4-hydrogen      (Google   ) in=$1.50  out=$7.50
  - gemini-4-neon          (Google   ) in=$3.00  out=$15.00
  - gpt-6-luna             (OpenAI   ) in=$0.10  out=$0.50
  - gpt-6.1-terra          (OpenAI   ) in=$1.00  out=$5.00
  - gpt-6.2-sol            (OpenAI   ) in=$2.00  out=$10.00
  - gpt-6.3-astra          (OpenAI   ) in=$8.00  out=$40.00
$ echo $?
0

$ llm-token-budget estimate examples/prompts --model claude-sonnet-5-6 --calls-per-month 50000 --output-tokens 300 --max-monthly-usd 200
PASS | model=claude-sonnet-5-6 (Anthropic) | est=$166.40/mo / max=$200.00
  Input tokens/call:  164 ($16.40/mo at 50,000 calls)
  Output tokens/call: 300 ($150.00/mo at 50,000 calls)
  Files:
    - examples/prompts/support_triage.txt: ~61 tokens (208 chars)
    - examples/prompts/system_prompt.md: ~103 tokens (358 chars)
$ echo $?
0

$ llm-token-budget estimate examples/prompts --model claude-sonnet-5-6 --calls-per-month 50000 --output-tokens 300 --max-monthly-usd 100
FAIL | model=claude-sonnet-5-6 (Anthropic) | est=$166.40/mo / max=$100.00
  Input tokens/call:  164 ($16.40/mo at 50,000 calls)
  Output tokens/call: 300 ($150.00/mo at 50,000 calls)
  Files:
    - examples/prompts/support_triage.txt: ~61 tokens (208 chars)
    - examples/prompts/system_prompt.md: ~103 tokens (358 chars)
$ echo $?
1
```

## How the estimate works

- Every matched file is assumed to be sent **together as input on each call**. Run separate commands for prompts used by separate calls.
- Directories are scanned recursively for `.md`, `.txt`, `.prompt`, `.yaml`, `.yml` and `.json`.
- Defaults: 10,000 calls per month, 300 output tokens per call.
- Caching, batch discounts, regional uplifts, tool overhead and reasoning tokens are not modelled. Include expected reasoning tokens in `--output-tokens`.
- Tokenizers differ by model (Anthropic says Claude 4.7 and later produce about 30% more tokens than earlier Claude models), so leave headroom in your budget.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Within budget, or no budget set |
| 1 | Budget exceeded |
| 2 | Usage or input error (unknown model, missing path, no prompt files, bad pricing) |

## Pricing

Bundled rates are reference list prices as of 2026-12-31 and will go stale. Pass `--pricing custom.json` for your contract rates:

```json
{"models": {"my-model": {"provider": "Custom", "input_per_1m": 1.0, "output_per_1m": 2.0}}}
```

A custom file replaces the bundled catalog. Add `--format json` for machine-readable output. To update the bundled prices, see [CONTRIBUTING.md](CONTRIBUTING.md).

## GitHub Actions

```yaml
name: Prompt budget
on: pull_request
jobs:
  budget:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install git+https://github.com/Harish118726/llm-token-budget@v0.1.0
      - run: llm-token-budget estimate prompts/ --model claude-sonnet-5-6 --calls-per-month 50000 --max-monthly-usd 200
```

## Development

```bash
pip install -e ".[dev]"
ruff check src tests
pytest -v
```

## License

MIT © 2026 Harish Rettangi
