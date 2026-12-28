import time
import pytest

import app as qa


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(qa, "DB_PATH", tmp_path / "quiz.db")
    qa.rooms.clear()
    qa.app.config.update(TESTING=True)
    with qa.app.app_context():
        qa.init_db()
    yield
    qa.rooms.clear()


def post(client, path, data=None):
    client.get("/")
    with client.session_transaction() as session:
        csrf = session["csrf"]
    return client.post(path, data={**(data or {}), "csrf_token": csrf})


def create():
    host = qa.app.test_client()
    r = post(host, "/create_room")
    assert r.status_code == 302
    return host, r.location.rsplit("/", 1)[1]


def player(code, name="Sample"):
    client = qa.app.test_client()
    assert post(client, "/join", {"room_code": code, "nickname": name}).status_code == 302
    sio = qa.socketio.test_client(qa.app, flask_test_client=client)
    assert sio.emit("player_join", {"room_code": code}, callback=True)["ok"]
    return client, sio


def host_socket(host, code):
    sio = qa.socketio.test_client(qa.app, flask_test_client=host)
    assert sio.emit("host_join", {"room_code": code}, callback=True)["ok"]
    return sio


def event(sio, name):
    return next((msg["args"][0] for msg in sio.get_received() if msg["name"] == name), None)


def round_open(room, age=0):
    room.update(index=0, phase="question", started=time.monotonic()-age,
                deadline=time.monotonic()+qa.QUESTION_TIME-age)


def test_seed_health_and_public_home():
    client = qa.app.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/health").json == {"status": "ok"}
    with qa.app.app_context():
        assert qa.get_db().execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 24


def test_csrf():
    assert qa.app.test_client().post("/create_room").status_code == 403


def test_host_page_and_socket_authorization():
    host, code = create()
    stranger = qa.app.test_client()
    assert host.get(f"/host/{code}").status_code == 200
    assert stranger.get(f"/host/{code}").status_code == 403
    sock = qa.socketio.test_client(qa.app, flask_test_client=stranger)
    assert not sock.emit("host_join", {"room_code": code}, callback=True)["ok"]
    assert not sock.emit("start_game", {"room_code": code}, callback=True)["ok"]


def test_player_page_requires_join():
    _, code = create()
    client = qa.app.test_client()
    assert client.get(f"/play/{code}").status_code == 403


def test_duplicate_names_and_validation():
    _, code = create()
    player(code, "Tester")
    c = qa.app.test_client()
    assert post(c, "/join", {"room_code": code, "nickname": "tester"}).status_code == 409
    assert post(c, "/join", {"room_code": code, "nickname": "x"*17}).status_code == 400


def test_lobby_broadcast():
    host, code = create()
    sock = host_socket(host, code)
    sock.get_received()
    player(code, "Nova")
    assert event(sock, "player_list") == {"players": ["Nova"]}


def test_only_one_start_and_no_empty_start(monkeypatch):
    host, code = create()
    sock = host_socket(host, code)
    calls = []
    monkeypatch.setattr(qa.socketio, "start_background_task", lambda *args: calls.append(args))
    assert not sock.emit("start_game", {"room_code": code}, callback=True)["ok"]
    _, p = player(code)
    assert not p.emit("start_game", {"room_code": code}, callback=True)["ok"]
    assert sock.emit("start_game", {"room_code": code}, callback=True)["ok"]
    assert not sock.emit("start_game", {"room_code": code}, callback=True)["ok"]
    assert len(calls) == 1


def test_late_join_rejected():
    _, code = create()
    qa.rooms[code]["status"] = "running"
    assert post(qa.app.test_client(), "/join", {"room_code": code, "nickname": "Late"}).status_code == 409


