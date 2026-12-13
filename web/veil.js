"use strict";
/* Veil Protocol — in-browser simulation. RESEARCH TOY, not secure messaging.
   No network, no cryptography: invented people, invented messages, and an
   observer that only ever sees what the selected policy leaks. */

const NAMES = ["Ada","Ben","Cleo","Dev","Esme","Finn","Gia","Hugo","Ines","Jonas"];
const SCENARIOS = {
  normal:        { users: 8,  p: 0.18 },
  sparse:        { users: 8,  p: 0.05 },
  busy:          { users: 10, p: 0.35 },
  bursty:        { users: 8,  p: 0.03, burstP: 0.55 },
  small_network: { users: 3,  p: 0.22 },
  intersection:  { users: 8,  p: 0.02, fixedPairs: true },
};
const POLICY_TEXT = {
  plain_e2e: {
    title: "Plain E2E: every link in the open",
    caption: "Content is encrypted, metadata is not. The observer sees exact sender, receiver, time and size — so each sender→receiver line is drawn exposed, and every guess is correct.",
    how: "How the observer guesses: it does not have to. Sender and receiver are both visible on the wire.",
  },
  tor_like: {
    title: "Tor-like: no direct link, but the edges leak",
    caption: "Messages cross three relays (drawn as one box). The observer cannot see through, but it watches both edges: a burst of a certain size leaves a sender, and a similar burst reaches a receiver a few ticks later.",
    how: "How the observer guesses: timing + size correlation between entry and exit bursts. When a match looks unique, it also learns that pair for next time — watch the intersection scenario.",
  },
  veil: {
    title: "Veil: constant streams in, shuffled deliveries out",
    caption: "Every person sends identical fixed-size cells at a constant rate, whether or not they have anything to say. The mix holds cells, then releases real deliveries shuffled. Cover cells die inside the mix. Inbound cells all look the same because, on the wire, they are.",
    how: "How the observer guesses: it sees constant streams in and shuffled deliveries out, so it can only pick a sender at random from everyone. It never gets a confident match to learn from.",
  },
  veil_no_cover: {
    title: "Veil without cover: the ablation",
    caption: "Padding, mix delays and sealed sender — but people only send when they have something real. Now being active at all is the leak: the observer knows exactly who sent into each batch.",
    how: "How the observer guesses: it chooses among only the people who sent into that batch. When just one person sent, it learns that pair — and repeated pairs give the game away.",
  },
};

const $ = (id) => document.getElementById(id);
const canvas = $("stage"), ctx = canvas.getContext("2d");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Deterministic RNG so runs are comparable across policies. */
function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const state = {
  policy: "veil", scenario: "normal", coverRate: 1,
  running: !reducedMotion, tick: 0, users: 8,
  rng: mulberry32(42), packets: [], mix: [], queues: [],
  entryLog: [], learned: new Map(), // receiver -> Map(sender -> count), from confident matches only
  stats: null, lastTickAt: 0, msgSeq: 0,
};

function freshStats() {
  return { generated: 0, delivered: 0, guesses: 0, correct: 0,
           wireCells: 0, latencySum: 0, anonSum: 0 };
}

function reset() {
  state.tick = 0;
  state.users = SCENARIOS[state.scenario].users;
  state.rng = mulberry32(42);
  state.packets = []; state.mix = []; state.entryLog = [];
  state.learned = new Map();
  state.queues = Array.from({ length: state.users }, () => []);
  state.stats = freshStats();
  state.msgSeq = 0;
  $("guessLog").innerHTML = '<li class="empty">No deliveries yet — guesses will appear here.</li>';
  updatePolicyText(); updateCounters(); draw(performance.now());
}

const rand = () => state.rng();
const pick = (arr) => arr[Math.floor(rand() * arr.length)];
function shuffle(arr) {
  for (let i = arr.length - 1; i > 0; i--) {
    const j = Math.floor(rand() * (i + 1));
    [arr[i], arr[j]] = [arr[j], arr[i]];
  }
  return arr;
}

