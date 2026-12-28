"use strict";
const socket = io({ autoConnect: false });
const roomCode = document.body.dataset.room;
const byId = (id) => document.getElementById(id);
const screens = {
  lobby: byId("screen-lobby"),
  question: byId("screen-question"),
  leaderboard: byId("screen-leaderboard"),
  final: byId("screen-final"),
};
let timerInterval, revealTimer;
let activeQuestion = 0;
let playerCount = 0;
let started = false;
function showScreen(name) {
  Object.values(screens).forEach((el) => el.classList.remove("active"));
  screens[name].classList.add("active");
}
function error(message = "") { byId("event-error").textContent = message; }
function status(message) { byId("connection-status").textContent = message; }
function startButton() { byId("start-btn").disabled = started || !socket.connected || playerCount === 0; }
socket.on("connect", () => {
  status("Connected");
  error();
  socket.emit("host_join", { room_code: roomCode }, (r) => {
    if (!r.ok) error(r.message);
    startButton();
  });
});
socket.on("disconnect", () => { status("Reconnecting…"); startButton(); });
socket.on("connect_error", () => status("Connection unavailable"));
byId("copy-code").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(roomCode); byId("copy-code").textContent = "Room code copied"; }
  catch { byId("copy-code").textContent = "Room code: " + roomCode; }
});
byId("start-btn").addEventListener("click", () => {
  if (started) return;
  started = true;
  startButton();
  socket.emit("start_game", { room_code: roomCode }, (r) => {
    if (!r.ok) { error(r.message); started = false; startButton(); }
  });
});
socket.on("player_list", (data) => {
  const list = byId("player-list");
  list.replaceChildren();
  data.players.forEach((name) => {
    const chip = document.createElement("div");
    chip.className = "player-chip";
    chip.textContent = name;
    list.appendChild(chip);
  });
  playerCount = data.players.length;
  byId("player-count").textContent = playerCount;
  startButton();
});
socket.on("new_question", (q) => {
  clearTimeout(revealTimer);
  started = true;
  activeQuestion = q.index;
  showScreen("question");
  byId("q-progress").textContent = `Question ${q.index} / ${q.total}`;
  byId("q-category").textContent = q.category;
  byId("q-text").textContent = q.question;
  Object.entries(q.options).forEach(([key, value]) => {
    const el = byId("opt-" + key);
    el.querySelector(".opt-text").textContent = value;
    el.classList.remove("correct", "wrong");
  });
  const bar = byId("timer-bar");
  const deadline = performance.now() + q.duration * 1000;
  function tick() {
    const left = Math.max(0, deadline - performance.now());
    byId("timer-count").textContent = Math.ceil(left / 1000);
    bar.style.width = `${100 * left / (q.full_duration * 1000)}%`;
    if (!left) clearInterval(timerInterval);
  }
  clearInterval(timerInterval);
  tick();
  timerInterval = setInterval(tick, 100);
});
socket.on("reveal_answer", (data) => {
  clearInterval(timerInterval);
  const current = activeQuestion;
  for (const key of "abcd") byId("opt-" + key).classList.add(key === data.correct_option ? "correct" : "wrong");
  revealTimer = setTimeout(() => {
    if (activeQuestion !== current) return;
    renderLeaderboard(data.leaderboard);
    showScreen("leaderboard");
  }, 1200);
});
function renderLeaderboard(list) {
  const el = byId("leaderboard-list");
  el.replaceChildren();
  const maxScore = Math.max(...list.map((p) => p.score), 1);
  list.slice(0, 8).forEach((p, i) => {
    const row = document.createElement("div");
    row.className = "lb-row";
    function span(cls, txt) { const e = document.createElement("span"); e.className = cls; e.textContent = txt; return e; }
    const track = document.createElement("div"), bar = document.createElement("div");
    track.className = "lb-bar-track"; bar.className = "lb-bar"; bar.style.width = `${100 * p.score / maxScore}%`;
    track.append(bar);
    // Text nodes ensure names supplied by players never become HTML.
    row.append(span("lb-rank", i + 1), span("lb-name", p.name), track, span("lb-score", p.score));
    el.append(row);
  });
}
socket.on("game_over", (data) => {
  clearTimeout(revealTimer); clearInterval(timerInterval);
  showScreen("final");
  const slotForRank = ["podium-1", "podium-2", "podium-3"];
  slotForRank.forEach((id, i) => {
    const slot = byId(id), p = data.standings[i];
    slot.querySelector(".podium-name").textContent = p ? p.name : "—";
    slot.querySelector(".podium-score").textContent = p ? p.score : "—";
  });
});
socket.connect();
