# Security

This is a private, information-only tool. It never places orders and needs no broker keys.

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
- **At most 6 helper commands run at once**, so a flood of requests can't overload the computer.

## Keeping your data and keys private

- Your `trader/` folder (trades, journal, budget, alerts) and `practice/` stay on your computer: `.gitignore` skips them.
- Keys belong in `~/.config/trader-tracker/`, never in this folder.
- Turn on the commit check once after cloning: `git config core.hooksPath .githooks`.
  It blocks commits that contain key files, your trading data, or text that looks like a password or token.
- Only install what's in `requirements.txt` (one package, pinned).

## Found a problem?

Tell the repo owner privately instead of opening a public issue.
