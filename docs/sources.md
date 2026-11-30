# Data and model references

- Yahoo Finance via yfinance: split/dividend-adjusted historical prices, delayed quote references, instrument metadata, financial fields and news leads. CAD and USD listings are validated before caching. No market-data subscription is assumed. Headlines are leads, not verified primary disclosures.
- Kraken public OHLC for crypto: https://docs.kraken.com/api-reference/market-data/get-ohlc-data . Real venue CAD/USD candles and asset-unit volume; the unfinished UTC candle is excluded. Yahoo CAD cross-rate candles can have inconsistent OHLC bounds, and Yahoo crypto volume represents quote turnover, so they are not used as tradable venue candles. Pairs unavailable on the public venue remain unavailable rather than silently synthesized.
- SEC company submissions, when a CIK is configured: https://www.sec.gov/search-filings/edgar-application-programming-interfaces
- Optional issuer RSS: public HTTPS only, bounded downloads, no redirects to private addresses.
- Exchange calendars: Toronto/US sessions and holidays; crypto uses completed UTC days rather than stock trading days.
- USD/CAD reference: https://finance.yahoo.com/quote/USDCAD=X/ . A reference rate values the portfolio; actual fill accounting requires statement FX.
- OpenAI public web research: source URLs returned by the search tool are preserved and shown with cited action evidence. It can miss relevant disclosures; the run records coverage gaps.
- Market regime evidence: sourced, aligned completed benchmark sessions; 10/21/63-session momentum, 20/50/200-session averages/slopes and a five-session comparison. These are causal observations and explicit strategy hypotheses, not forecasts. Politics/geopolitics, sector rotation and company news are reviewed separately through dated public sources.

OpenAI documentation checked for this implementation:

- Model, supported reasoning and pricing: https://developers.openai.com/api/docs/models/gpt-6.1-sol
- Reasoning and output allowance: https://developers.openai.com/api/docs/guides/reasoning
- Web research and source inclusion: https://developers.openai.com/api/docs/guides/tools-web-search
- Standard token/tool pricing: https://developers.openai.com/api/docs/pricing

The configured standard estimate is US$2 per million input tokens, US$10 per million output tokens and US$0.01 per web call. Cached-input savings are conservatively not credited. Reservations include a possible 1.25x cache-write charge. Requests above 272,000 actual input tokens use the documented 2x input and 1.5x output rates; reservations use the conservative input bound, while recorded costs use provider-reported counts. Prices can change; provider invoices are authoritative. Public search and portfolio analysis both use gpt-6.1-sol, high reasoning, a 32,768-token output allowance and no model fallback.

The November 10 review verified official web-search and pricing documentation. Public research now permits up to 12 web calls by default (configurable 3–20), with a matching tool-fee estimate and no unlimited search-return setting. The search context window is documented as 128k, but this is not a guaranteed ceiling on cumulative billed search input; the 180k search-input reservation remains an estimate. Keep provider billing controls separate from the application's US$100 weekday budget. Retrieved/cited URLs establish provenance, not that every model interpretation is correct or that news coverage is exhaustive. Coverage gaps cannot be relabeled complete by the portfolio model.

The trend/risk policy is a selective, explicit operating hypothesis. Its exact breakout, ATR, sleeve and crypto limits are not represented as independently validated profit forecasts. Strategy improvements should be tested over sufficient out-of-sample evidence including fees and drawdowns, not inferred from a handful of trades. The former backtest/runtime package was removed; its results are not promoted as validation of the new multi-account or crypto policy.
