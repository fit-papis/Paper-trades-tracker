# Feature map: market-workspace additions

Each planned item, where it lives, where its data comes from, and its status. Everything is information only;
nothing here places orders. "Free" data is Yahoo's delayed feed unless noted.

| # | Item | Where | Data | Status |
|---|---|---|---|---|
| 1 | Source, as-of time and fresh / stale / unavailable on market numbers | new `freshness.py`; key levels first | each module's own feed | Key levels done; other modules not yet |
| 2 | Key levels card: gamma regime, flip distance, wall corridor, level ladder, 7-day expected-move band | new `keylevels.py`, `levels.js`; extends `gex.py`; Tracker page rail | option chains (OI + IV, delayed), worked out at 9:00 | Done |
| 3 | Levels on the opening-range chart | extends `desk.js`, `candles.js` | as 2, plus desk rows | Done on the new Desk (`/workspace`, `orbchart.js`): line / candles, keyboard crosshair, text summary |
| 4 | ROOM TIGHT (wall closer than half the 1-day move) | new `tradectx.py`; options card | walls + ATM straddle | Done |
| 5 | Expected-move tag: STRETCHED / INSIDE EM | `tradectx.py` | previous close + 1-day move | Done |
| 6 | Gamma regime chip, read with the trend/chop chip | extends `liveapi.py`, `deskextra.js` | key levels + `regime.py` | Done (desk strip + per stock) |
| 7 | Badges: COUNTER-TREND / WITH LEAN, EXP TODAY | `tradectx.py` | SPY/QQQ vs VWAP and opening range | Done. Flow-based badges left out: options flow stays information-only |
| 8 | Pace notes on the held card: drawdown, air-pocket, press zone, time-stop; milestones, best %, time in trade | extends `held.py`, `deskextra.js` | held option at the bid | Done |
| 9 | Index lean timeline + reads | new `leanline.py`, `lean.js`; rules in `tradectx.py`; Live Desk card | SPY/QQQ 5-min bars | Done |
| 10 | Peak milestones per trade (fill-realistic) | extend `journal.py` / `plays.py` math | held-option bid path (recorded from now on) | Done: `tradepath.py`, `entryctx.py`, `tradestats.py` |
| 11 | Results stats with Wilson 95% CI, breakdowns | extend `insights.py`, `results.js` | journal + paths | Done: Results view, Wilson ranges, breakdowns, stop-cut-a-winner |
| 12 | Session recap at 4:05 | `recap.py`, `wsrecap.js` | journal + paths + SPY bars | Done (any past day too) |
| 13 | Command palette (Cmd-K, /) | `wspalette.js` on the new Desk (screens, any ticker's chart, Add a trade) | none | Done |
| 14 | Day strip for past sessions | `wsdays.js` + `/api/days` on Results and Recap (no Journal view on the new Desk yet) | journal | Done |
| 15 | Alerts drawer | `alertlog.py` + `wsalerts.js`, reads `trader/live_alerts.jsonl`; banner/spoken now logged | local log | Done |
| 16 | Add-a-trade form + CSV import | `tradeadd.py` + `wsadd.js`: closed long calls/puts into the journal, de-duplicated | user input (validated) | Done |
| 17 | Morning brief catalysts: earnings implied moves, next release | `briefcat.py` + `wsbrief.js` (#brief on the new Desk) | earnings dates + straddle | Done |
| B1 | New Desk page: guardrails, regime row, chart, signal and held cards, levels and watchlist rail | new `workspace.html`, `ws.js`, `wscards.js`, `orbchart.js`, `orbdata.py` | existing APIs + `/api/orb` | Done; old pages kept until approved |
| — | Live options tape, flow map, off-exchange prints, analyst ratings, short interest, AI chat | — | paid or out of scope | Skipped |
