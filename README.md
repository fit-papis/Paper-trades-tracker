# Trade Track Flow

**A local day-trading cockpit for options and stocks: live breakout alerts, a big-screen Live Desk, option levels, and guardrails that help keep losses small.**

Trade Track Flow runs on your own Mac. It scans the market, watches your stocks tick by tick, tells you when a setup
triggers, sizes the trade to your limits, and keeps a journal of how you actually trade. It uses free market data and
needs no paid accounts.

It was built for one kind of trader: someone who buys calls and puts on morning breakouts, wants clear levels instead of
gut feel, and wants the app to say "no" when a rule is about to be broken.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/tracker-dark.png">
  <img src="docs/images/tracker-light.png" alt="The tracker: your trading day on the left, signal tiles and an AAPL chart with its opening range in the middle, tool output on the right">
</picture>

<sub>The tracker replaying a past morning in practice mode. Light and dark themes follow your Mac.</sub>

> [!IMPORTANT]
> **The app never places an order.** The tracker, the desk and every script in `tracker/` are information only.
> The one exception is opt-in: if you set up the `trader-broker` skill with Alpaca paper keys, Claude can place a
> paper order for you, only after a trader-risk PASS, your typed yes and Claude's **Allow once** card.
> This is education and tooling, not financial advice. Most day traders lose money; these rules help keep losses small,
> they don't make trades win.

## Highlights

- **Live Desk:** one panel per stock with live candles, your trigger, stop and sell levels, and full-screen BUY / SELL alerts (spoken out loud too).
- **Options built in:** the call and put to buy on every signal, how many contracts fit your limits, a strike chooser, and a live card for options you hold with a scale-out exit ladder.
- **Guardrails:** entry window, chase limit, daily loss cap, max trades a day, a cool-down after a loss and a lock when you give back your gains.
- **Know what kind of day it is:** 15-minute trend, trend-day vs chop-day, volume spikes and a sector strength board.
- **Learn from your trades:** a journal with reasons and grades, a P&L calendar, a drawdown chart, a Friday review, and a back-test of two setups on real bars.
- **Private by design:** the app only listens on your own computer, your trades never leave it, and and any key you add is your own, kept in your macOS Keychain.

## Contents

