"""The loss-side pace cues, shared by plays (measured against +25%) and your held options (against your take-profit,
+30% by default). Information only: your stop and sell ladder still decide the exits. Checked worst first.

    Post-peak collapse  reached the target earlier, now COLLAPSE_PCT (75%) or more below the entry
    Near zero           (held across sessions) at or under NEAR_ZERO_USD ($0.10) without reaching the target
    Deep drawdown       (held across sessions) DEEP_PCT (75%) or more below the entry without reaching the target
    Play invalidated    INVALIDATED_MIN (60) minutes in, INVALIDATED_PCT (30%) or more below the entry, no target
    Stall watch         (held across sessions) STALL_PCT (20%) or more below the entry, no target yet

Every threshold is a setting (config.json / tracker.json): cue_collapse_pct, cue_near_zero_usd, cue_deep_pct,
cue_invalidated_min, cue_invalidated_pct, cue_stall_pct.
"""

from __future__ import annotations

from typing import Optional

from tracker import pctfmt

DEFAULTS = {"cue_collapse_pct": 75.0, "cue_near_zero_usd": 0.10, "cue_deep_pct": 75.0,
            "cue_invalidated_min": 60.0, "cue_invalidated_pct": 30.0, "cue_stall_pct": 20.0}
LIMITS = {"cue_collapse_pct": (10, 100), "cue_near_zero_usd": (0.01, 5), "cue_deep_pct": (10, 100),
          "cue_invalidated_min": (5, 390), "cue_invalidated_pct": (5, 100), "cue_stall_pct": (5, 100)}


def settings(cfg: Optional[dict]) -> dict:
    """The thresholds, with bad or out-of-range values falling back to the defaults."""
    out = {}
    for k, d in DEFAULTS.items():
        try:
            v = float((cfg or {}).get(k, d))
        except (TypeError, ValueError):
            v = d
        lo, hi = LIMITS[k]
        out[k] = v if lo <= v <= hi else d
    return out


def loss_cue(now_pct: float, mark: float, reached: bool, minutes_in: float, multi_day: bool, th: dict,
             target_pct: float = 25) -> Optional[dict]:
    """reached: the target (+25% for plays, your take-profit for held) was hit at some point."""
    down = -now_pct
    goal = "+%g%%" % target_pct
    if reached and down >= th["cue_collapse_pct"]:
        return {"tag": "Post-peak collapse", "tone": "bad",
                "text": "Reached %s earlier, now %s below the entry." % (goal, pctfmt.label(down, signed=False))}
    if multi_day and not reached and mark <= th["cue_near_zero_usd"]:
        return {"tag": "Near zero", "tone": "bad",
                "text": "At $%.2f without ever reaching %s: little is left to recover." % (mark, goal)}
    if multi_day and not reached and down >= th["cue_deep_pct"]:
        return {"tag": "Deep drawdown", "tone": "bad",
                "text": "%s below the entry without reaching %s." % (pctfmt.label(down, signed=False), goal)}
    if not reached and minutes_in >= th["cue_invalidated_min"] and down >= th["cue_invalidated_pct"]:
        return {"tag": "Play invalidated", "tone": "bad",
                "text": "%d minutes in, %s below the entry and never %s: the idea hasn't worked."
                        % (minutes_in, pctfmt.label(down, signed=False), goal)}
    return None


def stall_cue(now_pct: float, reached: bool, multi_day: bool, th: dict, target_pct: float = 25) -> Optional[dict]:
    if multi_day and not reached and -now_pct >= th["cue_stall_pct"]:
        return {"tag": "Stall watch", "tone": "warn",
                "text": "Held across sessions, %s below the entry, no +%g%% yet." % (pctfmt.label(-now_pct, signed=False), target_pct)}
    return None
