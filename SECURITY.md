# Security

This is a private tool. The app (`track.py` and `tracker/`) is information only: no code path in it places an order,
and it needs no broker keys. The one way an order can be placed is opt-in and outside the app: the `trader-broker`
skill, with Alpaca keys you add to Claude's MCP config yourself, lets Claude place a paper order only after a
trader-risk PASS, your typed yes for that one order, and Claude's own **Allow once** card. Which account that order
reaches (paper or live) is set by those keys, not by `"paper"` in `trader/config.json`, so the skill checks the
account with `get_account_info` before every order.

## What protects you when you run it

- **Only your computer can reach it.** The app listens on 127.0.0.1, refuses any other host name (blocks DNS-rebinding),
  and refuses requests that browsers label as coming from another website (`Sec-Fetch-Site`).
- **Nothing changes without the app's own page.** Every change (POST) needs a fresh secret token made at startup,
  checked in constant time, plus a matching `Origin`.
- **Every input is checked** against a strict pattern before it reaches a command, commands run as argument lists
  (never through a shell), request bodies are capped at 8 KB, and stalled connections drop after 30 s.
- **Browser safety headers** on every response: a nonce-based Content-Security-Policy, `X-Frame-Options`,
  `X-Content-Type-Options: nosniff`, `Cross-Origin-Resource-Policy` / `-Opener-Policy: same-origin`,
  `Referrer-Policy: no-referrer`, and a `Permissions-Policy` that turns off camera, microphone, location and payments.
- **At most 6 helper commands run at once**, so a flood of requests can't overload the computer, and up to 128
  connections can wait in line instead of being reset.
- **Change log.** Every change made through the app (POST) is written to `trader/audit.jsonl` with the time and a short,
  trimmed summary; the Health page shows the latest.

## Keeping your data and keys private

- Your `trader/` folder (trades, journal, budget, alerts) and `practice/` stay on your computer: `.gitignore` skips them.
- The LSE key and the Schwab app key, secret and sign-in tokens live in the macOS Keychain, never in this folder.
  A Schwab file from an older version moves into the Keychain the first time it is read and stays behind as
  `~/.config/trader-tracker/schwab*.json.bak` (mode 600); delete it once Schwab works. Without a Keychain (not a Mac)
  they fall back to private files there. Tests can't touch the Keychain.
- Everything the app writes is private to you (file mode 600, folders 700); `track.py lockdown` fixes older files.
- Daily backup at 9:00, kept 14 days, private. The Health page checks FileVault is on.
- `"notify_privacy": true` in `trader/tracker.json` keeps tickers and prices off the lock screen. Also set
  System Settings › Notifications › Show previews › **When Unlocked**.
- A monthly check asks osv.dev whether the one installed package has a known problem.
- Turn on the commit check once after cloning: `git config core.hooksPath .githooks`.
  It blocks commits that contain key files, your trading data, or text that looks like a password or token.
- Only install what's in `requirements.txt`: one package, pinned to an exact version and its PyPI hashes (`pip3 install --require-hashes -r requirements.txt`).

## OWASP Top 10 (2025) checklist

Each risk on the [OWASP Top 10](https://owasp.org/Top10/) and what covers it here. `tests/test_owasp.py` checks one or
more of each against the running server; `tests/test_security.py` adds more.

| # | Risk | How this app handles it |
|---|------|-------------------------|
| A01 | Broken access control | Listens on 127.0.0.1 only; other host names and other websites are refused; every change needs the startup token and a matching `Origin`. The app's outbound requests (`tracker/`) go only to an https allowlist (`tracker/safeurl.py`), and every redirect hop is checked against it too; a hop to another host never carries a key or token. So nothing can be pointed at a local file or this Mac's own services. The `trader-*` skills that Claude runs fetch public sources (Yahoo, SEC, stooq, house.gov, Nasdaq Trader, NYSE) directly and are not behind this list. |
| A02 | Security misconfiguration | Nonce-based CSP, `nosniff`, frame and referrer rules, a `Permissions-Policy` that turns off camera, microphone, location and payments, no versions in the `Server` header, no directory listing, `no-store` caching. |
| A03 | Software supply chain failures | One outside package, pinned to an exact version and its PyPI hashes (`--require-hashes`); monthly osv.dev check; Dependabot; signed commits; the commit check blocks keys and personal data. |
| A04 | Cryptographic failures | 32-character random token from `secrets`, compared in constant time; the LSE and Schwab keys sit in the macOS Keychain; FileVault checked on the Health page; all calls out use https. |
| A05 | Injection | Every input matches a strict pattern first; commands run as argument lists, never through a shell; pages escape every value and the CSP blocks inline scripts. |
| A06 | Insecure design | The app is information only: no code path in it places an order (opt-in orders through the `trader-broker` skill are described at the top). Hard limits (3 trades, $300 a day, $1,000 an option, lock after 2 losses) are checked server-side. |
| A07 | Authentication failures | No accounts or passwords; a new token every start, only on the app's own pages; constant-time check. |
| A08 | Software or data integrity failures | Only a fixed list of files is served (no paths from the request); request bodies must be JSON objects, at most 8 KB; data files are JSON (never pickle); daily backups. |
| A09 | Security logging and alerting failures | Every change goes to `trader/audit.jsonl`; refused requests are counted and logged (at most once a minute per reason) and shown on the Health page; notifications when live prices stop. |
| A10 | Mishandling of exceptional conditions | A surprise error is logged and answered with a plain 500, never a traceback; network failures back off and fall back (Yahoo, then LSE); a busy server makes requests wait instead of resetting them. |

## Found a problem?

Tell the repo owner privately instead of opening a public issue.

**Spoken alerts.** Speech runs `/usr/bin/say` with the words as a single argument (no shell), so a ticker or alert text can't run a command. With `notify_privacy` on, the ticker is left out of what is said.
