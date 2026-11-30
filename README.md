# Trader Tracker

One command line and one dashboard over the 11 Day-trade-skill tools in `~/.claude/skills/trader-*`.
It scans, watches, plans, sizes, checks and alerts. **It never places an order.** Orders go through
`trader-broker` in the Claude chat, and only after a risk PASS, your typed yes and Claude's Allow once card.
Paper trading until you change `"paper"` yourself.

Education and tooling, not financial advice. Most day traders lose money; these rules keep losses small, they don't make trades win.

## Setup (new computer)

Needs Python 3 and macOS (alerts use macOS notifications). Free data from Yahoo; no account keys needed.

```bash
git clone https://github.com/vish-labs-trading/Trade-track-flow.git trader-tracker && cd trader-tracker
cp -R skills/trader-* ~/.claude/skills/          # the 11 trader skills the app runs
mkdir -p trader && cp examples/trader/*.json trader/   # then edit trader/config.json: your budget and limits
pip3 install --require-hashes -r requirements.txt   # live price stream for the Live Desk (hash-checked)
git config core.hooksPath .githooks              # blocks commits with keys or your trading data
python3 track.py app                              # opens http://127.0.0.1:8765
```

Your own `trader/` folder (trades, journal, budget, alerts) is never uploaded: `.gitignore` keeps it local.
Information only: nothing here places orders. See SECURITY.md for how the app is protected.

## The interactive app (start here)

```bash
cd ~/trader-tracker
python3 track.py app
```

It opens http://127.0.0.1:8765 in your browser (only your computer can reach it). Leave the Terminal window open; Ctrl+C stops it.

Everything fits on one screen: your day on the left, signals in the middle, output and tools on the right.

- **Signal board** (middle): one colored tile per stock on your focus list, your watchlist, your plan and anything you hold.
  Sorted with SELL and BUY first. Click a tile (or use ← →) for its chart. Refreshes every 30-60 seconds while the market is open.

  | signal | means |
  | --- | --- |
  | **BUY** (green) | a 5-min bar closed above the opening-range high, price is above VWAP, within your 1% chase limit, inside the entry window. Plan it before buying |
  | **CHASE** (orange) | it broke out but already ran past the chase limit. Don't buy it up there |
  | **WAIT** (gray) | range still building, price inside the range, outside the entry window, or a failed breakout |
  | **AVOID** (red outline) | closed below the range low and is under VWAP. No longs (it never means "short it") |
  | **HOLD** (blue) / **SELL** (red) | for a stock you hold: SELL when the stop, target or flat-by time is reached |

  Each tile shows **buy vs sell flow** (share of the last 30 minutes' volume on up bars vs down bars) and a **momentum** score
  (range position, VWAP, flow, volume; not the odds of winning). The chart shows candles, the opening-range band, VWAP,
  trigger / chase limit / stop / target lines, BUY markers, volume colored by flow, and net flow for the day, plus the checklist behind the signal.
- **Watchlist**: click **☰ Watchlist** and paste your list in any format: a clean list, a tweet, notes with prices.
  Pick **Today**, **This week** (through Friday) or **Keep** (until you remove it). It previews what it found before adding.
  Up to 25 tickers; day and week entries drop off by themselves, and adding one again only ever extends its date.
  How it reads text: `$nvda` always counts; `NVDA` in caps counts if it's a real ticker (or a common ETF like SPY);
  lowercase only on a line of nothing but tickers (`nvda, tsla and amd`). Words that are also tickers (IT, ON, ALL, AI, CAN...)
  need a `$`. A line with one ticker and more words becomes that ticker's note, shown on its chart.
  Terminal: `python3 track.py monitor paste --for week < list.txt` (or `--text "..."`; `--dry-run` previews),
  `monitor add NVDA --for day`, `monitor remove NVDA`, `monitor list`, `monitor clear`. `python3 track.py signals` prints the board as JSON.
  Or paste the list to Claude in chat and say "add these for the week".
- **Signal alerts**: a pop-up and desktop notification when a tile turns BUY or SELL.
- **Your trading day**: 7 steps that follow the New York clock. The blue one is where you are now; click any step to open it.
- **Output**: each tool's output streams in as it runs, color-coded (green PASS/TRIGGERED, red BLOCK/CHASE), with a plain-language "Reading this output" box.
- **Countdown** at the top: minutes until entries open, last entry, flat-by.
- **Auto-watch**: checks alerts and breakouts every 5 minutes while the market is open, with a pop-up and a desktop notification.
- **Practice mode**: pick a recent day and time and step through it with **+5 min & check**, on real bars. It uses a separate copy in `practice/`, so your real files are untouched. Try 10:05, then step forward until something triggers.
- Forms to log an idea from X, log a past trade, and check earnings.
- Tabs on the right: Output, the Live board (limits, plan, odds, ticket, alerts, journal, news), and the forms.

The app can't place orders. Placing still happens in Claude ("place order 1"), with your yes.

## Live breakout notifications (instant, free)

While `python3 track.py app` is open (or `python3 track.py live` in its own Terminal), the tracker streams real-time
prices from Yahoo's live quote stream (free, no account) for every stock on your board: watchlist, focus list, plan.
You get a Mac notification:

| notification | when |
| --- | --- |
| **crossing** (soft sound) | the live price just went over the breakout level. Open the trade card and get ready |
| **BUY signal** (loud, Glass sound) | the 5-minute bar closed over the level and VWAP, inside your entry window. Seconds after the close |
| **fell back** | it dropped back under the level before the bar closed. Stand down |
| **past your chase limit** | after a BUY, price ran too far. Don't buy up there |
| **locked** | it broke out, but your bad-day lockout is on |
| **SELL** (loud, Basso sound) | a stock you hold hits your stop or target live, or it's flat-by time (15:55) |

**Pre-market.** Each stock's tile shows its pre-market gap, high and low (4:00-9:30 ET; Yahoo has no
pre-market volume). At 9:00 on weekdays you get one notification naming the biggest gaps, and after the open
you're pinged once when a stock moves up through its pre-market high. `python3 track.py premarket` prints the
table (`--notify` also sends it). Info and levels only: entries still wait for 10:00.

