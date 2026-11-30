"""Read-only historical research; writes reproducible reports, never account records."""

import argparse
from pathlib import Path
from dataclasses import replace
from hashlib import sha256
import json
import html
import pandas as pd
import exchange_calendars as xc
from sqlalchemy import select
from .db import Session
from .models import Security
from .providers import YahooProvider, retry
from .core import now, jsonable
from .services.common import settings
from .services.market import validate_bars, completed_session
from .services.backtest import simulate, Assumptions, report_validation

LIMITATIONS = [
    "The historical study is a separate research policy, not a backtest of the current live advisor. Shared indicators do not establish identical regime, sizing, allocation or exit behavior.",
    "This tests the fixed technical rules. It does not backdate GPT decisions or apply historical news, event, manual-verification and account-issue filters.",
    "Live profit management includes a discretionary 2R review. The simulator must assume exits: trailing 4ATR and fixed 2R are shown separately. Neither changes the accepted live strategy.",
    "The present-day universe and current sector labels introduce selection and survivorship bias. Delisted historical constituents are not reconstructed. No parameter search is performed.",
    "Yahoo historical prices are split-adjusted. Dividends are credited as cash on ex-date, an approximation to actual payment dates. The core is rebalanced monthly at the next open using the previous close; shares are rounded down.",
    "Signals use completed bars. Orders first fill the following session and expire after that session. Daily-bar ambiguity is adverse: stops take precedence over profit targets. Stops include gap losses and slippage.",
    "This is a hypothetical CAD account with no deposits, tax, cash interest or margin. It does not reconstruct the owner's account history. Crypto is excluded from this Canadian equity test.",
    "Cash, liquidity, 80/20 sleeve, company/theme concentration and loss ceilings are modeled. Live admission may reject more trades. Assumed fees/spreads are not broker quotations.",
    "Gaps while a position is held make results provisional. Historical returns do not establish future profitability. Benchmark total returns assume dividend reinvestment; the simulated core reinvests through monthly allocation checks.",
    "API operating costs are excluded. No untouched holdout or prospective AI comparison is established by this report. A winning historical scenario is not evidence of an after-cost S&P 500 advantage.",
]