/* ---------- geometry ---------- */
const W = 960, H = 540;
function userPos(i, side) {
  const n = state.users;
  const y = n === 1 ? H / 2 : 78 + (i * (H - 156)) / (n - 1);
  return { x: side === "left" ? 118 : W - 118, y };
}
const mixPos = () => ({ x: W / 2, y: H / 2 });
function endpoint(ep) {
  if (ep === "mix") return mixPos();
  return userPos(ep.index, ep.side);
}

function addPacket(from, to, opts = {}) {
  const instant = reducedMotion && !state.running;
  state.packets.push({
    from, to, start: performance.now() + (opts.delay || 0),
    dur: instant ? 1 : (opts.dur || 650),
    color: opts.color || "#5b6b7c", r: opts.r || 5,
    line: !!opts.line, dashed: !!opts.dashed,
  });
}

/* ---------- message generation (same trace shape for every policy) ---------- */
function generateMessages() {
  const sc = SCENARIOS[state.scenario];
  const msgs = [];
  const burst = sc.burstP && (state.tick % 12) < 3;
  for (let s = 0; s < state.users; s++) {
    let p = burst ? sc.burstP : sc.p, receiver = null;
    if (sc.fixedPairs && s % 2 === 0) { p = 0.45; receiver = s + 1; }
    if (rand() < p) {
      if (receiver === null) {
        do { receiver = Math.floor(rand() * state.users); } while (receiver === s);
      }
      msgs.push({ id: ++state.msgSeq, sender: s, receiver,
                  born: state.tick, size: 1 + Math.floor(rand() * 3) });
    }
  }
  state.stats.generated += msgs.length;
  return msgs;
}

/* ---------- observer ---------- */
function learn(receiver, sender) {
  if (!state.learned.has(receiver)) state.learned.set(receiver, new Map());
  const m = state.learned.get(receiver);
  m.set(sender, (m.get(sender) || 0) + 1);
}
function learnedGuess(receiver, candidates) {
  const m = state.learned.get(receiver);
  if (!m) return null;
  let best = null, bestN = 0;
  for (const [sender, n] of m) {
    if (candidates.includes(sender) && n > bestN) { best = sender; bestN = n; }
  }
  return best;
}

function deliver(msg, candidates, guess, latencyTicks) {
  const st = state.stats;
  st.delivered++; st.guesses++;
  const correct = guess === msg.sender;
  if (correct) st.correct++;
  st.latencySum += latencyTicks;
  st.anonSum += candidates;
  logGuess(guess, msg.receiver, correct);
}

function logGuess(guess, receiver, correct) {
  const log = $("guessLog");
  const empty = log.querySelector(".empty");
  if (empty) empty.remove();
  const li = document.createElement("li");
  li.innerHTML = `Guesses <strong>${NAMES[guess]} → ${NAMES[receiver]}</strong> — ` +
    (correct ? '<span class="ok">correct, link exposed</span>'
             : '<span class="miss">wrong, link hidden</span>');
  log.prepend(li);
  while (log.children.length > 6) log.lastChild.remove();
}

/* ---------- one tick per policy ---------- */
function tickPlain(msgs) {
  state.stats.wireCells += msgs.length;
  for (const m of msgs) {
    addPacket({ side: "left", index: m.sender }, { side: "right", index: m.receiver },
              { color: "#f5b544", r: 4 + m.size, line: true, dur: 800 });
    deliver(m, 1, m.sender, 1);
  }
}

