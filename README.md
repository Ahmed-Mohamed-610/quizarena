# ◆ QuizArena

[![Automated verification](https://github.com/Ahmed-Mohamed-610/quizarena/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Ahmed-Mohamed-610/quizarena/actions/workflows/tests.yml)

**A real-time, room-based multiplayer trivia game** · Python · Flask · Socket.IO · JavaScript · SQLite

QuizArena began as a CS50-style coursework project: a shared host display shows live questions, while players join from their own browsers and compete for speed-weighted points. This portfolio revision strengthens the original implementation with server-authoritative rounds, access control, reconnection support, mobile answer controls and regression tests.

![QuizArena home screen](docs/landing.jpg)

## What it does

- Create a temporary four-digit room code and share it with up to 30 players.
- Play eight rounds selected from a local, 24-question bank across seven categories.
- Synchronize the host display and connected player browsers through Socket.IO.
- Score correct answers based on server-measured response time (100–1,000 points); no points for incorrect or missing answers.
- Show round-by-round rankings, a final podium and a persistent Hall of Fame.
- Resume the existing participant session after a browser refresh or temporary disconnect.

| Host round | Player view |
|---|---|
| ![Host round](docs/host-round.jpg) | ![Mobile player](docs/player-mobile.jpg) |

## Architecture

```mermaid
flowchart LR
  H["Host browser"] <-->|Socket.IO| F["Flask + Socket.IO"]
  P["Player browsers"] <-->|Socket.IO| F
  H -->|HTTP lobby forms| F
  P -->|HTTP registration| F
  F --> S["Single-process room state"]
  F --> D[("SQLite question & score store")]
```

HTTP owns lobby creation and participant registration. Socket.IO joins authenticated peers to the game room, broadcasts state changes, and accepts answers. One locked state machine owns round transitions, deadlines and scoring. SQLite stores completed scores; questions and options are read from a bundled educational question bank.

## Run locally

Python 3.12 is the tested runtime.

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5000**. The host and a player must use separate browser profiles (or different devices) so that their signed session cookies are independent.

For a trusted local-network demonstration, set `QUIZARENA_HOST=0.0.0.0` before starting and open the host computer's LAN address from the other devices. Do not expose the development server to an untrusted network.

Configuration: `PORT` (default 5000), `QUIZARENA_HOST` (default loopback), `QUIZARENA_DB` (default local SQLite file), `QUIZARENA_SECRET_KEY` (use a stable randomly generated value for a dedicated deployment), and `QUIZARENA_SECURE_COOKIE=1` (for HTTPS only). Use a **new database file** for this revision; the earlier coursework database schema differs.

## Engineering improvements

- Host-only control, signed browser session identity and form CSRF token.
- Strict nickname validation, room capacity and membership checks, and same-origin sockets.
- Authoritative monotonic deadline and question-index validation, with duplicate-answer and repeated-start protection.
- Retained participant identity and answers during reconnect, with immediate acknowledgement across multiple tabs for the same participant and bounded acknowledgement timeouts that reconcile state before retrying.
- Unique persistent game IDs independent of temporary room codes, with isolated socket channels so code reuse cannot leak events to an expired room. Each connection is limited to one authorized game scope.
- Safe DOM text rendering; no interpolated player HTML.
- Transactional round persistence: scores in memory and the leaderboard update only after all database writes commit. If persistence fails, the game ends with an explicit recovery screen rather than showing partial results or hanging indefinitely.
- Responsive keyboard-friendly answer buttons, visible connection status, reduced-motion support and a locally bundled MIT-licensed Socket.IO browser client.
- Generated database files, secret keys and personal play history are not included in this repository.

## Testing

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The isolated test suite checks HTTP routes, CSRF, role checks, registration, malformed messages, duplicate names, room progression, stale/invalid/duplicate answers, reconnection, idempotent scoring and persisted game results. The tests use temporary databases and include deliberately injected SQLite write failures to prove a partially written round rolls back, malformed Unicode CSRF tokens, multi-tab acknowledgement, and cross-room/code-reuse isolation.

## Scope and limitations

This is a **single-process educational implementation**. Active rooms are in memory, so a server restart ends live games. It is not a multi-worker distributed service. A public production deployment would need TLS, rate limiting at the edge, monitoring, a shared session and game-state service, and a retention policy. The local development server is not production-grade. GitHub Pages cannot run this Python/Socket.IO backend; no hosted multiplayer demo is claimed here. The screenshots show an actual locally running instance using fictitious players; they do not depict personal play history.

The leaderboard stores nicknames and scores on the chosen server. Use a pseudonym. No data is sent to external services by the browser during play.

## Project structure

```
app.py                HTTP routes, room state machine, SQLite persistence
seed_questions.py     Bundled trivia questions
templates/            Host, player, home, Hall of Fame screens
static/               Responsive styles, Socket.IO client, interface scripts
tests/                Isolated backend regression tests
docs/                 Genuine local browser screenshots
```

Socket.IO browser library: [MIT license](static/vendor/socket.io-client-LICENSE). QuizArena source is retained from the original educational project and strengthened as a portfolio showcase.