def render(report):
    validation = report_validation(report)
    rows = []
    for name, result in report["scenarios"].items():
        m = result["metrics"]
        rows.append(
            f'<tr><td>{html.escape(name)}</td><td>${m["ending_value"]:,.2f}</td><td>{m["total_return"]:.1%}</td><td>{m["cagr"]:.1%}</td><td>{m["max_drawdown"]:.1%}</td><td>{m["closed_trades"]}</td><td>${m["fees"]:,.2f}</td></tr>'
        )
    baseline = next(iter(report["scenarios"].values()))["benchmark"]
    rows.append(
        f'<tr><td>100% VFV benchmark (0.3% costs)</td><td>${baseline["ending_value"]:,.2f}</td><td>{baseline["total_return"]:.1%}</td><td>{baseline["cagr"]:.1%}</td><td>{baseline["max_drawdown"]:.1%}</td><td>-</td><td>Entry + exit</td></tr>'
    )
    data = json.dumps(
        {name: r["curve"] for name, r in report["scenarios"].items()}
    ).replace("</", "<\\/")
    notes = "".join("<li>" + html.escape(s) + "</li>" for s in report["limitations"])
    validation_notes = "".join("<li>" + html.escape(s) + "</li>" for s in validation["required_validation"])
    fidelity = (
        '<section><h2>Research policy and validation</h2><p><strong>'
        + html.escape(validation["note"])
        + '</strong></p><p>Live policy supported: no. Status: '
        + html.escape(validation["status"])
        + '</p><ul>'
        + "".join('<li>' + html.escape(gap["description"]) + '</li>' for gap in validation["policy_gaps"])
        + '</ul><details><summary>Required before a strategy claim</summary><ul>'
        + validation_notes + '</ul></details></section>'
    )
    return (
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Stock Advisor historical research</title><style>body{font:15px/1.6 system-ui;background:#f4f7f8;color:#173833;margin:40px auto;max-width:1150px;padding:20px}h1{font-size:30px}section{background:white;border:1px solid #dfe7e6;border-radius:12px;padding:24px;margin:20px 0}small{color:#5b706b}table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:12px;border-bottom:1px solid #e4ebea;text-align:right}td:first-child,th:first-child{text-align:left}canvas{width:100%;height:350px}select{padding:9px;font:inherit;max-width:100%}li{margin:12px 0}.scroll{overflow:auto}#readout{min-height:2em;font-size:13px}</style><h1>Historical strategy research</h1><p>Real daily market data. Hypothetical C$10,000 account. Fixed parameters, costs and adverse stop handling.</p><section><h2>Results</h2><p>"""
        + html.escape(report["period"]["start"])
        + " to "
        + html.escape(report["period"]["end"])
        + """. 253-session warmup excluded from trading. Terminal liquidation costs included.</p><div class="scroll"><table><thead><tr><th>Scenario</th><th>Ending value</th><th>Return</th><th>Annualized</th><th>Max drawdown</th><th>Active trades</th><th>Fees</th></tr></thead><tbody>"""
        + "".join(rows)
        + """</tbody></table></div></section>""" + fidelity + """<section><h2>Portfolio and benchmark</h2><label>Scenario <select id="scenario"></select></label><canvas id="chart" aria-label="Portfolio and benchmark historical value"></canvas><p id="readout">Hover over the chart for dated values.</p><small>Green: simulated portfolio. Gray: 100% VFV with the same fee assumption as the selected scenario.</small></section><section><h2>How to interpret this</h2><ul>"""
        + notes
        + """</ul><p>Universe, data hashes, trades and assumptions are in results.json and data/ beside this report. No actual portfolio transactions are written.</p></section><script>const series="""
        + data
        + """;const sel=document.getElementById('scenario'),c=document.getElementById('chart'),read=document.getElementById('readout');Object.keys(series).forEach(k=>{const o=document.createElement('option');o.value=k;o.textContent=k;sel.append(o)});let state;function draw(){const d=series[sel.value],w=c.clientWidth,h=350,r=devicePixelRatio;c.width=w*r;c.height=h*r;const ctx=c.getContext('2d');ctx.scale(r,r);const all=d.flatMap(p=>[p.value,p.benchmark]),lo=Math.min(...all)*.97,hi=Math.max(...all)*1.03;state={d,w,h,lo,hi};ctx.strokeStyle='#e5ece9';ctx.fillStyle='#58716a';ctx.font='11px system-ui';for(let i=0;i<5;i++){const v=lo+(hi-lo)*i/4,y=h-30-i*(h-60)/4;ctx.beginPath();ctx.moveTo(60,y);ctx.lineTo(w-10,y);ctx.stroke();ctx.fillText('$'+Math.round(v).toLocaleString(),0,y)}for(const [key,color]of [['benchmark','#8a9b97'],['value','#147b64']]){ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath();d.forEach((p,i)=>{const x=60+i*(w-75)/(d.length-1),y=h-30-(p[key]-lo)/(hi-lo)*(h-60);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.stroke()}ctx.fillText(d[0].date,60,h-5);ctx.fillText(d[d.length-1].date,w-85,h-5)}sel.onchange=draw;window.onresize=draw;c.onmousemove=e=>{const {d,w}=state,i=Math.max(0,Math.min(d.length-1,Math.round((e.offsetX-60)/(w-75)*(d.length-1)))),p=d[i];read.textContent=p.date+' | Portfolio $'+p.value.toFixed(2)+' | VFV $'+p.benchmark.toFixed(2)+' | Cash $'+p.cash.toFixed(2)};draw();</script></html>"""
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="/reports")
    parser.add_argument("--period", choices=["2y", "5y", "10y"], default="5y")
    parser.add_argument("--cache-only", action="store_true")
    args = parser.parse_args()
    out = Path(args.output)
    data_dir = out / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    with Session() as db:
        policy = settings(db)
        securities = list(db.scalars(select(Security).order_by(Security.symbol)))
        symbols = {
            s.symbol
            for s in securities
            if s.currency == "CAD"
            and s.asset_class == "STOCK"
            and s.verified
            and (s.symbol in policy.universe or s.watch)
        }
        sectors = {s.symbol: s.sector for s in securities}
        frozen = Assumptions(
            core_weight=float(policy.growth_weight),
            trade_risk=float(policy.trade_risk),
            aggregate_risk=float(policy.aggregate_risk),
            company_limit=float(policy.company_limit),
            theme_limit=float(policy.theme_limit),
            minimum_turnover=float(policy.minimum_turnover),
        )
        policy_snapshot = policy.model_dump(mode="json")
    provider = YahooProvider()
    frames = {}
    manifest = []
    excluded = []
    end = completed_session()
    if args.cache_only and (out / "results.json").is_file():
        previous = json.loads((out / "results.json").read_text(encoding="utf-8"))
        symbols = set(previous["universe"])
        sectors = previous.get("sectors", sectors)
        policy_snapshot = previous["policy_snapshot"]
        frozen = Assumptions(
            **next(iter(previous["scenarios"].values()))["assumptions"]
        )
        for item in previous["data"]:
            cached_path = data_dir / (item["symbol"] + ".csv")
            if (
                not cached_path.is_file()
                or sha256(cached_path.read_bytes()).hexdigest() != item["sha256"]
            ):
                raise RuntimeError(
                    f'Cached data changed or is missing for {item["symbol"]}; the existing report was not overwritten'
                )
    for n, symbol in enumerate(sorted(symbols | {"VFV.TO", "XIU.TO"})):
        path = data_dir / (symbol + ".csv")
        try:
            if args.cache_only:
                frame = pd.read_csv(
                    path, index_col=0, parse_dates=True, float_precision="round_trip"
                )
            else:
                frame = retry(lambda: provider.history(symbol, period=args.period))
                frame.index = pd.DatetimeIndex(
                    [pd.Timestamp(d.date()) for d in frame.index]
                )
                frame = frame.loc[frame.index.date <= end].copy()
                validate_bars(frame)
                frame.to_csv(path)
            validate_bars(frame)
            frames[symbol] = frame
            manifest.append(
                dict(
                    symbol=symbol,
                    rows=len(frame),
                    first=str(frame.index[0].date()),
                    last=str(frame.index[-1].date()),
                    sha256=sha256(path.read_bytes()).hexdigest(),
                    source=f"https://finance.yahoo.com/quote/{symbol}/history/",
                )
            )
            print(
                json.dumps(
                    dict(
                        symbol=symbol,
                        rows=len(frame),
                        progress=f"{n+1}/{len(symbols)+2}",
                    )
                ),
                flush=True,
            )
        except Exception as exc:
            excluded.append(
                dict(symbol=symbol, error=type(exc).__name__ + ": " + str(exc)[:150])
            )
            print(json.dumps(excluded[-1]), flush=True)
    if "VFV.TO" not in frames or "XIU.TO" not in frames:
        raise RuntimeError("Required core and benchmark data unavailable")
    core = frames.pop("VFV.TO")
    benchmark = frames.pop("XIU.TO")
    expected = (
        xc.get_calendar("XTSE")
        .sessions_in_range(core.index[0], core.index[-1])
        .tz_localize(None)
    )
    if not core.index.equals(expected):
        raise RuntimeError("Core history is not complete on the exchange calendar")
    if benchmark.reindex(expected).Close.isna().any():
        raise RuntimeError("Regime benchmark history has missing sessions")
    scenarios = {}
    for fee in (0.003, 0.006):
        for exit_rule in ("TRAIL_4ATR", "FIXED_2R"):
            name = f"{exit_rule} | {fee:.1%} per side"
            scenarios[name] = simulate(
                frames,
                core,
                benchmark,
                sectors,
                replace(frozen, fee=fee, exit_rule=exit_rule),
            )
    scenarios["80% VFV / 20% cash"] = simulate({}, core, benchmark, sectors, frozen)
    report = jsonable(
        dict(
            created_at=now(),
            period=dict(
                start=str(core.index[frozen.warmup].date()),
                end=str(core.index[-1].date()),
            ),
            universe=sorted(frames),
            policy_snapshot=policy_snapshot,
            sectors={symbol: sectors.get(symbol, "Unknown") for symbol in frames},
            data=manifest,
            excluded=excluded,
            limitations=LIMITATIONS,
            scenarios=scenarios,
        )
    )
    report["validation"] = report_validation(report)
    (out / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (out / "report.html").write_text(render(report), encoding="utf-8")
    for name, result in scenarios.items():
        filename = (
            "trades-"
            + name.split(" | ")[0].replace("/", "-")
            + ("-stress" if ".6%" in name else "")
            + ".csv"
        )
        pd.DataFrame(result["trades"]).to_csv(out / filename, index=False)
    print(
        json.dumps(
            dict(
                output=str(out / "report.html"),
                scenarios={name: r["metrics"] for name, r in scenarios.items()},
                excluded=excluded,
            )
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
