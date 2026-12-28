"""QuizArena: single-process live multiplayer trivia and SQLite results."""
import os
import random
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, g, redirect, render_template, request, session, url_for, abort, jsonify
from flask_socketio import SocketIO, emit, join_room

from seed_questions import QUESTIONS

DB_PATH = Path(os.environ.get("QUIZARENA_DB", Path(__file__).with_name("quizarena.db")))
QUESTION_TIME = 15
REVEAL_TIME = 5
QUESTIONS_PER_GAME = 8
MAX_ROOMS = 100
MAX_PLAYERS = 30
ROOM_TTL = 3600

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("QUIZARENA_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("QUIZARENA_SECURE_COOKIE") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)
socketio = SocketIO(app, async_mode="threading", max_http_buffer_size=16 * 1024)
rooms = {}
# Every socket has exactly one authorized game scope, independent of the reusable room code.
socket_scopes = {}
lock = threading.RLock()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_db(_exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL,
        question_text TEXT NOT NULL, option_a TEXT NOT NULL, option_b TEXT NOT NULL,
        option_c TEXT NOT NULL, option_d TEXT NOT NULL,
        correct_option TEXT NOT NULL CHECK(correct_option IN ('a','b','c','d'))
    );
    CREATE TABLE IF NOT EXISTS games (
        id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS players (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        game_id TEXT NOT NULL REFERENCES games(id),
        nickname TEXT NOT NULL, score INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS answers (
        id INTEGER PRIMARY KEY AUTOINCREMENT, game_id TEXT NOT NULL REFERENCES games(id),
        player_id INTEGER NOT NULL REFERENCES players(id),
        question_id INTEGER NOT NULL REFERENCES questions(id),
        selected_option TEXT, is_correct INTEGER NOT NULL, points_earned INTEGER NOT NULL,
        UNIQUE(game_id, player_id, question_id)
    );
    """)
    if db.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 0:
        db.executemany("""INSERT INTO questions
            (category,question_text,option_a,option_b,option_c,option_d,correct_option)
            VALUES (?,?,?,?,?,?,?)""", QUESTIONS)
    db.commit()


def identity():
    if "identity" not in session:
        session["identity"] = secrets.token_urlsafe(24)
    return session["identity"]


def csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


@app.context_processor
def csrf_context():
    return {"csrf_token": csrf}


@app.before_request
def protect_forms():
    if request.method == "POST":
        token = session.get("csrf")
        provided = request.form.get("csrf_token", "")
        # compare_digest on non-ASCII strings raises TypeError. Compare encoded bytes
        # instead, so a malformed token is a normal forbidden request, not a 500.
        if not token or not secrets.compare_digest(token.encode(), provided.encode()):
            abort(403)


@app.after_request
def headers(response):
    response.headers.update({
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self' ws: wss:; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        ),
    })
    if not request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def game_channel(room):
    return f"game:{room['game_id']}"


def bind_socket(room, role, token):
    sid = request.sid
    scope = (room["game_id"], role, token)
    old = socket_scopes.get(sid)
    if old is not None and old != scope:
        return False
    socket_scopes[sid] = scope
    join_room(game_channel(room))
    return True


def prune_rooms():
    now = time.monotonic()
    for code, room in list(rooms.items()):
        if room["status"] in {"lobby", "finished", "aborted"} and now - room["touched"] > ROOM_TTL:
            channel = game_channel(room)
            socketio.emit("game_error", {"message": "This room has expired. Return home to join a new one."}, to=channel)
            socketio.close_room(channel)
            for sid, scope in list(socket_scopes.items()):
                if scope[0] == room["game_id"]:
                    del socket_scopes[sid]
            del rooms[code]


def room_code():
    # Codes are only a temporary lobby identifier; historical games use UUID-like IDs.
    if len(rooms) >= MAX_ROOMS:
        return None
    while True:
        code = f"{secrets.randbelow(10000):04d}"
        if code not in rooms:
            return code


@app.route("/")
def index():
    identity()
    return render_template("index.html")


@app.route("/health")
def health():
    get_db().execute("SELECT 1")
    return jsonify(status="ok")


@app.route("/create_room", methods=["POST"])
def create_room():
    with lock:
        prune_rooms()
        code = room_code()
        if code is None:
            return render_template("index.html", join_error="Server room limit reached. Try later."), 503
        questions = get_db().execute("SELECT * FROM questions").fetchall()
        if not questions:
            return render_template("index.html", join_error="Question bank is empty."), 503
        game_id = secrets.token_hex(16)
        get_db().execute("INSERT INTO games VALUES (?, 'lobby', ?)",
                         (game_id, datetime.now(timezone.utc).isoformat()))
        get_db().commit()
        rooms[code] = {
            "game_id": game_id, "owner": identity(), "status": "lobby", "index": -1,
            "questions": random.sample(questions, min(QUESTIONS_PER_GAME, len(questions))),
            "players": {}, "answers": {}, "touched": time.monotonic(), "phase": "lobby",
            "host_sids": set(), "last_reveal": None, "standings": None,
        }
    return redirect(url_for("host_view", room_code=code))


@app.route("/host/<room_code>")
def host_view(room_code):
    with lock:
        room = rooms.get(room_code)
        if not room or room["owner"] != session.get("identity"):
            abort(403)
    return render_template("host.html", room_code=room_code)


@app.route("/join", methods=["POST"])
def join():
    code = request.form.get("room_code", "").strip()
    name = request.form.get("nickname", "").strip()
    token = identity()
    if not name or len(name) > 16 or not name.isprintable():
        return render_template("index.html", join_error="Use a printable nickname of 1–16 characters."), 400
    with lock:
        prune_rooms()
        room = rooms.get(code)
        if not room:
            return render_template("index.html", join_error="Room not found. Check the code."), 404
        if token in room["players"]:
            return redirect(url_for("play_view", room_code=code))
        if room["owner"] == token:
            return render_template("index.html", join_error="Open an incognito window or a different phone to join your own room."), 400
        if room["status"] != "lobby":
            return render_template("index.html", join_error="This game has already started."), 409
        if len(room["players"]) >= MAX_PLAYERS:
            return render_template("index.html", join_error="This room is full."), 409
        if any(player["name"].casefold() == name.casefold() for player in room["players"].values()):
            return render_template("index.html", join_error="That nickname is taken in this room."), 409
        db = get_db()
        cur = db.execute("INSERT INTO players(game_id,nickname) VALUES (?,?)", (room["game_id"], name))
        db.commit()
        room["players"][token] = {"id": cur.lastrowid, "name": name, "score": 0, "sids": set()}
        room["touched"] = time.monotonic()
    return redirect(url_for("play_view", room_code=code))


@app.route("/play/<room_code>")
def play_view(room_code):
    with lock:
        room = rooms.get(room_code)
        player = room["players"].get(session.get("identity")) if room else None
        if player is None:
            abort(403)
    return render_template("play.html", room_code=room_code, nickname=player["name"])


@app.route("/hall-of-fame")
def hall_of_fame():
    top = get_db().execute("""
        SELECT players.nickname AS nickname, players.score AS score, games.created_at AS created_at
        FROM players JOIN games ON players.game_id = games.id
        WHERE games.status='finished'
        ORDER BY players.score DESC, players.id LIMIT 10
    """).fetchall()
    return render_template("hall_of_fame.html", top=top)


def broadcast_players(code, room):
    if room["status"] == "lobby":
        names = [p["name"] for p in room["players"].values() if p["sids"]]
        socketio.emit("player_list", {"players": names}, to=game_channel(room))


def question_payload(room):
    q = room["questions"][room["index"]]
    return {
        "index": room["index"] + 1, "total": len(room["questions"]),
        "category": q["category"], "question": q["question_text"],
        "options": {k: q[f"option_{k}"] for k in "abcd"},
        "duration": max(0, room["deadline"] - time.monotonic()),
        "full_duration": QUESTION_TIME,
    }


def sync_state(room, token=None):
    phase = room["phase"]
    if phase == "lobby":
        emit("player_list", {"players": [p["name"] for p in room["players"].values() if p["sids"]]})
    if phase == "question":
        emit("new_question", question_payload(room))
        if token in room["answers"]:
            emit("answer_received", {"index": room["index"] + 1})
    elif phase == "reveal":
        emit("new_question", question_payload(room))
        emit("reveal_answer", room["last_reveal"])
    elif phase == "finished":
        emit("game_over", {"standings": room["standings"]})
    elif phase == "aborted":
        emit("game_error", {"message": "The game could not be completed. Return home to start a new room."})


def socket_room(data):
    if not isinstance(data, dict):
        return None, None
    code = data.get("room_code")
    return (code, rooms.get(code)) if isinstance(code, str) else (None, None)


@socketio.on("host_join")
def on_host_join(data):
    with lock:
        code, room = socket_room(data)
        if not room or room["owner"] != session.get("identity"):
            return {"ok": False, "message": "Host access denied."}
        if not bind_socket(room, "host", session.get("identity")):
            return {"ok": False, "message": "This connection already belongs to another room."}
        room["host_sids"].add(request.sid)
        room["touched"] = time.monotonic()
        sync_state(room)
        return {"ok": True}


@socketio.on("player_join")
def on_player_join(data):
    with lock:
        code, room = socket_room(data)
        token = session.get("identity")
        if not room or token not in room["players"]:
            return {"ok": False, "message": "Player access denied. Rejoin from home."}
        if not bind_socket(room, "player", token):
            return {"ok": False, "message": "This connection already belongs to another room."}
        room["players"][token]["sids"].add(request.sid)
        room["touched"] = time.monotonic()
        broadcast_players(code, room)
        sync_state(room, token)
        return {"ok": True}


@socketio.on("start_game")
def on_start_game(data):
    with lock:
        code, room = socket_room(data)
        if not room or session.get("identity") != room["owner"] or request.sid not in room["host_sids"]:
            return {"ok": False, "message": "Only the room host can start a game."}
        if room["status"] != "lobby":
            return {"ok": False, "message": "Game already started."}
        if not any(p["sids"] for p in room["players"].values()):
            return {"ok": False, "message": "At least one connected player is required."}
        try:
            with get_db() as db:
                db.execute("UPDATE games SET status='running' WHERE id=?", (room["game_id"],))
            room["status"] = "running"
            socketio.start_background_task(run_game, code)
        except Exception:
            app.logger.exception("Could not start game %s", room["game_id"])
            abort_game(room)
            return {"ok": False, "message": "Could not start this game. Return home and try again."}
        return {"ok": True}


def abort_game(room):
    """Never leave a failed game in a running state or publish partial results."""
    room["status"] = room["phase"] = "aborted"
    room["touched"] = time.monotonic()
    try:
        db = get_db()
        db.rollback()
        with db:
            db.execute("UPDATE games SET status='aborted' WHERE id=?", (room["game_id"],))
    except sqlite3.Error:
        # Even if storage is unavailable, the live room must end. On restart, unfinished
        # database games are not eligible for the Hall of Fame.
        app.logger.exception("Could not record abort for game %s", room["game_id"])
    socketio.emit("game_error", {"message": "The game could not be completed. Return home to start a new room."}, to=game_channel(room))


def run_game(code):
    with app.app_context():
        room = rooms[code]
        channel = game_channel(room)
        try:
            for idx in range(len(room["questions"])):
                with lock:
                    room["index"] = idx
                    room["answers"] = {}
                    room["phase"] = "question"
                    room["started"] = time.monotonic()
                    room["deadline"] = room["started"] + QUESTION_TIME
                    socketio.emit("new_question", question_payload(room), to=channel)
                socketio.sleep(QUESTION_TIME)
                with lock:
                    reveal_and_score(code, room)
                socketio.sleep(REVEAL_TIME)
            with lock:
                # Publish final standings only after the durable finish succeeds.
                with get_db() as db:
                    db.execute("UPDATE games SET status='finished' WHERE id=?", (room["game_id"],))
                room["status"] = room["phase"] = "finished"
                room["touched"] = time.monotonic()
                room["standings"] = standings(room)
                socketio.emit("game_over", {"standings": room["standings"]}, to=channel)
        except Exception:
            app.logger.exception("Game %s ended unexpectedly", room["game_id"])
            with lock:
                abort_game(room)


@socketio.on("submit_answer")
def on_submit_answer(data):
    with lock:
        code, room = socket_room(data)
        token = session.get("identity")
        now = time.monotonic()
        if not room or token not in room["players"] or request.sid not in room["players"][token]["sids"]:
            return {"ok": False, "message": "Player access denied."}
        if room["phase"] != "question" or now >= room["deadline"]:
            return {"ok": False, "message": "Time is up."}
        if type(data.get("index")) is not int or data["index"] != room["index"] + 1:
            return {"ok": False, "message": "That question has expired."}
        option = data.get("option")
        if option not in ("a", "b", "c", "d"):
            return {"ok": False, "message": "Invalid answer."}
        if token in room["answers"]:
            emit("answer_received", {"index": room["index"] + 1})
            return {"ok": False, "message": "Answer already received."}
        room["answers"][token] = {"option": option, "elapsed": now - room["started"]}
        # Keep another tab belonging to the same participant in sync immediately.
        for sid in room["players"][token]["sids"]:
            socketio.emit("answer_received", {"index": room["index"] + 1}, to=sid)
        return {"ok": True}


def standings(room):
    return sorted(
        ({"name": p["name"], "score": p["score"]} for p in room["players"].values()),
        key=lambda p: (-p["score"], p["name"].casefold()),
    )


def reveal_and_score(code, room):
    if room["phase"] != "question":
        return
    q = room["questions"][room["index"]]
    correct = q["correct_option"]
    results, updates = [], []
    # Calculate without changing memory. Commit all scores/answers in a transaction
    # so neither memory nor the leaderboard can reflect partial database writes.
    with get_db() as db:
        for token, player in room["players"].items():
            ans = room["answers"].get(token)
            is_correct = bool(ans and ans["option"] == correct)
            points = int(100 + 900 * max(0, 1 - ans["elapsed"] / QUESTION_TIME)) if is_correct else 0
            total = player["score"] + points
            db.execute("""INSERT INTO answers(game_id,player_id,question_id,selected_option,is_correct,points_earned)
                VALUES (?,?,?,?,?,?)""", (
                room["game_id"], player["id"], q["id"], ans["option"] if ans else None, int(is_correct), points,
            ))
            db.execute("UPDATE players SET score=? WHERE id=?", (total, player["id"]))
            updates.append((player, total))
            results.append({"name": player["name"], "score": total, "gained": points, "correct": is_correct})
    for player, total in updates:
        player["score"] = total
    room["phase"] = "reveal"
    results.sort(key=lambda p: (-p["score"], p["name"].casefold()))
    room["last_reveal"] = {"index": room["index"] + 1, "correct_option": correct, "leaderboard": results}
    socketio.emit("reveal_answer", room["last_reveal"], to=game_channel(room))


@socketio.on("disconnect")
def on_disconnect(*_args):
    with lock:
        sid = request.sid
        scope = socket_scopes.pop(sid, None)
        if scope is None:
            return
        game_id, role, token = scope
        # The code may have been reused: never touch another game's membership.
        for code, room in rooms.items():
            if room["game_id"] != game_id:
                continue
            if role == "host":
                room["host_sids"].discard(sid)
            else:
                player = room["players"].get(token)
                if player:
                    player["sids"].discard(sid)
                    broadcast_players(code, room)
            room["touched"] = time.monotonic()
            break


if __name__ == "__main__":
    with app.app_context():
        init_db()
    socketio.run(app, host=os.environ.get("QUIZARENA_HOST", "127.0.0.1"),
                 port=int(os.environ.get("PORT", 5000)), debug=False, allow_unsafe_werkzeug=True)
