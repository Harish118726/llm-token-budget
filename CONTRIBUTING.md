# Contributing to `llm-token-budget`

The most useful contribution is keeping `src/llm_token_budget/pricing.json` accurate.

## Updating model pricing

1. Edit `pricing.json`. Rates are USD per 1,000,000 tokens, standard list price.
2. Use `long_context` if the vendor charges more above a prompt-size threshold.
3. Update `as_of`.
4. Cite the official vendor pricing URL in your PR description (blogs and aggregators are not accepted):
   - Anthropic: https://platform.claude.com/docs/en/about-claude/pricing
   - Google: https://ai.google.dev/gemini-api/docs/pricing
   - OpenAI: https://developers.openai.com/api/docs/pricing
5. Run `ruff check src tests` and `pytest -v`.
