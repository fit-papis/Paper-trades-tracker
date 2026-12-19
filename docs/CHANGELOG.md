# Changelog

## Unreleased

### Index lean timeline (phase 3)
- **Live Desk:** an Index lean card shows SPY across the session, a Calls / Puts / Neither lane under it (paler
  for half weight), a marker at every change and a Reads list: one line per change naming the rule that fired.
- Rules (`tradectx.RULES`), checked on each completed 5-minute bar after the opening range: R1 calls when SPY and
  QQQ are both above VWAP and their range high; R2 calls at half weight when one is and the other is in between;
  R3 / R4 the same for puts below VWAP and the range low; R5 neither and sit aside when they point opposite ways;
  R6 neither when both are in between. The options card's COUNTER-TREND / WITH LEAN tags use the same rules.
- Weekends and holidays replay the last session, marked stale. Data: Yahoo 5-minute bars (delayed).
- Known gaps: the lean ignores options flow and dealer gamma (by design for now); no 30-minute choppy-tape flag.


### Key levels and data honesty (phase 1)
- **Key levels card** on the Tracker page for SPY, QQQ and IWM: gamma regime, distance to the flip, put-wall to
  call-wall corridor, a ladder of levels within ±0.30% (dashed beyond), max pain and the 7-day expected-move band.
- Levels are estimated once each weekday at 9:00 from free, delayed option chains (open interest updates
  overnight) and saved in `trader/levels/`. A refresh button reads them again. Distances follow the live price.
- **Freshness:** each value carries its source, its data time and fresh / stale / unavailable. Weekends and
  holidays show the last session as stale. Missing data shows "unavailable", never 0.
- **Live Desk chart:** previous close, gamma flip and walls drawn as lines; levels outside the chart are named.
- Data: Yahoo option chains and daily quotes. Known gaps: walls and flip are estimates and can differ from paid
  sources; the line/candles toggle and keyboard crosshair are not built.

### Context on trade and held cards (phase 2)
- Options cards show ROOM TIGHT, STRETCHED or INSIDE EM, COUNTER-TREND or WITH LEAN, EXP TODAY and the
  SPY/QQQ index lean. Tags never change a signal or verdict.
- Live Desk: SPY gamma chip in the top strip and a gamma chip per stock read with the trend/chop chip.
- Held options: one pace note (drawdown, air-pocket, press zone, time-stop), +30/+55/+80 milestone dots, best %
  and time in trade.
- Held options are priced at the bid (what selling now would get), so P&L, pace notes and the stop alert are
  fill-realistic. The stop can fire a little earlier than before when spreads are wide.
- Known gap: the index lean needs the opening range, so it is blank before 10:00.