function tickTor(msgs) {
  state.stats.wireCells += msgs.length;
  for (const m of msgs) {
    state.entryLog.push({ sender: m.sender, tick: state.tick, size: m.size });
    addPacket({ side: "left", index: m.sender }, "mix",
              { color: "#b79cff", r: 3 + m.size * 2, dashed: true });
    state.mix.push({ msg: m, release: state.tick + 2 + Math.floor(rand() * 3) });
  }
  releaseTor();
}
function releaseTor() {
  const due = state.mix.filter((e) => e.release <= state.tick);
  state.mix = state.mix.filter((e) => e.release > state.tick);
  for (const { msg } of shuffle(due)) {
    addPacket("mix", { side: "right", index: msg.receiver },
              { color: "#b79cff", r: 3 + msg.size * 2, dashed: true });
    // Observer: entry bursts in the plausible window, scored by timing+size.
    const windowEntries = state.entryLog.filter(
      (e) => e.tick >= state.tick - 5 && e.tick <= state.tick - 2);
    const candidates = [...new Set(windowEntries.map((e) => e.sender))];
    let guess = learnedGuess(msg.receiver, candidates);
    if (guess === null) {
      let bestScore = Infinity, best = [];
      for (const e of windowEntries) {
        const score = Math.abs((state.tick - e.tick) - 3) + (e.size === msg.size ? 0 : 2);
        if (score < bestScore) { bestScore = score; best = [e.sender]; }
        else if (score === bestScore && !best.includes(e.sender)) best.push(e.sender);
      }
      guess = best.length ? pick(best) : Math.floor(rand() * state.users);
      if (best.length === 1 && windowEntries.length <= 2) learn(msg.receiver, best[0]);
    }
    deliver(msg, Math.max(1, candidates.length), guess, state.tick - msg.born + 1);
  }
  state.entryLog = state.entryLog.filter((e) => e.tick >= state.tick - 8);
}

function tickVeil(msgs) {
  for (const m of msgs) state.queues[m.sender].push(m);
  // Everyone sends coverRate identical cells, real or cover. Indistinguishable.
  for (let s = 0; s < state.users; s++) {
    for (let c = 0; c < state.coverRate; c++) {
      state.stats.wireCells++;
      addPacket({ side: "left", index: s }, "mix",
                { color: "#5b6b7c", r: 5, delay: c * 140 });
      const real = state.queues[s].shift();
      if (real) {
        state.mix.push({ msg: real, release: state.tick + 1 + Math.floor(rand() * 3) });
      }
    }
  }
  releaseMix(() => Math.floor(rand() * state.users), state.users);
}

function tickNoCover(msgs) {
  state.stats.wireCells += msgs.length;
  for (const m of msgs) {
    addPacket({ side: "left", index: m.sender }, "mix", { color: "#5b6b7c", r: 5 });
    state.mix.push({ msg: m, release: state.tick + 1 + Math.floor(rand() * 3) });
  }
  // Observer saw exactly who sent into each release batch.
  const due = state.mix.filter((e) => e.release <= state.tick);
  state.mix = state.mix.filter((e) => e.release > state.tick);
  const active = [...new Set(due.map((e) => e.msg.sender))];
  for (const { msg } of shuffle(due)) {
    addPacket("mix", { side: "right", index: msg.receiver },
              { color: "#2dd4bf", r: 6, delay: 350 });
    let guess = learnedGuess(msg.receiver, active);
    if (guess === null) guess = active.length ? pick(active) : msg.sender;
    if (active.length === 1) learn(msg.receiver, active[0]);
    deliver(msg, Math.max(1, active.length), guess, state.tick - msg.born + 1);
  }
}

function releaseMix(guessFn, candidates) {
  const due = state.mix.filter((e) => e.release <= state.tick);
  state.mix = state.mix.filter((e) => e.release > state.tick);
  for (const { msg } of shuffle(due)) {  // shuffled deliveries out
    addPacket("mix", { side: "right", index: msg.receiver },
              { color: "#2dd4bf", r: 6, delay: 350 });
    deliver(msg, candidates, guessFn(msg), state.tick - msg.born + 1);
  }
}

function stepTick() {
  state.tick++;
  const msgs = generateMessages();
  if (state.policy === "plain_e2e") tickPlain(msgs);
  else if (state.policy === "tor_like") tickTor(msgs);
  else if (state.policy === "veil") tickVeil(msgs);
  else tickNoCover(msgs);
  updateCounters();
}

