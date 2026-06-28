# News-Sentiment Trading — Teaching Skeleton

A deliberately small, readable pipeline that ingests news, scores sentiment,
turns scores into trade signals, gates them through risk controls, and routes
orders to a broker. Built for **teaching**: every stage is a swappable
interface with an offline "mock" implementation and a "real" adapter, so a
whole class can run it with no credentials and no live data on day one.

```
  feeds.py      scoring.py      signals.py       risk.py        execution.py
 ┌────────┐    ┌──────────┐    ┌──────────┐    ┌─────────┐    ┌───────────┐
 │  News  │ -> │ Sentiment│ -> │  Signal  │ -> │  Risk   │ -> │  Broker   │
 │  Feed  │    │  Scorer  │    │Generator │    │  Gate   │    │           │
 └────────┘    └──────────┘    └──────────┘    └─────────┘    └───────────┘
   Mock /        Lexicon /      dedup +          caps +         Paper sim /
   Bloomberg     FinBERT        threshold +      loss limit +   Alpaca
                                conflict net     kill switch
```

## Install

Pull it straight from GitHub (replace the URL with your repo):

```bash
pip install git+https://github.com/YOUR_ORG/news-trading-teaching.git
```

In a Jupyter notebook, the same thing in a cell:

```python
%pip install git+https://github.com/YOUR_ORG/news-trading-teaching.git
```

To update later, force a fresh copy (pip caches git installs):

```bash
pip install --upgrade --force-reinstall git+https://github.com/YOUR_ORG/news-trading-teaching.git
```

Optional extras: `[finbert]` (transformers + torch), `[alpaca]` (live/paper
broker), `[notebook]` (jupyter, pandas, matplotlib). e.g.
`pip install "news-trading-teaching[finbert] @ git+https://github.com/YOUR_ORG/news-trading-teaching.git"`.
Bloomberg's `blpapi` is not on PyPI — install it from Bloomberg's own index on
the terminal machine.

## Use it (offline, zero setup)

In a notebook or any Python session — the sample news tape ships inside the
package, so nothing needs to be in your working directory:

```python
import news_trading as nt

result = nt.run_backtest()      # replays the bundled tape, prints a PnL summary
result["pnl"]                   # the summary as a dict
result["portfolio"].positions   # inspect the resulting positions

nt.run_stream_demo()            # live-style mock stream (dry-run, no PnL)
```

From the command line:

```bash
python -m news_trading            # runs the bundled backtest
news-trading-backtest             # same, via the installed console script
```

A ready-to-run notebook is in [`examples/quickstart.ipynb`](examples/quickstart.ipynb).

Everything above is **standard-library only** — no Bloomberg, no Alpaca, no API
keys, no heavy ML libraries.

## Package layout

```
src/news_trading/
  __init__.py        public API (everything below is importable from `news_trading`)
  feeds.py           NewsFeed: MockNewsFeed, ReplayNewsFeed, BloombergNewsFeed
  scoring.py         Scorer: LexiconScorer, FinBertScorer
  signals.py         SignalGenerator (dedup, threshold, conflict-netting)
  risk.py            RiskManager (caps, daily-loss kill switch)
  execution.py       Broker: PaperBroker, BacktestBroker, AlpacaBroker
  prices.py          Clock + PriceModel (Synthetic / Csv) — look-ahead-safe
  portfolio.py       Portfolio (PnL net of costs)
  engine.py          TradingEngine wiring + SizingPolicy
  runners.py         run_backtest(), run_stream_demo() — notebook-friendly
  data/sample_tape.jsonl   bundled news tape (located via sample_tape_path())
examples/quickstart.ipynb
```

## The five stages

| File | Interface | Mock (classroom) | Real (production) |
|------|-----------|------------------|-------------------|
| `feeds.py` | `NewsFeed` | `MockNewsFeed`, `ReplayNewsFeed` | `BloombergNewsFeed` (BLPAPI) |
| `scoring.py` | `Scorer` | `LexiconScorer` (no deps) | `FinBertScorer` (transformers) |
| `signals.py` | `SignalGenerator` | same for both | same for both |
| `risk.py` | `RiskManager` | same for both | same for both |
| `execution.py` | `Broker` | `PaperBroker`, `BacktestBroker` | `AlpacaBroker` (paper/live) |

Two more modules support backtesting:

| File | What it does |
|------|--------------|
| `prices.py` | `Clock` + `PriceModel` (`SyntheticPriceModel`, `CsvPriceModel`). The clock-bound design makes look-ahead bias structurally impossible. |
| `portfolio.py` | `Portfolio` — signed-position average-cost PnL, **net of slippage and commissions**, with an end-of-run summary. |

`engine.py` wires them together and owns the sizing policy (how a signal's
strength becomes a dollar amount). `runners.run_stream_demo()` builds the live-stream components;
`runners.run_backtest()` builds the replay/backtest components.

## Backtesting and look-ahead bias

`run_backtest()` replays the bundled `sample_tape.jsonl` (a timestamped JSONL tape) through
the same engine. The mechanism that prevents cheating:

- A single `Clock` holds the current simulation time.
- The engine advances the clock to each story's timestamp, **in order, never
  further** (moving backwards raises — it catches an unsorted tape).
