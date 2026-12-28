"use strict";
const socket = io({ autoConnect: false });
const roomCode = document.body.dataset.room;
const nickname = document.body.dataset.nickname;
const byId = (id) => document.getElementById(id);
const screens = {
  waiting: byId("screen-waiting"), question: byId("screen-question"),
  answered: byId("screen-answered"), final: byId("screen-final"), failed: byId("screen-error"),
};
let locked = false, index = 0, timer, phase = "waiting";
function showScreen(name) {
  Object.values(screens).forEach((el) => el.classList.remove("active"));
  screens[name].classList.add("active");
}
function error(message = "") { byId("event-error").textContent = message; }
function status(message) { byId("connection-status").textContent = message; }
function disableButtons(disabled) { document.querySelectorAll(".answer-btn").forEach(b => b.disabled = disabled); }
function requestSync() {
  status("Syncing…");
  disableButtons(true);
  socket.timeout(4000).emit("player_join", { room_code: roomCode }, (err, r) => {
    if (err) { status("Sync timed out"); error("Refresh this page to reconnect."); return; }
    if (!r.ok) { status("Room unavailable"); error(r.message); return; }
    if (phase !== "failed") status("Connected");
  });
}
socket.on("connect", () => { error(); requestSync(); });
socket.on("disconnect", () => { status("Reconnecting…"); disableButtons(true); });
socket.on("connect_error", () => status("Connection unavailable"));
socket.on("new_question", (q) => {
  error(); index = q.index; locked = false; phase = "question";
  showScreen("question");
  byId("p-progress").textContent = `Question ${q.index} / ${q.total}`;
  byId("p-question").textContent = q.question;
  byId("p-feedback").textContent = "";
  byId("p-feedback").className = "feedback";
  Object.entries(q.options).forEach(([key, value]) => {
    const btn = byId("btn-" + key);
    btn.classList.remove("correct", "wrong", "selected");
    btn.querySelector(".answer-text").textContent = value;
  });
  const deadline = performance.now() + q.duration * 1000;
  disableButtons(q.duration <= 0);
  function tick() {
    let left = Math.max(0, deadline - performance.now());
    byId("p-timer").textContent = Math.ceil(left / 1000);
    if (!left) { disableButtons(true); clearInterval(timer); }
  }
  clearInterval(timer); tick(); timer = setInterval(tick, 100);
});
document.querySelectorAll(".answer-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (locked || !socket.connected || phase !== "question") return;
    locked = true; disableButtons(true);
    const sentIndex = index;
    socket.timeout(4000).emit("submit_answer", {room_code: roomCode, option: btn.dataset.option, index}, (err, r) => {
      if (sentIndex !== index || phase !== "question") return;
      if (err) { requestSync(); return; } // Reconcile before permitting a retry.
      if (!r.ok) error(r.message);
    });
  });
});
socket.on("answer_received", (data) => {
  if (data.index !== index || phase !== "question") return;
  phase = "answered"; locked = true; disableButtons(true); showScreen("answered");
});
socket.on("reveal_answer", (data) => {
  if (data.index !== index || !["question", "answered"].includes(phase)) return;
  phase = "reveal";
  locked = true; disableButtons(true); clearInterval(timer); showScreen("question");
  byId("btn-" + data.correct_option).classList.add("correct");
  const mine = data.leaderboard.find((p) => p.name === nickname);
  const feedback = byId("p-feedback");
  feedback.textContent = mine && mine.correct ? `Correct! +${mine.gained} · Total ${mine.score}` : "Not quite — next round!";
  feedback.className = "feedback " + (mine && mine.correct ? "good" : "bad");
});
socket.on("game_over", (data) => {
  phase = "finished";
  clearInterval(timer); showScreen("final");
  const rank = data.standings.findIndex((p) => p.name === nickname);
  byId("final-rank").textContent = rank >= 0 ? `#${rank + 1}` : "—";
  byId("final-score").textContent = rank >= 0 ? data.standings[rank].score : "0";
});
socket.on("game_error", (data) => {
  phase = "failed"; locked = true; clearInterval(timer); disableButtons(true);
  byId("game-error-message").textContent = data.message;
  status("Room ended"); showScreen("failed");
});
socket.connect();