- [Requirements](#requirements)
- [New to these terms?](#new-to-these-terms)
- [Quick start](#quick-start)
- [The tracker](#the-tracker)
- [The Live Desk](#the-live-desk)
- [Options](#options)
- [Guardrails and habits](#guardrails-and-habits)
- [Results and reviews](#results-and-reviews)
- [Your rules](#your-rules)
- [A trading day](#a-trading-day)
- [Following other traders](#following-other-traders)
- [Placing trades](#placing-trades)
- [More tools](#more-tools)
- [Market data](#market-data)
- [Connect your own API](#connect-your-own-api)
- [Privacy and security](#privacy-and-security)
- [Development](#development)
- [Support the project](#support-the-project)
- [License](#license)

## Requirements

- A Mac (alerts use macOS notifications and the built-in voice)
- Python 3.9 or newer (`python3 --version` in Terminal tells you)
- About 5 minutes for the setup below

Market data comes free from Yahoo. You don't need a broker account or an API key to start. The 11 `trader-*` tools the
app runs (scanner, entry, exit, risk, alerts and more) are included in `skills/`.

## New to these terms?

| Term | In plain words |
| --- | --- |
| **Opening range** | The high and low of the first 30 minutes (9:30-10:00). A close above the high is a breakout |
| **VWAP** | The average price paid today, weighted by volume. Price above it usually means buyers have had the upper hand today |
| **Trigger** | The price a 5-minute candle has to close beyond before the app says BUY |
| **Chase limit** | How far past the trigger you may still buy (1%). Beyond that you'd be buying the top |
| **R** | What you risk on a trade. A 2R target means aiming to make twice what you could lose |
| **Delta** | How much an option moves for each $1 the stock moves. 0.50 means about 50 cents |
| **IV** | Implied volatility: how big a move the option price expects. High IV makes options expensive |
| **RVOL** | Relative volume: today's volume against a normal day at the same time |
| **Paper trading** | Practice orders with fake money at a broker. Nothing real is bought |

## Quick start

```bash
git clone https://github.com/vish-labs-trading/Trade-track-flow.git trader-tracker
cd trader-tracker

cp -R skills/trader-* ~/.claude/skills/                  # install the 11 trader skills
mkdir -p trader && cp examples/trader/*.json trader/     # your settings; edit trader/config.json for your budget and limits
pip3 install --require-hashes -r requirements.txt       # live price stream (hash-checked)
git config core.hooksPath .githooks                     # blocks commits that contain keys or your trading data

python3 track.py app
```

The app opens at **http://localhost:8765**. `localhost` means your own computer: nobody else, not even other devices on
your Wi-Fi, can reach it. Leave the Terminal window open while you trade; press `Ctrl+C` to stop.

Your `trader/` folder (trades, journal, budget, alerts) stays on your computer. `.gitignore` keeps it out of git.

**First time?** The market is closed in the evening and on weekends, so tick **Practice** at the top of the tracker,
pick a recent weekday and 10:05, and press **+5 min & check** a few times. You'll see signals appear on real past
prices without risking anything.

## The tracker

Everything fits on one screen: your trading day on the left, signals in the middle, output and tools on the right.

**Signal board.** One colored tile per stock on your focus list, watchlist, plan and anything you hold, SELL and BUY first.
Click a tile (or use ← →) for its chart. It refreshes every 30-60 seconds while the market is open.

| Signal | Meaning |
| --- | --- |
| **BUY** (green) | A 5-min bar closed above the opening-range high, price is above VWAP, within your 1% chase limit, inside the entry window |
| **CHASE** (orange) | It broke out but already ran past the chase limit. Don't buy it up there |
| **WAIT** (gray) | Range still building, price inside the range, outside the entry window, or a failed breakout |
| **AVOID** (red outline) | Closed below the range low and under VWAP. No longs |
| **HOLD** (blue) / **SELL** (red) | For a stock you hold: SELL when the stop, target or flat-by time is reached |

Each tile shows **buy vs sell flow** (share of the last 30 minutes' volume on up bars vs down bars) and a **momentum**
score. The chart shows candles, the opening-range band, VWAP, trigger, chase limit, stop and target lines, BUY markers,
volume colored by flow, and the checklist behind the signal.

**Watchlist.** Click **☰ Watchlist** and paste a list in any format: a clean list, a tweet, notes with prices. Pick
**Today**, **This week** or **Keep**. It previews what it found before adding (up to 25 tickers).

<details>
<summary>How the watchlist reads text, and terminal commands</summary>

`$nvda` always counts; `NVDA` in caps counts if it's a real ticker (or a common ETF like SPY); lowercase only on a line
of nothing but tickers (`nvda, tsla and amd`). Words that are also tickers (IT, ON, ALL, AI, CAN...) need a `$`. A line
with one ticker and more words becomes that ticker's note, shown on its chart. Day and week entries drop off by
themselves, and adding one again only ever extends its date.

```bash
python3 track.py monitor paste --for week < list.txt   # or --text "..."; --dry-run previews
python3 track.py monitor add NVDA --for day
python3 track.py monitor remove NVDA
python3 track.py monitor list
python3 track.py signals                               # the board as JSON
```
</details>

**Also on the page:**

- **Today strip:** your rules, trades used, loss so far against the daily cap, P&L, the lock, and the next market event.
- **Your trading day:** 7 steps that follow the New York clock; the highlighted one is now.
- **Morning brief:** today's events, your rules, and each stock's pre-market gap with yesterday's high, low and close (highlighted 4:00-11:00).
- **Output:** each tool's output streams in, color-coded, with a plain-language "Reading this output" box.
- **Auto-watch and signal alerts:** a pop-up and desktop notification when a tile turns BUY or SELL.
- **Practice mode:** pick a recent day and time and step through it 5 minutes at a time on real bars. It uses a separate `practice/` copy, so your real files are untouched.
- **Light, dark or auto** with the ◐ button. Keyboard: **D** Live Desk, **T** Tracker, **F** Options flow, **1** / **5** chart size on the desk, **Esc** closes, **?** lists them all.

## The Live Desk

<img src="docs/images/live-desk.png" alt="The Live Desk: one card per stock with live candles, trigger, buy limit, stop and sell lines, and the call and put to buy">

Open the **Live Desk** tab (or http://localhost:8765/desk). Each stock gets its own panel with live candles (pre-market
from 4:00, shaded), a **5m / 15m** switch, and lines for your **trigger**, **buy limit** (1% over the trigger),
**stop loss**, **sell range**, VWAP and the pre-market high. A BUY or SELL takes over the whole screen until you click
**Got it** (or press Esc), and a SELL always jumps ahead of a BUY. Smaller alerts pop up in the corner and are logged in
the alert feed. Press **▶ Demo** to watch a made-up 75-second session while the market is closed.

<img src="docs/images/buy-alert.png" alt="A full-screen BUY CALL alert for MU with the close, the level it broke and the most to pay" width="720">

**Context on each card**

| Chip | What it tells you |
| --- | --- |
| **RVOL** | Today's volume vs the last 4 sessions at the same time |
| **VOLUME SPIKE** | Trading at 2× its usual volume or more (also listed at the top of the desk) |
| **vs SPY / QQQ** | Relative strength today |
| **Expected move** | The move priced into the weekly straddle |
| **IV and IV rank** | Implied volatility (rank needs 20 market days of history) |
| **15m ▲ up / ▼ down** | Last finished 15-min close vs its 20-bar average: a call wants up, a put wants down |
| **TREND / normal / CHOP DAY** | After 10:30: the first hour's range vs recent days, and how often price crossed VWAP |

**Sector board.** Twelve sector funds against SPY, strongest first, at the top of the desk.

**Spoken alerts.** BUY CALL, BUY PUT, SELL and "don't chase" are also said out loud ("N V D A, buy call"). Turn them
off with `"speak_alerts": false` in `trader/tracker.json`.

**Focus mode.** While you hold an option, the desk shows only that stock and hides everything else. **Show all stocks**
in the header switches back.

**Countdown and events.** Each card counts down to the 5-min candle close. The header flags Fed days, CPI, jobs reports,
early closes (flat-by moves to 12:55) and holidays. Add your own in `trader/events.json`:

```json
[{"date": "2026-12-09", "time": "14:00", "kind": "fed", "label": "Fed decision"}]
```

**Indexes.** Type SPX, NDX, RUT, XSP or VIX like any ticker. Yahoo has no index volume, so their VWAP is an equal-weight average.

## Options

**On every desk card.** Each watched stock shows the call and the put the app would pick (weekly), with:

- the stock trigger (calls: a 5-min close **over** the range high; puts: **under** the range low and VWAP)
- the option **BUY LIMIT**, **STOP** at −15%, **SELL** half at +30%, then a quarter more every +25% (+55%, +80%, +105%…), trailing the rest 15%
- **how many contracts to buy** within your max cost and max loss, the cost, and the loss at the stop
- the **bid/ask spread** (amber over 10%), **decay $/hr** and IV

Yahoo's option prices lag, so the desk reads them once a minute and in between estimates the option from the live
stock price and the contract's delta (shown with ≈). Puts alert too: a heads-up and a full-screen **BUY PUT**.

**Compare strikes.** Puts three contracts side by side (delta about 0.35, 0.50 and 0.65): price, contracts that fit,
cost, loss at the stop, and what a 1% stock move earns. Lower delta is cheaper and buys more contracts, but needs a
bigger move and loses value faster.

**Options you hold.** Press **I bought this** under an option row and enter your fill. A live card shows profit now,
paid / now / stop (−15% until your first sell, then trailing 15% under the best price), progress to the next sell step,
time left before flat-by and what you've banked. It warns at the stop, at each sell step and 10 minutes before flat-by.
**I sold some** records sells; when the last contract is sold, the trade goes into your journal by itself.

**Plays.** The **Plays** tab finds option plays in the tickers on your Options flow list, using common
options-flow scanner rules (how they were chosen: [docs/plays-research.md](docs/plays-research.md)). A play posts
when one contract trades $25K+ of premium in a minute **and** four reads agree: flow, chart (above VWAP and the open
for calls), market (SPY and QQQ on the same side of VWAP) and strength vs SPY. Each burst is scored premium × 2 for
every flag (ask-side, opening, repeat). Plays on the same ticker and side within 15 minutes stack ("3 alerts"),
**✦ Prime** needs aligned flow, a clean chart, an early move, a tight spread and a near-the-money strike, and
conviction runs 1-5. Add SPY and QQQ to your flow list: they set the market lean. You can also type a play in
(`INTC 61C 12/4 @0.98`), for example an alert you saw elsewhere. Each play shows:

- **Entry, peak, now:** prices are the bid-ask midpoint, sampled every minute while the market is open
- **Low before peak:** how far it dipped before the best price, and **peak ÷ drawdown** (8× = it ran 8 times further than it dipped)
- **+25% / +50% / +100% milestones** with the time each was reached, marked when it came only after the stop was crossed
- **Playback:** entry, low, milestones, stop, peak and now on a timeline, with the option's price line
- **Setup read** at the alert: the flow behind it, the confirmation trigger (a 5-minute close beyond the 15-minute
  opening range) and four checks: flow, chart (VWAP), market (SPY) and strength vs SPY. **✦ Prime** = all four agree
- **Momentum:** Press zone, Air-pocket watch and Time-stop watch in the first minutes, then holding, fading or stopped
- **Key levels, risk & sizing** (contracts that fit your limits, the stop and the sell plan) and **flow & positioning**;
  **I bought it** sends it to your held-option card

Hit rates count every play and say how many crossed the stop before they peaked. Peak is not a trade result.
Every burst the scanner looks at is logged with why it did or didn't post (`trader/plays_log/`). Settings in `trader/tracker.json`: `plays_min_premium_usd` (25000), `plays_gate` (`all`, or `flow` for every burst), `plays_notify` (true). CLI: `python3 track.py plays [list|add|remove|stats|track]`.

## Guardrails and habits

| Guardrail | Default | Setting |
| --- | --- | --- |
| Entry window | 10:00-15:30, flat by 15:55 | `no_entries_before`, `no_entries_after`, `flat_by` |
| Chase limit | 1% over the trigger | `chase_limit_pct` |
| Daily loss cap | $300 | `max_daily_loss_usd` |
| Trades a day | 3 | `max_trades_per_day` |
| Lock after losses | 2 losing trades | `lockout_after_losses` |
| Cool-down after a loss | 15 minutes | `cooldown_after_loss_min` |
| Give-back lock | Up $150, then gave back half | `giveback_lock_peak_usd`, `giveback_lock_share` |

**Reason before, grade after.** **I bought this** asks for one line on why. **I sold some** asks for a grade: **A**
followed the plan, **B** mostly, **C** broke a rule. My results splits your P&L by grade, so you can see what
discipline is worth.

**Habits.** `python3 track.py habits` scores eight habits from your journal: expectancy, risk a trade, cutting losers,
pressing winners, journaling, sitting out bad days, sticking to 1-2 setups (`my_setups`), and dealer positioning
(`track.py gex NVDA`: call wall, put wall, gamma flip). Trade cards hide the order steps until the "Before you buy"
checklist passes.

## Results and reviews

**My results** splits your journal by call vs put, time of day, trade number of the day and grade, with your worst
losing streak, deepest drawdown, a **P&L calendar** and the **running total** with every drawdown shaded. **Skip it**
on a BUY card logs signals you passed on, and My results later shows whether the skip cost you.

**Setups tested.** Back-tests the opening-range breakout against a VWAP reclaim (two closes under VWAP, then one back
over; mirrored for puts) on about 60 days of 5-minute bars for your watchlist, using your entry window, chase limit and
option exits. It only names a winner when one is clearly ahead.

```bash
python3 track.py setups --symbols SPY,QQQ --leverage 25
```

> [!NOTE]
> The option's move is estimated as the stock's move × 25 (`setup_test_leverage`). Real options also lose value over
> time and to spreads, so use it to compare setups, not as a forecast.

**Week review.** Highlighted on Fridays (or `python3 track.py review`): P&L and win rate, best and worst trades with
their reasons, rules broken, skips that cost you, and one thing to repeat next week.

## Your rules

Starting values in `trader/config.json` (copied from `examples/trader/`). Change them to fit your account.

| Rule | Default | Why |
| --- | --- | --- |
| Budget | $2,000 | Start with paper money |
| Max loss a trade (stocks) | $100 | The stop decides the share count |
| Max daily loss | $300 | Three full losses and you're done for the day |
| Trades a day | 3 | Raise it later only if your journal earns it |
| No entries before | 10:00 | Skips the opening pop and drop |
| No entries after / flat by | 15:30 / 15:55 | No overnight holds |
| Reward:risk at least | 1.5 | Default target is 2R |
| Opening range | 30 min (9:30-10:00) | Matches the 10:00 window |
| Chase limit | 1.0% over the trigger | Blocks "got in after it already ran" |
| Options: max a trade | $1,000 (`max_option_order_usd`) | Caps what one option trade costs |
| Options: max loss a trade | $150 (`max_loss_per_option_trade_usd`) | The contract count shrinks until the stop loses $150 or less |
| Options: stop / take profit | −15% / +30% (half), then ¼ every +25% | Set on the option's own price |
| Options: earnings | Skip contracts that expire after earnings | Avoids the IV crush |

Option and desk settings (`options_*`, `chase_limit_pct`, `or_minutes`, `speak_alerts`, `notify_privacy`,
`callouts_handle`) live in `trader/tracker.json`.

## A trading day

All commands run from the project folder (`cd ~/trader-tracker`).

| When (New York) | Command | What it does |
| --- | --- | --- |
| Before 9:30 | `python3 track.py morning` | Full-market scan, focus list of 8, news, filings, earnings, dashboard |
| 9:30-10:00 | Nothing | Hands off: the opening range is building |
| 10:05+ | `python3 track.py orb` | Which focus charts closed above their 30-min range |
| When one triggers | `python3 track.py plan TSLA` | Entry → chase check → stop and 2R target → replays → size → risk PASS/BLOCK → alerts → ticket |
| While open | `python3 track.py watch` | Alerts, entries, followed ideas |
| After the close | `python3 track.py journal sync` then `journal stats` | Your timing report |

Hands-free watching inside Claude Code: `/loop 5m python3 track.py watch`. It watches and alerts; it never orders.

**Live notifications.** While the app is open (or `python3 track.py live` runs on its own), prices stream live from
Yahoo for every stock on your board and you get Mac notifications:

| Notification | When |
| --- | --- |
| **Crossing** (soft sound) | The live price just went over the breakout level. Get ready |
| **BUY signal** (loud) | The 5-min bar closed over the level and VWAP, inside your entry window |
| **Fell back** | It dropped back under the level before the bar closed. Stand down |
| **Past your chase limit** | After a BUY, price ran too far |
| **Locked** | It broke out, but your lock is on |
| **SELL** (loud) | A stock you hold hits its stop or target, or it's flat-by time |

At 9:00 on weekdays you get one notification naming the biggest pre-market gaps. `python3 track.py live --test` sends a
sample. No notification? **System Settings → Notifications → Script Editor → Allow**.

## Following other traders

**Accounts you copy.** X doesn't let tools read posts for free, so you paste them in. Open the **Accounts I copy** tab,
paste a post and its time, then click **Score this account** to see how often their buys were up 1 and 5 days later.
Look for 20+ calls before trusting a record.

```bash
python3 track.py account paste @example_copier --posted "2026-10-27 09:41" --text 'Starter in $NVDA @ 218.5, stop 214'
python3 track.py account score
```

**Daily levels from an account you follow.** Set the account once in `trader/tracker.json`
(`"callouts_handle": "@their_handle"`), then paste the day's levels as they are with **📣 Daily levels** in the app or
`python3 track.py callouts paste < posts.txt` (`--dry-run` previews).

<details>
<summary>How shorthand levels are read</summary>

| They write | It reads |
| --- | --- |
| `coin 143 151 under 129` | over 143 → 151 · under 129 |
| `amd ... 509 532 under 452 is 391 ... if rils 581` | over 509 → 532 · under 452 → 391 · stretch 581 |
| `mu 891 up 832 doens` | over 891 · under 832 |
| `pltr 151 132` with PLTR at 178 | both under the price: under 151 → 132 |
| `stx 652 BUT ONLY works if sndk up 100` | over 652, only while SNDK is up $100 on the day |
| `net love 300 at under 2` | likes the 300 strike for $2 or less |
| `election today` | a market note shown above the board |

The ticker must be the first word (typos like `snkd` are fixed). Numbers more than 35% from the price are ignored.
These tickers join the board for the day with their levels as dotted lines on the chart. They never turn a tile BUY:
your own rules still decide. `python3 track.py callouts check` prints where each one stands.
</details>

**Ideas you see on X.**

```bash
python3 track.py follow add @handle NVDA "breakout over 220"
python3 track.py follow check      # chasing / waiting / triggered / expired
python3 track.py follow list
```

## Placing trades

The app never places orders. You have two ways to trade:

**Robinhood (you place it).** After **Plan it**, the **Trade card** says **GO** or **DON'T PLACE** with the reason, then
lists the orders in tap order (limit buy, stop loss, take profit, out by 15:55) with a **Copy** button on every price.
Switch to **Calls / Puts** and **Weekly / LEAPS** for three contracts picked by delta, with cost, theta, IV, spread and
open interest. Click **I bought it** and **I sold it** so your limits and journal include the trade.

```bash
python3 track.py ticket
python3 track.py options STX --kind put --style leaps
```

**Alpaca paper trading (Claude places it, after your yes).** Orders go through the `trader-broker` skill, only after a
risk PASS, your typed yes and Claude's **Allow once** prompt.

<details>
<summary>Alpaca one-time setup (paper account)</summary>

1. Sign up at https://alpaca.markets, open the **Paper** account and generate API keys there.
2. In your own Terminal (not inside Claude, so the keys never enter the chat), run this. It asks for each key without showing it:

   ```zsh
   read -s "K?Alpaca PAPER key: "; echo; read -s "S?Alpaca PAPER secret: "; echo
   claude mcp add alpaca --scope user -e ALPACA_API_KEY="$K" -e ALPACA_SECRET_KEY="$S" -e ALPACA_PAPER_TRADE=true -e ALPACA_TOOLSETS=account,trading,stock-data -- uvx alpaca-mcp-server
   unset K S
   ```

3. Restart Claude Code and ask "show my Alpaca account info". Check that it says paper.

Keep `place_stock_order` on **Needs approval**, never Always allow. Paper-trade for a few weeks and check
`journal stats` before you ever switch `"paper"` to false yourself.
</details>

## More tools

**News** (http://localhost:8765/news). Upcoming earnings for your tickers (orange within 14 days), each stock's move,
and the last 72 hours of Yahoo headlines and SEC 8-K filings.

**Options flow** (http://localhost:8765/flow). Tracks up to 12 tickers' call and put premium, bought vs sold, from
9:30 to 16:20, with 10 days of history and a time slider. Yahoo's free option data is about 15 minutes behind, and the
buy/sell split is estimated from the bid and ask.

**Health** (http://localhost:8765/health or `track.py health`). Live prices, Yahoo, cached data, FileVault, folder
privacy, the last backup, the package check and recent warnings. At 9:00 each market day the app backs up `trader/`
(kept 14 days), runs a self-test, and once a month checks its package against osv.dev. If prices stop for 60 seconds
you get a notification; **DATA DELAYED** means Yahoo asked it to slow down.

**VIX correlation.** `python3 track.py vix TSLA NVDA` shows 20- and 60-day correlation with the VIX and the typical move
on a day the VIX jumps 10%.

**Sessions and timeframes.** The setup adapts to the time of day (opening hour, midday, power hour), and every signal
gets a 5-minute and 15-minute read: trend, RSI(14) and head-and-shoulders patterns.

**Replay any past time.** `python3 track.py --now "2026-10-27 10:36" plan AAPL`

## Market data

- **Yahoo** (free, no account): bars, live quotes, option chains, news. Unofficial; if the live stream drops, the tracker reconnects and falls back to delayed alerts.
- **London Strategic Edge** (optional key): a backup when Yahoo refuses, and history older than Yahoo's ~60 days of 5-minute bars.

```bash
python3 track.py lse key      # paste the key; input is hidden, stored in the macOS Keychain
python3 track.py lse status   # checks the key
```

Set `TRADER_DATA=yahoo` to turn LSE off.

## Connect your own API

Everything works without an account. The optional services below use **your own** key or details: the repo ships
none, and there is no shared or default key to fall back on.

| Service | What it adds | Where to get it | How to connect |
|---|---|---|---|
| London Strategic Edge | backup bars and longer history | your own account at londonstrategicedge.com | `python3 track.py lse key` (hidden, saved to your Keychain), or `export LSE_KEY=...`; check with `python3 track.py lse status` |
| SEC EDGAR | 8-K filings on News, company facts | no key: SEC asks for your name and email | `"sec_user_agent": "Your Name you@example.com"` in `trader/config.json`, or `export SEC_USER_AGENT=...` |
| Alpaca (paper) | Claude can place paper orders | your own paper keys at https://alpaca.markets | the Terminal command in [Placing trades](#placing-trades); keys go to Claude's MCP config |

Your keys and `trader/config.json` stay on your Mac (`trader/` is git-ignored and the pre-commit hook blocks key files).
To remove a key: `security delete-generic-password -s trader-tracker -a lse_key`, or `claude mcp remove alpaca`.

## Privacy and security

- The app listens only on `localhost`; other computers and pages from other sites can't reach it.
- Your trades, journal and settings stay in `trader/`, which git ignores. A pre-commit hook blocks keys and trading data.
- The app ships with no keys, accounts or contact details. The LSE key you add goes in your macOS Keychain, never in
  files in the repo, and nothing prints a key. Alpaca keys for the `trader-broker` skill live in your own Claude MCP
  config, not here.
- Outbound requests from the app (`tracker/`) go only to an https allow-list, and every redirect is checked against it
  too. The `trader-*` skills fetch their own public sources directly (Yahoo, SEC, stooq, house.gov, Nasdaq Trader, NYSE).
- `"notify_privacy": true` in `trader/tracker.json` leaves tickers and prices out of notifications and speech.

See [SECURITY.md](SECURITY.md) for the full checklist and how to report a problem.

## Development

```bash
python3 -m unittest discover -s tests
```

The same command runs on every push and pull request (`.github/workflows/tests.yml`); the tests need no network, no
keys and no `trader/` folder.

The code is plain Python 3 standard library plus one hash-pinned package (`websockets`) for the live stream. The
server is `tracker/server.py`; the command line is `track.py`; the browser pages are `tracker/*.html` and `tracker/*.js`
with no build step.

Contributions are welcome. Please open an issue first for anything large, keep the "never places an order" rule, and
add tests for new behavior.

## Support the project

Trade Track Flow is free and always will be. If it saved you from a bad trade, a star on GitHub helps other people find it.
<!-- COFFEE: replace YOUR_PAGE and remove these comment markers to show the link
[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?logo=buymeacoffee&logoColor=000)](https://buymeacoffee.com/YOUR_PAGE)
-->

## License

[MIT](LICENSE). Provided as is, with no warranty. Not financial advice: you are responsible for every trade you make.

**Credits.** Parts of the `trader-*` skills in `skills/` are adapted from
[day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill). That project's licence has not been confirmed
yet; see [NOTICE](NOTICE) before reusing those files.