`python3 track.py live --test` sends a sample. No notification? System Settings > Notifications > Script Editor > Allow.
The stream is unofficial: if it drops, the tracker reconnects and the app's normal (delayed) alerts keep working.
Notifications only; nothing is ordered. Every alert is also logged in `trader/live_alerts.jsonl`.

## Live Desk (big-screen alerts)

Click the **Live Desk** tab at the top of the tracker (or open http://127.0.0.1:8765/desk on its own). Each stock on your board gets its own
"agent" panel showing the live price, a tick chart with your trigger, VWAP, pre-market high, stop and target lines, how far
it is from the trigger, and a one-line note on what it is waiting for. A BUY or SELL takes over the whole screen until you
click **Got it** (or press Esc). A SELL always jumps ahead of a BUY. Smaller alerts (crossing, faded, chase, pre-market high)
pop up in the corner, and everything is logged in the alert feed on the right. **▶ Demo** plays a made-up 75-second session
so you can see it work while the market is closed. Information only: it never places an order.

**Candles.** Each card shows today's candles (pre-market from 4:00, shaded) with a **5m / 15m** switch at the top. The candle that is still forming (outlined) moves with every live tick, about once a second. Lines and right-edge tags show your **trigger**, **buy limit** (the most to pay, 1% over the trigger), **stop loss**, the **sell limit range** (green band, from 1.5R up to the 2R target), VWAP and the pre-market high. For a stock you hold it shows your entry, stop and sell range instead. The same numbers are in big boxes under the chart. Candles come from Yahoo through `/api/candles` (read at most every 15 seconds); before 9:30 the trigger isn't set yet, so those boxes show dashes.

**Options on each card.** Under the stock levels, every watched stock shows the call and the put the options card would pick (weekly, same rules as the trade card). Each row has the stock trigger (calls: a 5-min close **over** the range high; puts: a 5-min close **under** the range low and VWAP), the option **BUY LIMIT**, **SELL** at your take profit (+30%: sell half), then a quarter of the original at every +25% more (+55%, +80%, +105%…), trailing the rest 15% and **STOP** at −15%. Yahoo's option prices lag, so the desk reads them once a minute (`/api/desk-options`) and in between estimates the option from the live stock price with the contract's delta (≈). Before the trigger fires, the buy limit is the estimate at the trigger price. The put side alerts too: **PUTCROSS** heads-up and a loud full-screen **BUY PUT** on the close (`livealert.on_put_*`).

**Indexes.** Type SPX, NDX, RUT or XSP (VIX too) like any ticker; Yahoo files them as ^SPX etc., and `bars.yahoo_symbol` does the swap for charts, options and the live stream. Yahoo has no volume for indexes, so their VWAP is an equal-weight average of the bars.

**Today strip.** Under the tracker's header: your rules, trades used, loss so far against the $300 cap (bars turn amber, then
red), P&L, a losing-streak warning, the lock, and the next market event. **My results** splits your journal by call vs put,
time of day and trade number of the day, with your worst losing streak, deepest drawdown and the signals you skipped.
The ◐ button switches light / dark / auto (the Live Desk stays dark). Keys: **D** Live Desk, **T** Tracker, **F** Options
flow, **1** / **5** 15-min / 5-min charts on the desk, **Esc** closes, **?** lists them. `python3 track.py today` and
`python3 track.py insights` print the same in the terminal.

