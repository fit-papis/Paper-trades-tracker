# Plays: how the finder works and why

The Plays tab looks for option "plays" in the tickers on your Options flow list, then tracks what each one did next.
The rules follow common practice among options-flow scanners, adapted to free data. Numbers marked *(tunable)* are
our own starting points; every burst the finder looks at is logged so you can check them on your own data.

## What free data can and can't show

Paid scanners read every trade as it prints. Yahoo gives an option-chain snapshot about 15 minutes late, once a
minute. So there are no sweeps, no fill-by-fill grouping, no "paid above the ask" prints and no multi-leg detection.
We estimate the side from where the last price sits between bid and ask, and "opening" from today's volume vs
yesterday's open interest. Expect more false alerts than a paid feed, especially near the open and on spread trades.

## The rules (tracker/playscan.py, tracker/playreads.py)

1. **Burst:** one contract, one minute, premium ≥ $25K, within 5% of the stock, ≤ 21 days to expiry *(tunable)*.
2. **Side:** ≥ 75% at the ask = ask-side (buyers paid up), ≤ 25% = bid-side (sellers leaning), else mixed. A bid-side
   call can still post: side is a flag, not a filter.
3. **Flags:** ask-side; opening (today's volume above open interest); repeat (3+ bursts, same contract and side,
   within 5 minutes). **Score** = premium × 2 for each flag.
4. **Four reads must agree** before a play posts:
   - flow: the burst itself
   - chart: the last completed 5-minute close above session VWAP and above the open (calls; below for puts)
   - market: SPY and QQQ on the play's side of their VWAP; the lean also uses net premium on SPY/QQQ
     (call buys − call sells − put buys + put sells) over 30 minutes when you track them
   - strength: the stock beating SPY from the open (calls) or lagging it (puts), two completed bars running

   `plays_gate: "flow"` in tracker.json posts every burst instead.
5. **Hours:** 9:45 to 15:45 ET, so the 15-minute opening range exists.
6. **Stacking:** plays on the same ticker and side within 15 minutes fold into the first (2 = elevated, 3+ = high).
7. **Confirmation trigger:** a completed 5-minute close beyond the first 15-minute range after the alert; a close
   back inside invalidates the setup.
8. **Prime** *(tunable)*: ask-side plus opening or repeat, with the market lean; supportive chart; stock 0-1% past
   the range (an early move, not extended); spread ≤ 5% of the midpoint; strike within 1.5% of the stock.
9. **Conviction 1-5:** one point each for ask-side, opening, repeat or stack, past the range, with the lean.
10. **Quote hygiene:** skip zero bids, crossed quotes, spreads over 15% of the midpoint, and quotes 20+ minutes older
    than the chain's newest trade.
11. **Tracking:** entry is the bid-ask midpoint; peak, low before peak, +25/50/100% milestones (and whether each came
    before the stop), peak ÷ drawdown. Early labels: Press zone (8-25 min in, ≥ +25%, within 15% of the high),
    Air-pocket watch (12+ min, back at/below entry after +25% in the first 15 min), Time-stop watch (20+ min, never
    +25%, at/below entry).
12. **Log:** every burst goes to `trader/plays_log/<date>.jsonl` with why it did or didn't post.

## What research says about flow

- Pan and Poteshman (2006): option volume that opens new long positions predicts stock returns, but the signal came
  from non-public data; plain public volume carried little.
- Easley, O'Hara and Srinivas (1998): signed option volume leads the stock.
- Retail 0DTE traders lose on average, mostly to costs (Beckmeyer, Branger and Gayda).
- A 2026 JFQA paper ("Bet Against the Crowd") finds aggregate call imbalance predicts market returns *negatively*.

Takeaway: side, opening and repeats matter; delayed volume is a weak signal on its own, so the chart, market and
strength reads do most of the work. Treat every play as a candidate, not a signal, and watch the logged hit rates.