/* ---------- counters, in words ---------- */
function pct(x) { return Math.round(x * 100) + "%"; }
function updateCounters() {
  const st = state.stats, chance = 1 / state.users;
  $("chanceLine").textContent =
    `Chance alone would score about ${pct(chance)} with ${state.users} people.`;
  if (st.guesses) {
    const acc = st.correct / st.guesses;
    $("accuracyBig").textContent = pct(acc);
    $("cAccuracy").textContent = pct(acc);
    $("cAccuracyWords").textContent =
      `The observer named the right sender ${st.correct} of ${st.guesses} times. ` +
      (acc > chance + 0.25 ? "That is far above chance — links are leaking."
       : acc > chance + 0.08 ? "Above chance — some signal is getting through."
       : "That is about what blind guessing scores. The links are hidden.");
    $("cLatency").textContent = (st.latencySum / st.delivered).toFixed(1) + " ticks";
    $("cLatencyWords").textContent =
      state.policy === "plain_e2e" ? "Straight there. No mix, no delay, no privacy."
      : state.policy === "tor_like" ? "Three relays take time; delay is the price of no direct link."
      : "Mix holding time. Shuffling needs a batch to shuffle.";
    const anon = st.anonSum / st.delivered;
    $("cAnon").textContent = anon.toFixed(1) + " people";
    $("cAnonWords").textContent =
      anon <= 1.05 ? "No choice at all: the sender is simply visible."
      : anon < state.users * 0.6 ? "Only the people active in that window are suspects."
      : "Everyone is a suspect for every delivery — that is the point.";
  } else {
    $("accuracyBig").textContent = "—";
    $("cAccuracy").textContent = "—";
    $("cAccuracyWords").textContent = "No deliveries yet. Let it run a few ticks.";
    $("cLatency").textContent = "—"; $("cAnon").textContent = "—";
  }
  if (st.generated) {
    const overhead = st.wireCells / st.generated;
    $("cOverhead").textContent = overhead.toFixed(1) + "×";
    $("cOverheadWords").textContent =
      state.policy === "veil"
        ? `${st.wireCells} wire cells for ${st.generated} useful messages. The rest is cover — bandwidth and battery spent on silence that looks like speech.`
        : state.policy === "tor_like"
        ? "One cell per message on the wire, but each crosses three relays."
        : "One wire cell per useful message. Cheap — and, in plain mode, fully exposed.";
  } else {
    $("cOverhead").textContent = "—";
    $("cOverheadWords").textContent = "Wire cells sent for every useful message cell.";
  }
  $("cDelivered").textContent = String(st.delivered);
  $("cDeliveredWords").textContent =
    `${st.generated} real messages generated, ${st.delivered} delivered so far this run (tick ${state.tick}).`;
  if (state.tick % 5 === 0 && st.guesses) {
    $("liveSummary").textContent =
      `Tick ${state.tick}. Observer accuracy ${pct(st.correct / st.guesses)}, ` +
      `${st.delivered} delivered.`;
  }
}

function updatePolicyText() {
  const t = POLICY_TEXT[state.policy];
  $("stageTitle").textContent = t.title;
  $("stageCaption").textContent = t.caption;
  $("observerHow").textContent = t.how;
  $("coverRate").disabled = state.policy !== "veil";
}