def test_answers_bound_to_identity_question_and_deadline():
    host, code = create()
    hs = host_socket(host, code)
    _, ps = player(code)
    room = qa.rooms[code]
    round_open(room)
    payload = {"room_code": code, "index": 1, "option": room["questions"][0]["correct_option"]}
    assert not hs.emit("submit_answer", payload, callback=True)["ok"]
    assert not ps.emit("submit_answer", {**payload, "index": 2}, callback=True)["ok"]
    assert not ps.emit("submit_answer", {**payload, "option": "x"}, callback=True)["ok"]
    assert ps.emit("submit_answer", payload, callback=True)["ok"]
    assert not ps.emit("submit_answer", payload, callback=True)["ok"]
    room["deadline"] = time.monotonic()-1
    assert not ps.emit("submit_answer", payload, callback=True)["ok"]


def test_reconnect_preserves_identity_and_answer():
    _, code = create()
    client, ps = player(code)
    room = qa.rooms[code]
    round_open(room)
    ps.emit("submit_answer", {"room_code": code, "index": 1, "option": "a"}, callback=True)
    ps.disconnect()
    second = qa.socketio.test_client(qa.app, flask_test_client=client)
    assert second.emit("player_join", {"room_code": code}, callback=True)["ok"]
    messages = [m["name"] for m in second.get_received()]
    assert "new_question" in messages and "answer_received" in messages
    assert len(room["players"]) == 1
    assert not second.emit("submit_answer", {"room_code": code, "index": 1, "option": "b"}, callback=True)["ok"]


def test_reveal_scores_once_and_persists():
    _, code = create()
    _, p = player(code)
    room = qa.rooms[code]
    round_open(room)
    correct = room["questions"][0]["correct_option"]
    p.emit("submit_answer", {"room_code": code, "index": 1, "option": correct}, callback=True)
    with qa.app.app_context():
        qa.reveal_and_score(code, room)
        qa.reveal_and_score(code, room)
        answer = qa.get_db().execute("SELECT * FROM answers").fetchall()
        assert len(answer) == 1 and answer[0]["is_correct"] == 1
        assert 100 <= answer[0]["points_earned"] <= 1000
    assert event(p, "reveal_answer")["correct_option"] == correct


def test_question_does_not_leak_solution():
    _, code = create()
    room = qa.rooms[code]
    round_open(room)
    assert "correct_option" not in qa.question_payload(room)


def test_unique_persisted_game_ids(monkeypatch):
    _, code = create()
    first = qa.rooms[code]["game_id"]
    del qa.rooms[code]
    monkeypatch.setattr(qa.secrets, "randbelow", lambda n: int(code))
    _, code2 = create()
    assert code == code2 and qa.rooms[code2]["game_id"] != first


def test_malformed_socket_payload():
    host, _ = create()
    sock = qa.socketio.test_client(qa.app, flask_test_client=host)
    assert not sock.emit("host_join", [], callback=True)["ok"]
    assert not sock.emit("submit_answer", {"room_code": ["bad"]}, callback=True)["ok"]


def test_real_background_game_completes(monkeypatch):
    monkeypatch.setattr(qa, "QUESTION_TIME", .2)
    monkeypatch.setattr(qa, "REVEAL_TIME", .05)
    monkeypatch.setattr(qa, "QUESTIONS_PER_GAME", 1)
    host, code = create()
    hs = host_socket(host, code)
    _, ps = player(code)
    assert hs.emit("start_game", {"room_code": code}, callback=True)["ok"]
    room = qa.rooms[code]
    start = time.monotonic()
    while room["phase"] != "question" and time.monotonic() - start < 2:
        time.sleep(.005)
    assert ps.emit("submit_answer", {"room_code": code, "index": 1,
        "option": room["questions"][0]["correct_option"]}, callback=True)["ok"]
    while room["status"] != "finished" and time.monotonic() - start < 2:
        time.sleep(.005)
    assert room["status"] == "finished"
    assert room["standings"][0]["score"] > 0
    with qa.app.app_context():
        assert qa.get_db().execute("SELECT status FROM games").fetchone()[0] == "finished"
    assert b"Sample" in host.get("/hall-of-fame").data
