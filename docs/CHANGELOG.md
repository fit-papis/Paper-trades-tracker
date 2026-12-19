# Changelog

## Unreleased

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