/* ---------- drawing ---------- */
function draw(now) {
  ctx.clearRect(0, 0, W, H);
  ctx.font = "600 13px system-ui, sans-serif";
  ctx.fillStyle = "#9fb0c0"; ctx.textAlign = "center";
  ctx.fillText("SENDERS", 118, 34);
  ctx.fillText("RECEIVERS", W - 118, 34);

  // mix box
  const m = mixPos();
  const plain = state.policy === "plain_e2e";
  ctx.strokeStyle = plain ? "#2b3644" : "#2dd4bf";
  ctx.fillStyle = "#141b23";
  ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.roundRect(m.x - 62, m.y - 74, 124, 148, 14); ctx.fill(); ctx.stroke();
  ctx.fillStyle = plain ? "#5b6b7c" : "#e8edf2";
  ctx.font = "700 16px system-ui, sans-serif";
  ctx.fillText(plain ? "NO MIX" : state.policy === "tor_like" ? "3 RELAYS" : "MIX", m.x, m.y - 34);
  ctx.font = "12px system-ui, sans-serif"; ctx.fillStyle = "#9fb0c0";
  const sub = plain ? ["direct delivery", "metadata exposed"]
    : state.policy === "tor_like" ? ["entry and exit", "timing visible"]
    : state.policy === "veil" ? ["holds + shuffles", "cover dies here"]
    : ["holds + shuffles", "but only real", "senders appear"];
  sub.forEach((line, i) => ctx.fillText(line, m.x, m.y - 12 + i * 17));
  if (!plain) {
    ctx.fillStyle = "#2dd4bf"; ctx.font = "600 12px system-ui, sans-serif";
    ctx.fillText(state.mix.length + " held", m.x, m.y + 56);
  }

  // people
  for (let i = 0; i < state.users; i++) {
    for (const side of ["left", "right"]) {
      const p = userPos(i, side);
      ctx.fillStyle = "#1d252f"; ctx.strokeStyle = "#2b3644"; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(p.x, p.y, 17, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#e8edf2"; ctx.font = "700 13px system-ui, sans-serif";
      ctx.fillText(NAMES[i][0], p.x, p.y + 4.5);
      ctx.fillStyle = "#9fb0c0"; ctx.font = "12px system-ui, sans-serif";
      ctx.textAlign = side === "left" ? "right" : "left";
      ctx.fillText(NAMES[i], p.x + (side === "left" ? -24 : 24), p.y + 4);
      ctx.textAlign = "center";
    }
  }

  // packets
  state.packets = state.packets.filter((pk) => now < pk.start + pk.dur + 60);
  for (const pk of state.packets) {
    const t = Math.min(1, Math.max(0, (now - pk.start) / pk.dur));
    if (t <= 0) continue;
    const a = endpoint(pk.from), b = endpoint(pk.to);
    const cx = (a.x + b.x) / 2, cy = (a.y + b.y) / 2 - 26;
    if (pk.line) {
      ctx.strokeStyle = "rgba(245,181,68,.45)"; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(a.x, a.y);
      ctx.quadraticCurveTo(cx, cy, b.x, b.y); ctx.stroke();
    }
    const x = (1 - t) * (1 - t) * a.x + 2 * (1 - t) * t * cx + t * t * b.x;
    const y = (1 - t) * (1 - t) * a.y + 2 * (1 - t) * t * cy + t * t * b.y;
    ctx.fillStyle = pk.color;
    ctx.beginPath(); ctx.arc(x, y, pk.r, 0, Math.PI * 2); ctx.fill();
    if (pk.dashed) { // timing/size hint ring at the edges
      ctx.strokeStyle = "rgba(183,156,255,.6)"; ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.arc(x, y, pk.r + 4, 0, Math.PI * 2); ctx.stroke();
      ctx.setLineDash([]);
    }
  }
}

function frame(now) {
  if (state.running && now - state.lastTickAt >= 1150) {
    state.lastTickAt = now;
    stepTick();
  }
  draw(now);
  requestAnimationFrame(frame);
}

/* ---------- controls ---------- */
document.querySelectorAll('input[name="policy"]').forEach((el) => {
  el.addEventListener("change", () => { state.policy = el.value; reset(); });
});
$("scenario").addEventListener("change", (e) => { state.scenario = e.target.value; reset(); });
$("coverRate").addEventListener("input", (e) => {
  state.coverRate = Number(e.target.value);
  $("coverRateOut").textContent =
    state.coverRate + (state.coverRate === 1 ? " cell" : " cells") + " / person / tick";
});
const pauseBtn = $("pauseBtn");
function setRunning(running) {
  state.running = running;
  pauseBtn.textContent = running ? "Pause" : "Resume";
  pauseBtn.setAttribute("aria-pressed", String(!running));
  state.lastTickAt = performance.now();
}
pauseBtn.addEventListener("click", () => setRunning(!state.running));
$("stepBtn").addEventListener("click", () => { setRunning(false); stepTick(); });
$("resetBtn").addEventListener("click", reset);
canvas.addEventListener("keydown", (e) => {
  if (e.key === " ") { e.preventDefault(); setRunning(!state.running); }
  if (e.key === "ArrowRight") { e.preventDefault(); setRunning(false); stepTick(); }
});

/* ---------- init ---------- */
if (reducedMotion) {
  $("motionNote").hidden = false;
  setRunning(false);
}
reset();
requestAnimationFrame((now) => {
  state.lastTickAt = now;
  frame(now);
  const loading = $("loading");
  loading.classList.add("done");
  setTimeout(() => loading.remove(), 350);
});

/* Exposed for headless verification; not part of the demo UI. */
window.__veil = { state, stepTick, reset, setRunning };