- Every price lookup is "the price as of the clock." A price model cannot return
  a future price because the only time it knows about is the clock.

So a student literally cannot mark a position at tomorrow's close to flatter a
backtest — there is no API for it. With `CsvPriceModel`, asking for a price
before any bar exists raises; asking mid-stream returns the last bar at-or-before
the clock and the future bars are invisible.

**The synthetic prices are news-independent on purpose.** `SyntheticPriceModel`
is a seeded random walk unrelated to sentiment, so the default backtest's net
PnL trends negative — slippage is a certain cost while price moves are zero-mean.
That is the intended lesson: *costs are certain, edge is not.* This harness
proves the mechanics work; it cannot prove a strategy has edge. For an honest
backtest, drop in `CsvPriceModel` with **real** historical prices for your
universe.

## Suggested teaching progression

1. **Run the mock pipeline.** Read the log. Find where de-dup, the threshold,
   and conflict-netting each suppress a trade. (They all fire in the default
   tape — match each log line to the rule that produced it.)
2. **Break the risk layer on purpose.** Lower `max_positions` or `max_capital`
   in the `RiskLimits` you pass and watch `REJECT` lines appear. Try to send an order that
   slips past the caps — you shouldn't be able to.
3. **Swap the scorer.** Replace `LexiconScorer` with `FinBertScorer`
   (`pip install transformers torch`) and compare where the two disagree.
   The lexicon's failures on finance phrasing are the lesson.
4. **Backtest before believing anything.** Run `nt.run_backtest()` (or `python -m news_trading`) and
   read the PnL summary. Note that net PnL is negative and trace why: slippage
   is a guaranteed cost (`slippage paid` line) and synthetic price moves are
   zero-mean. Then record a longer tape and replay it. Measure whether signals
   predict the *next* price move **after** costs — and remember the default
   prices are synthetic, so swap in real ones (`CsvPriceModel`) for a real test.
5. **Try to introduce look-ahead bias — and fail.** Attempt to mark a position
   at a future price. There is no API that lets you; the clock won't go there.
   Understanding *why* is half the point of the exercise.
6. **Go to paper trading.** Wire in `AlpacaBroker(paper=True)` with paper keys,
   set `dry_run=False`, and run for weeks. Only ever discuss live capital after
   that, within the modest license limit.

### Suggested exercises

- **Plug in the full Loughran-McDonald dictionary** in `scoring.py` and compare
  with the toy word list.
- **Improve the risk manager.** It currently tracks *gross* notional per ticker
  and never decrements on closing trades — a deliberate simplification. Make it
  track signed exposure and reduce on closes, and add a test that a close frees
  up capacity. (You'll see the effect immediately in the backtest, where a
  short followed by a buy currently gets rejected on the gross cap.)
- **Record a real tape** of historical headlines you're licensed to store, and a
  matching `prices.csv`, then run an honest backtest with `CsvPriceModel`.
- **Add a PnL-over-time plot** by snapshotting `portfolio.summary()` each step.

## The lessons that matter most

- **You are slow.** By the time a retail path reads a headline, runs NLP, and
  routes an order, faster systems may have already moved the price — the news
  is partly priced in. No amount of clever signal logic fixes a latency
  disadvantage. The honest edges left for a slower system are things like
  under-covered names or longer holding horizons where milliseconds stop
  dominating. Have students articulate *why* their signal isn't already priced
  in before they trust it.
- **Costs decide everything.** Slippage and fees turn many "profitable"
  backtests into losers. Measure net of costs, always.
- **Backtests lie by default.** Overfitting to historical news and look-ahead
  bias (scoring a story with information that arrived after it) are the usual
  culprits. The replay feed makes look-ahead easy to reason about — keep
  timestamps honest.
- **Risk controls are first-class.** They have their own tests and students
  should try to break them. A bug in an automated trader loses money faster
  than a human can react.

## Going live (the parts that are policy, not code)

- **Bloomberg data license.** This skeleton assumes your license permits API
  news and automated-trading use up to a modest capital limit. Keep usage
  inside that limit, and don't redistribute or store data beyond what the
  license allows.
- **Paper first, for a long time.** Months, not days. The gap between a good
  backtest and live profitability is large and mostly made of costs, slippage,
  and alpha decay.
- **Live is a deliberate switch.** `AlpacaBroker` defaults to the paper
  endpoint; `dry_run=True` is the engine default. Flipping either should be a
  reviewed decision, never an accident.

## The news tape format (`sample_tape.jsonl`)

One JSON object per line (blank lines and `#` comments allowed):

```json
{"timestamp": "2024-05-01T13:30:00Z", "tickers": ["AAPL"], "headline": "...", "body": "...", "source": "SAMPLE"}
```

`ReplayNewsFeed` sorts by `timestamp` and replays in order, carrying each
story's **original** time into the pipeline. Set `speed > 0` to pace replay
against the wall clock (e.g. `speed=60` replays an hour of tape per minute).

## Dependencies

- Core skeleton: **standard library only**.
- `FinBertScorer`: `pip install transformers torch`
- `AlpacaBroker`: `pip install alpaca-py` (+ API keys)
- `BloombergNewsFeed`: `pip install blpapi` (+ terminal running on the machine)

---

*This is system-design teaching material, not investment advice.*