**Options you hold.** Press **I bought this** under an option row and type your Robinhood fill. A live card then shows
profit now, paid / now / stop (−15% until your first sell, then trailing 15% under the best price), a bar toward the next
sell step, time left before flat-by and what you've banked. It warns at the stop, at a sell step and 10 minutes before
flat-by. **I sold some** records sells; the position closes when none are left. Saved in `trader/held_options.json`.

**Context chips** on each card: relative volume (RVOL, today vs the last 4 sessions at the same time), strength vs SPY and
QQQ, the expected move priced into the weekly straddle, and IV with its rank (needs 20 market days of history; IV is only
saved between 9:45 and 15:45). Off-hours numbers say "last quotes". Option rows show the **bid/ask spread** (amber over 10%:
you lose that much just getting in and out), **decay $/hr** and IV. **Skip it** on a BUY card logs the signal you passed
on; My results later shows whether the skip cost you.

**Countdown and events.** Each card shows how long until the 5-min candle closes. The header flags Fed days, CPI, jobs
reports, early closes (flat-by moves to 12:55) and holidays; add your own in `trader/events.json`
(`[{"date": "2026-12-09", "time": "14:00", "kind": "fed", "label": "Fed decision"}]`).

**When something breaks.** The live dot turns red and you get a notification after 60 seconds without prices (and again when
they're back). **DATA DELAYED** means Yahoo asked us to slow down; requests pause 30 s, doubling up to 5 min. The **Health**
page (http://127.0.0.1:8765/health or `track.py health`) shows live prices, Yahoo, cached data, FileVault, folder privacy,
the key, the last backup, the package check, recent warnings and the change log. At 9:00 each market day the app backs up
`trader/` (kept 14 days in `~/Library/Application Support/trader-tracker/backups`), runs a self-test (`track.py selftest`)
and, once a month, checks its package against osv.dev. `"notify_privacy": true` in `trader/tracker.json` leaves tickers and
prices out of notifications.

**What kind of day it is.** Two more chips on each card: **15m ▲ up / ▼ down** (the last finished 15-minute close against
its 20-bar average: a call wants it up, a put wants it down) and, after 10:30, **TREND DAY**, **normal day** or **CHOP DAY ·
skip or size down** (the first hour's range against the last few days', and how many times price crossed VWAP). A stock
trading at 2× its usual volume or more gets a **VOLUME SPIKE** chip and is listed at the top of the desk next to the **sector
board** (12 sector funds against SPY today, strongest first, read every 2 minutes from `/api/sectors`).

**Spoken alerts.** BUY CALL, BUY PUT, SELL and "don't chase" are also said out loud with the Mac's built-in voice ("N V D A,
buy call"). Turn it off with `"speak_alerts": false` in `trader/tracker.json`; with `notify_privacy` on it says "a stock".

**Focus mode.** While you hold an option the desk shows only that stock (its chart, stop and next sell step) and hides the
other cards, the feed and the tape. **Show all stocks** in the header turns it off (remembered in this browser).

**Strike chooser.** **Compare strikes** under an option row puts three contracts side by side, delta about 0.35, 0.50 and
0.65: price, how many contracts fit your $1,000 and the % stop, cost and loss at the stop, what a 1% stock move earns (before
time decay), spread and open contracts. Lower delta is cheaper and buys more contracts, but needs a bigger move.

**Contract count.** Every option row says how many contracts to buy within your max cost and max loss, the cost, and the
loss at the −15% stop, or warns when not even one fits.

**Morning brief.** The **Morning brief** button on the tracker (highlighted from 4:00 to 11:00) shows today's market events,
your rules for the day, and each board stock's pre-market gap and range with yesterday's high, low and close, biggest gap
first (`/api/brief`).

## Habits: what lasting traders do

`python3 track.py habits` (and the Live board card) scores eight habits from your journal: expectancy, risk a trade
(capped at `max_risk_pct` of the budget, 7.5% = $150), cutting losers, pressing winners (sell half at +30%, a quarter more every +25%, trail the
rest from breakeven), journaling, sitting out bad days (locked after 2 losses or the daily cap; `track.py sitout`),
your 1-2 setups (`my_setups`), and dealer positioning (`track.py gex NVDA`: call wall, put wall, gamma flip, an
estimate from open interest). Trade cards hide the order steps until the "Before you buy" checklist passes.

## Price data: Yahoo first, London Strategic Edge for backup and history

Live bars come from Yahoo first: its highs and lows match what your broker shows. With an LSE key saved:

- **Backup:** if Yahoo fails or refuses (it often does when busy), LSE answers that request, for the app and for
  trader-entry, trader-exit, trader-alerts, trader-timemachine and trader-news' price moves. Nothing goes blank.
- **Long history:** days older than Yahoo's ~60 days of 5-minute bars come from LSE, so practice mode, replays
  (`entry.py check NVDA --now "2026-02-17 10:45"`), trader-exit and copy-trade scoring work on any past day.

```bash
python3 track.py lse key      # paste the key from the LSE dashboard (API & WebSocket > API keys); input is hidden
python3 track.py lse status   # checks the key and pulls SPY's 5-min bars (--symbol NVDA for another)
```

The key lives in the macOS **Keychain** (item "trader-tracker"; `track.py keychain status` checks it, `track.py keychain import`
moves an old `~/.config/trader-tracker/lse_key` file in), or set `LSE_KEY` instead. `TRADER_DATA=yahoo`
turns LSE off. Things to know about LSE's bars: volume is about a third of the consolidated total (fine for
ratios, wrong for fixed volume filters, so the scanner stays on Yahoo), about 1-3% of bars have a stray high or low
Yahoo filters out, and its own daily candle includes after-hours, so daily bars are built from 9:30-16:00 bars.
News, SEC filings, Pelosi trades and the options chain still come from where they did.

**Cool-down and give-back lock.** After a losing trade, no new entry for 15 minutes (`cooldown_after_loss_min`); the desk
shows **COOL-DOWN · until 10:47**. Once you were up $150 or more on the day (`giveback_lock_peak_usd`) and gave back half of
it (`giveback_lock_share`), the day locks: keep what's left.

**Reason before, grade after.** **I bought this** asks for one line on why (the setup), **I sold some** asks for a grade:
A followed the plan, B mostly, C broke a rule. When the last contract is sold the trade goes into your journal by itself
(with the reason and grade), so the limits, cool-down and give-back lock count Robinhood trades too. From the terminal:
`journal add … --why "ORB over 182" --grade A`, `journal grade <id> B`, `journal list`.

**My results charts.** A P&L calendar (each weekday tinted by how much you made or lost) and the running total with every
drawdown shaded, plus results by grade. **Setups tested** runs the opening-range breakout against a VWAP reclaim (two closes
under VWAP, then one back over; the mirror for puts) on about 60 days of 5-minute bars for your watchlist, with your entry
window, chase limit and option exits. The option's move is an estimate (stock move × 25, `setup_test_leverage`), so use it to
compare the two setups, not as a forecast. Terminal: `python3 track.py setups [--symbols SPY,QQQ] [--leverage 25]`.

**Friday review.** **Week review** (highlighted on Fridays, or `python3 track.py review`): the week's P&L and win rate, best
and worst trades with their reasons, rules broken (entered outside 10:00-15:30, chased over 1%, stop slipped, graded C, over
3 trades a day), skips that cost you, and one thing to repeat next week.

## Your rules (`trader/config.json`)

| rule | value | why |
| --- | --- | --- |
| budget | $2,000 | paper money first |
| max loss a trade | $100 (stocks) | the stop decides the share count |
| max daily loss | $300 | three full losses and you're done for the day (option trades count too) |
| trades a day | 3 | you said 3-5; start at 3, raise `max_trades_per_day` to 5 later if the journal earns it |
| no entries before | **10:00** | skips the opening pop/drop. You weren't sure yet: the journal will show you, see below |
| no entries after / flat by | 15:30 / 15:55 | no overnight holds |
| reward:risk at least | 1.5 | default target is 2R: take profit at twice what you risk |
| opening range | 30 min (9:30-10:00), in `trader/tracker.json` | matches the 10:00 window |
| chase limit | 1.0% over the trigger, in `trader/tracker.json` | blocks the "got in after it already ran" trade |
| options: max a trade | $1,000 (`max_option_order_usd`) | caps what one option trade costs; no dollar max loss (`max_loss_per_option_trade_usd: null`) |
| options: stop / take profit | −15% / +30% off your limit (half), then ¼ more every +25% (`options_scale_step_pct`, `options_scale_step_share`), in `trader/tracker.json` | set on the option's own price, so the card shows the exact dollars at each; 30/15 = 2 R:R on the first sell, over your 1.5 |
| options: earnings | skip any contract that expires after an earnings report (`options_block_earnings` in `trader/tracker.json`) | the option prices in the move, then loses it right after (IV crush) |

## Daily routine

All commands run in Terminal from the tracker folder:

```bash
cd ~/trader-tracker
```

| when (New York time) | command | what it does (skills used) |
| --- | --- | --- |
| before 9:30 | `python3 track.py morning` | clock, full-market scan, focus list of 8, news, Pelosi filings, last quarter's earnings, opens dashboard (alerts, scanner, news, pelosi, analyst) |
| 9:30-10:00 | nothing | hands off. The opening range is building |
| 10:05+ | `python3 track.py orb` | which focus charts closed above their 30-min range (scanner) |
| when one triggers | `python3 track.py plan TSLA` | entry -> chase check -> stop + 2R target -> 10,000 replays -> shares -> risk PASS/BLOCK -> 3 alerts -> ticket (entry, exit, timemachine, budget, risk, alerts, broker) |
| to place it | in Claude: "place order 1" | trader-broker shows the ticket, asks your yes, Claude's card asks again |
| while open | `python3 track.py watch` | alerts, entries, followed ideas, rebuilds dashboard |
| after the close | `python3 track.py journal sync` then `journal stats` | your timing report |

Hands-free watching: in Claude Code, from `~/trader-tracker`, run
`/loop 5m python3 track.py watch`. It watches and alerts; it never orders (nobody is there to say yes).

## Accounts you copy (@example_copier)

X doesn't let tools read posts without its paid API, so you paste them in. In the app, open the **Accounts I copy** tab:

1. Click **Open their profile on X**, copy a post's text.
2. Paste it, set **Posted at** to the time on the post (New York time), click **Log this post**.
3. Click **Score this account** any time.

Each $TICKER becomes a call: LONG (a buy), EXIT (closes their earlier buy), WATCH (an idea, never scored).
It records the market price when they posted and how far it has moved since, so you can see when you'd be chasing.
The scorecard shows how often their buys were up 1 and 5 days later, the average move, whether their own target or
stop came first, and their result when they posted an exit. Options posts are tracked as the stock (your config
doesn't trade options). A handful of good calls can be luck: look for 20+ before trusting a record.

Terminal version: `python3 track.py account paste @example_copier --posted "2026-10-27 09:41" --text 'Starter in $NVDA @ 218.5, stop 214'`
then `python3 track.py account score`.

## Daily levels from an account you follow

Set the account once in `trader/tracker.json`: `"callouts_handle": "@their_handle"` (or pass `--handle`).

He posts the day's levels in shorthand. Paste them as they are: in the app click **📣 His levels**, or in Terminal
`python3 track.py callouts paste < posts.txt` (`--dry-run` previews, `--replace` replaces today's set).

| he writes | it reads |
| --- | --- |
| `coin 143 151 under 129` | over 143 → 151 · under 129 |
| `amd ... 509 532 under 452 is 391 ... if rils 581` | over 509 → 532 · under 452 → 391 · stretch 581 |
| `mu 891 up 832 doens` | over 891 · under 832 |
| `pltr 151 132` with PLTR at 178 | both are under the price: under 151 → 132 |
| `stx 652 BUT ONLY works if sndk up 100` | over 652, only on while SNDK is up $100 on the day |
| `net love 300 at under 2` | likes the 300 strike for $2 or less |
| `election today` | a market note (shown above the board) |

The ticker must be the first word (typos like `snkd` are fixed). Numbers more than 35% from the price
(ratios, minutes, P/E math) are ignored. Levels are saved per day in `trader/callouts.json` and only today's show.
His tickers join the board for the day with his line on each tile (OVER / UNDER / BETWEEN), his levels as blue
dotted lines on the chart, and a pop-up when price crosses one. They never turn a tile BUY: your own rules still decide.
`python3 track.py callouts check` prints where each one stands.

## Ideas from people you follow on X

There's no free X API, so you type ideas in when you see them:

```bash
python3 track.py follow add @handle NVDA "breakout over 220"
python3 track.py follow check      # chasing / waiting / triggered / expired
python3 track.py follow list       # per account: ideas, chases, triggers
```

It saves the price when you logged it. If the stock is already up more than 1% when you check, it's
marked **chasing**. Followed tickers join tomorrow's focus list and go through the same rules as any other trade.

## Finding out when you trade best

Log your past trades (from any app) so the journal can show where your losses come from:

```bash
python3 track.py journal add TSLA --date 2026-10-20 --entry-time 9:34 --entry 371.20 --exit 366.10 --qty 3 --stop 368 --trigger 367.50
python3 track.py journal stats
```

You get average R by entry time (9:30-9:45 vs 10:00-10:30 and so on), how far over the trigger you
filled, stops that slipped, and days over your trade limit. Use it to decide on 9:45 vs 10:00 vs 10:30.

## Sessions: opening hour, midday, power hour

The signal board, **Plan it** and the Trade card use the setup for the time of day (tracker/sessions.py):

| session | New York | trigger (a 5-min close above it, above VWAP) | stop |
| --- | --- | --- | --- |
| Opening hour | 9:30-10:30 | the first 5-min bar's high | the middle of that bar |
| Midday | 10:30-15:00 | the first 30 minutes' high | the middle of that range |
| Power hour | 15:00 to `no_entries_after` | the day's high set before 15:00 | the tighter of VWAP and the 14:30-15:00 low |

The opening hour also names the gap from yesterday's close and whether price holds above the open. Your rules still
decide when you may enter: with `"no_entries_before": "10:00"` opening-hour plans before 10:00 are analysis only.
`python3 track.py plan SOFI --session power` forces a session.

## 5-min and 15-min

Every signal also gets a 5-minute and a 15-minute read (tracker/timeframes.py; 15-min candles are built from
the 5-min ones): trend (close vs EMA 20, EMA 9 vs EMA 20), RSI(14), and head-and-shoulders patterns. An
**inverse head and shoulders** is bullish: three lows with the middle one lowest; the buy is a close above the
neckline through the two bounce highs, and the target adds the head's depth on top. A **head and shoulders** is the
bearish mirror. The detail chart has a **5 min / 15 min** switch and draws the neckline in purple; Plan it and the
Trade card print both timeframes and whether they agree. Regular-hours bars only, so a pattern that starts
pre-market can show on 5-min but not 15-min.

## Other commands

`python3 track.py status` · `python3 track.py earnings AAPL KO` · `python3 track.py dashboard`
· replay any past time: `python3 track.py --now "2026-10-27 10:36" plan AAPL`

## VIX correlation (how a ticker moves with fear)

Every board tile has a **VIX** line, and the header shows the VIX **live** (● dot; refreshed about once a
minute with the board, Yahoo may lag a few minutes) and its mood (under 13 calm, 13-20 normal, 20-30
nervous, 30+ fear). If the live fetch fails it falls back to the last close; practice replays show that day's close. Pick a tile for the detail box: 20- and 60-day correlation and
the typical move on a day the VIX jumped 10%.

```bash
python3 track.py vix                  # everything on today's board
python3 track.py vix TSLA NVDA DUK    # or name tickers; --json for raw numbers
```

It is the correlation of daily % changes, matched by date: -1 = moves opposite the VIX (a VIX spike hurts
it most), 0 = unrelated, above 0 = rises with fear. Correlations use only finished days (so practice replays can't
see ahead); those daily bars (`^VIX` from Yahoo) are cached per day. It describes the past and never changes a
BUY/SELL signal. Code: `tracker/vix.py`, tests: `tests/test_vix.py`.

## Placing trades

**Robinhood (you place it).** After **Plan it**, the **Trade card** tab opens with one answer at the top: green
**GO** (passed every rule) or red **DON'T PLACE** with the reason. Below it: the stop / buy / target ladder with the
dollars you lose or make, then the four Robinhood orders in tap order (limit buy, stop loss, take profit, out by
15:55) with a **Copy** button on every price and share count, and a box to tick off each step. The card also says the
price above which you skip the trade (the chase limit). The take-profit is an alert, not an order (Robinhood holds your
shares for the stop order), so when it rings, cancel the stop and sell. Enter your fill and click **I bought it** on
the card, and **I sold it** in step 6, so today's trade count, the daily loss limit and the journal include it.
Terminal: `python3 track.py ticket` (the card; `--json` for the app), `robinhood ticket`, `robinhood bought --price 346.70`, `robinhood sold --price 350.10`.

**Options (calls and puts, weekly or LEAPS).** On the Trade card tab, switch **Stock / Calls / Puts** and
**Weekly / LEAPS**. It uses the stock you planned, or the tile you picked. Calls follow a BUY breakout; puts follow an
AVOID breakdown (stop at the range midpoint, target 2R lower). It shows three contracts picked by delta (weekly about
0.60 / 0.50 / 0.35, LEAPS 0.80 / 0.70 / 0.55) with cost, delta, theta a day, IV, spread and open interest, and what
each is worth if the stock hits your stop or target. Then come the Robinhood steps with Copy buttons; your exits
follow the stock price. Contracts are sized to your max loss a trade and max order. It warns when earnings land
before expiry (IV crush). The chain comes from Yahoo's free, delayed endpoint and the greeks are Black-Scholes
estimates; live only, so not in practice mode. Your rules still apply: with `"allow_options": false` in
trader/config.json the card says DON'T PLACE. Terminal: `python3 track.py options STX --kind put --style leaps`.

**Paper option orders (Alpaca).** On the Options card, **Propose paper order** writes the contract as a limit
`buy_to_open` order, runs trader-risk (options count x100: cost and max loss are contracts x price x 100; option
entries must be day limit orders; no writing options), sets trader-alerts at the stock's stop and target, and shows
the ticket. Then say "place order 1" in Claude: Claude calls `place_option_order` only after your yes and your
Allow once. Terminal: `python3 track.py option-order SOFI --kind call --style weekly [--contract OCC] [--qty N]`.
Needs `"allow_options": true` and `mcp__alpaca__place_option_order` on the **ask** list in ~/.claude/settings.json.

**Alpaca (Claude places it, after your yes).** One-time setup is in the next section. Then say "place order 1" in Claude.
Alpaca's order, cancel and close tools are set to always ask you (`~/.claude/settings.json`), and its options,
crypto and close-everything tools are blocked.

### Alpaca one-time setup (paper account)

1. Sign up at https://alpaca.markets, open the **Paper** account (top-left switcher), and generate API keys there.
2. In your own Terminal (not inside Claude, so the keys never enter the chat), paste this. It asks for each key without showing it:

```zsh
read -s "K?Alpaca PAPER key: "; echo; read -s "S?Alpaca PAPER secret: "; echo
claude mcp add alpaca --scope user -e ALPACA_API_KEY="$K" -e ALPACA_SECRET_KEY="$S" -e ALPACA_PAPER_TRADE=true -e ALPACA_TOOLSETS=account,trading,stock-data -- uvx alpaca-mcp-server
unset K S
```

3. Restart Claude Code, then ask Claude "show my Alpaca account info". Check that it says paper.

## Going live (your decision, later)

1. Paper trade with this for a few weeks. Check `journal stats`.
2. Connect Alpaca (paper keys) by following `~/.claude/skills/trader-broker/SKILL.md` (Setup A). Set `place_stock_order` to **Needs approval**, never Always allow.
3. Only then, and only if you want to, switch `"paper"` to false yourself.

## Tests

```bash
python3 -m unittest discover -s tests
```

## News page

In the app, click **News** in the top bar (or open http://127.0.0.1:8765/news). It shows earnings dates ahead for your tickers (orange = within 14 days, the options danger zone), each stock's move from yesterday's close, and the last 72 hours of Yahoo headlines and SEC 8-K filings for what you hold, plan, focus and watch, plus SPY and QQQ for the market. Filter by ticker, topic or search; "Only stories that name the stock" hides Yahoo's unrelated filler. Refreshes every 5 minutes. Headlines are leads, not facts: open the story before acting on it.

## Options flow (calls and puts premium, live)

In the app, click the **Options flow** tab at the top (or open http://127.0.0.1:8765/flow on its own). Your tracked tickers are listed at the top as chips: click one to view it, click its **×** to stop tracking it (**Undo** puts it back). To add, type one or several tickers separated by commas or spaces (NVDA, TSLA SPY) and press **Add**, or click a **+ ticker** from your watchlist row, or **Add all**. You can track up to 12.

While the app is open it reads each tracked ticker's option chain once a minute from 9:30 AM to 4:20 PM New York time and works out what traded since the minute before: new volume × last price × 100 = premium. A trade near the ask counts as **Buy** (green), near the bid as **Sell** (red).

- **Call / Put premium**: dollars bought minus dollars sold. **Call / Put ratio**: bought ÷ sold (above 1 = more buying).
- **1m … 1h, Day**: how far back the numbers look. **Strikes**: how many rows each side of the stock price.
- **History**: pick an earlier day (10 days kept) and drag the slider to see the flow at any minute. **Live** jumps back to now.
- **Exp**: the nearest expiration by default; pick a later one and tracking switches to it.

What it can't do: Yahoo's free option data is about 15 minutes behind, and the buy/sell split is an estimate from the bid and ask, not the exchange's trade tape. Totals start when tracking starts, so open the app before 9:30 to catch the open. Read-only: it never places orders.

Without the app: `python3 track.py flow add NVDA`, `python3 track.py flow watch` (collects in the terminal; don't run it while the app is open), `python3 track.py flow show NVDA`, `python3 track.py flow remove NVDA`. Data lives in `trader/flow/`.

### Live flow from your Schwab account (optional, free)

Without this, flow comes from Yahoo and runs about 15 minutes behind. With it, the tracker reads live option chains from Schwab every 20 seconds.

1. At https://developer.schwab.com register, then Dashboard > Apps > Create App. Pick only **Market Data Production** (so the key can never trade) and set the callback URL to `https://127.0.0.1`. Wait until the app's status is **Ready For Use**.
2. `python3 track.py schwab setup` and paste the App Key and Secret (hidden as you type; saved to `~/.config/trader-tracker/schwab.json`, readable only by you).
3. `python3 track.py schwab login`: sign in on Schwab's page, then copy the address of the page that fails to load (`https://127.0.0.1/?code=...`) and paste it into the terminal.

Schwab makes you repeat step 3 every 7 days. When the sign-in runs out the Flow page says so and falls back to Yahoo. `python3 track.py schwab status` shows how many days are left. The buy/sell split is still an estimate from the bid and ask.

## License

MIT (see `LICENSE`). Provided as is, with no warranty. Not financial advice: you are responsible for every trade you make.
