"""Veil Protocol core simulation (Slice A).

RESEARCH TOY -- NOT SECURE MESSAGING. This module simulates only the
*metadata* layer of a messaging system: who talks to whom, when, and how
much. Message content is assumed to be encrypted by an underlying E2E layer
that this project does not build. No real cryptography, no real network, and
no claim that any design simulated here protects anyone.

Model
-----
A seeded *real-message trace* (sender, receiver, tick, size) is generated
once per (scenario, seed, users, ticks) and is identical for every policy,
so policies are compared on exactly the same demand. Each policy then shapes
that trace into observer-visible metadata, and a global passive observer runs
a linkage attack against only that metadata:

- ``plain_e2e``: observer sees exact (sender, receiver, tick, size).
  Linkage is trivially perfect; overhead is just a per-message header.
- ``tor_like``: 3-hop onion delay. Observer sees entry events
  (sender, tick, cell count) and exit events (receiver, tick, cell count).
  Attack: for each exit, score every entry in the plausible delay window by
  the known delay-distribution pdf times a cell-count match factor, and
  guess the best-scoring sender. Timing+size correlation, for real.
- ``veil``: every user emits fixed-size cells at a constant rate whether or
  not they have anything to say (real cells pre-empt cover cells in the same
  slot), sealed sender, padding/splitting to one cell size, and a mix that
  holds each cell a random geometric delay and releases deliveries shuffled.
  Observer sees per-user send streams and deliveries to receivers. Attack:
  Bayesian sender posterior from the send streams -- a sender must have sent
  in the tick their cell entered the mix, so each user's stream is scored by
  the delay pdf over the ticks they actually sent.
- ``veil_no_cover``: ablation. Padding + mix + sealed sender, but users send
  only when they have a real cell queued. Observer sees entry streams and
  deliveries; attack is the same timing correlation as ``tor_like`` with
  uniform cell size. This isolates what cover traffic itself buys.

Honest imperfection, modelled on purpose: Veil cover is *best-effort*.
On a tick with no real cell queued, a user emits cover with probability
``COVER_SEND_PROB`` (0.88) and is otherwise silent -- a phone backgrounded by
its OS, a battery saver, a dropped connection. A real cell always goes out
when queued (sending wakes the app). Those gaps are exactly what the
observer's posterior and, over many repeated deliveries to the same
receiver, the intersection attack feed on. Perfect always-on cover would
resist intersection in this model; deployed cover on real devices would not
be perfect, and the simulation refuses to pretend otherwise.

Metrics
-------
- ``observer_accuracy`` / ``observer_top1``: fraction of delivered real
  messages whose (sender, receiver) pair the observer's best (top-1) guess
  identifies. The receiver is visible at delivery under every policy, so
  pair accuracy equals sender-guess accuracy.
- ``anonymity_set``: mean effective candidate senders per delivery,
  ``2 ** entropy(observer posterior over senders)``.
- ``overhead_ratio``: ``wire_bytes / useful_bytes``. Wire bytes count every
  byte put on the wire during the run plus a drain window (see below),
  including cover and padding. Useful bytes are the real message sizes.
- ``cover_ratio``: cover bytes / wire bytes (0 unless policy is ``veil``).
- ``intersection_accuracy``: long-term attack. For each receiver, sender
  scores accumulate ``log(posterior + alpha)`` over *all* deliveries to that
  receiver in the run; the observer commits to one sender per receiver.
  Rotating partners defeat it; a fixed pair talking repeatedly is exactly
  what it punishes, cover gaps included. The same restricted attack is
  applied to every policy for comparability, so even ``plain_e2e`` scores
  below 1 here in rotating-partner scenarios -- that number measures this
  attack's fixed-pair assumption, not the best an observer could do.
- Latency is in ticks, delivery tick minus trace tick, over delivered
  messages. The simulation runs ``DRAIN_TICKS`` past the trace so in-flight
  messages can land; Veil users keep emitting cover during the drain (that
  is what constant-rate means) and those bytes count. No packet loss is
  modelled, so delivery is near-total unless a queue backs up past the
  drain -- a stated limit, not a hidden one.

Everything is pure stdlib and deterministic per seed: trace, policy, cover,
and attack randomness come from separate seeded streams, so the trace is
policy-independent and Veil / no-cover share mix-delay draws cell-for-cell
(the ablation differs only in cover, as it should).
"""

from __future__ import annotations

import bisect
import hashlib
import math
import random
from collections import deque

POLICIES = ("plain_e2e", "tor_like", "veil", "veil_no_cover")
SCENARIOS = ("normal", "sparse", "busy", "bursty", "small_network", "intersection")

# --- protocol constants (documented in SPEC.md, Slice B) -------------------
CELL_WIRE_BYTES = 512        # fixed cell size on the wire, every policy but plain
CELL_PAYLOAD_BYTES = 384     # usable payload per cell; rest is envelope/header
PLAIN_HEADER_BYTES = 64      # per-message header when metadata is exposed
MIX_DELAY_P = 0.25           # geometric mix delay, mean 4 ticks, min 1
TOR_HOPS = 3
TOR_HOP_P = 0.5              # per-hop geometric delay, mean 2 ticks/hop
COVER_SEND_PROB = 0.88       # best-effort cover: P(emit cover | idle tick)
DRAIN_TICKS = 40             # run past the trace so in-flight cells can land
ATTACK_WINDOW = 28           # observer considers delays of 1..28 ticks
                             # (pdf mass beyond that is < 0.1% for both delays)
SIZE_MATCH = 1.0             # attack weight when entry/exit cell counts match
SIZE_MISMATCH = 0.02         # ...and when they do not (observer is not certain
                             #    the exit grouping equals the entry grouping)

_SCENARIO_DEFAULTS = {
    #          users  ticks  rate = P(user starts a real message in a tick)
    "normal":        {"users": 50, "ticks": 200, "rate": 0.08},
    "sparse":        {"users": 50, "ticks": 200, "rate": 0.01},
    "busy":          {"users": 50, "ticks": 200, "rate": 0.30},
    "bursty":        {"users": 50, "ticks": 200, "rate": 0.08},
    "small_network": {"users": 8,  "ticks": 200, "rate": 0.08},
    "intersection":  {"users": 50, "ticks": 600, "rate": 0.005},
}

# Intersection scenario: a few fixed pairs talk repeatedly over a long run
# while everyone else is nearly silent. Pair members send to their partner
# at this rate (mostly), background users at the scenario rate above.
_INTERSECTION_PAIRS = 6
_INTERSECTION_PAIR_RATE = 0.20
_INTERSECTION_PARTNER_PROB = 0.92


def _seeded_rng(*parts) -> random.Random:
    """Deterministic RNG stream derived from named parts (stable across runs
    and Python versions, unlike hash())."""
    key = ":".join(str(p) for p in parts).encode("utf-8")
    return random.Random(int(hashlib.sha256(key).hexdigest()[:16], 16))


def _geometric(rng: random.Random, p: float) -> int:
    """Sample Geometric(p) on {1, 2, ...} (number of trials to first success)."""
    # Inverse CDF; rng.random() is in [0, 1) so 1-u is in (0, 1].
    return int(math.log(1.0 - rng.random()) / math.log(1.0 - p)) + 1


def _cells_for(size: int) -> int:
    return -(-size // CELL_PAYLOAD_BYTES)


# --------------------------------------------------------------------------
# Real-message trace: identical across policies for a given scenario/seed.
# --------------------------------------------------------------------------

def _rate_at(scenario: str, tick: int, base_rate: float) -> float:
    if scenario == "bursty":
        # 40-tick cycle: 8-tick burst at 3.5x, 32 quiet ticks at 0.375x.
        # Mean multiplier is exactly 1, so bursty and normal carry the same
        # expected demand; only its shape in time differs.
        return base_rate * (3.5 if tick % 40 < 8 else 0.375)
    return base_rate


def _generate_trace(scenario: str, seed: int, users: int, ticks: int) -> list:
    """Return [(sender, receiver, tick, size), ...] sorted by tick/sender."""
    rng = _seeded_rng("veil-trace", seed, scenario, users, ticks)
    base_rate = _SCENARIO_DEFAULTS[scenario]["rate"]

    partner = {}
    if scenario == "intersection":
        for i in range(min(_INTERSECTION_PAIRS, users // 2)):
            a, b = 2 * i, 2 * i + 1
            partner[a] = b
            partner[b] = a

    trace = []
    for tick in range(ticks):
        for sender in range(users):
            if sender in partner:
                rate = _INTERSECTION_PAIR_RATE
            else:
                rate = _rate_at(scenario, tick, base_rate)
            if rng.random() >= rate:
                continue
            if sender in partner and rng.random() < _INTERSECTION_PARTNER_PROB:
                receiver = partner[sender]
            else:
                receiver = rng.randrange(users - 1)
                if receiver >= sender:
                    receiver += 1
            size = int(rng.lognormvariate(math.log(280), 0.75))
            size = max(40, min(4096, size))
            trace.append((sender, receiver, tick, size))
    return trace


def _trace_digest(trace: list) -> str:
    h = hashlib.sha256()
    for sender, receiver, tick, size in trace:
        h.update(f"{sender}>{receiver}@{tick}:{size};".encode("utf-8"))
    return h.hexdigest()[:16]


# --------------------------------------------------------------------------
# Policy shaping: trace -> deliveries + observer-visible metadata.
#
# A delivery record is a dict: sender, receiver, tick (trace tick),
# delivery_tick, cells. Entry events (tor_like / veil_no_cover) are
# (tick, sender, cells) tuples: what the observer sees entering the network.
# --------------------------------------------------------------------------

def _shape_plain(trace, horizon):
    deliveries, wire = [], 0
    for sender, receiver, tick, size in trace:
        wire += size + PLAIN_HEADER_BYTES
        deliveries.append({
            "sender": sender, "receiver": receiver, "tick": tick,
            "delivery_tick": tick + 1, "cells": _cells_for(size),
        })
    return deliveries, [], wire, 0, None


def _shape_tor(trace, horizon, seed, scenario, users, ticks):
    rng = _seeded_rng("veil-tor-delay", seed, scenario, users, ticks)
    deliveries, entries, wire = [], [], 0
    for sender, receiver, tick, size in trace:
        cells = -(-size // CELL_WIRE_BYTES)  # padded to whole cells at edges
        wire += cells * CELL_WIRE_BYTES
        delay = sum(_geometric(rng, TOR_HOP_P) for _ in range(TOR_HOPS))
        entries.append((tick, sender, cells))
        deliveries.append({
            "sender": sender, "receiver": receiver, "tick": tick,
            "delivery_tick": tick + delay, "cells": cells,
        })
    return deliveries, entries, wire, 0, None


def _shape_mix(trace, horizon, seed, scenario, users, ticks, cover: bool):
    """Shared Veil / no-cover queueing: one cell per user per tick.

    Real cells queue FIFO per sender and pre-empt cover. Each cell entering
    the mix is held an independent geometric delay; a message is delivered
    when its last cell emerges (deliveries within a tick are shuffled by the
    mix, which is why the observer gets ticks, not order). The two policies
    share the mix-delay stream cell-for-cell; only cover differs.
    """
    delay_rng = _seeded_rng("veil-mix-delay", seed, scenario, users, ticks)
    cover_rng = _seeded_rng("veil-cover", seed, scenario, users, ticks)

    arrivals = [[] for _ in range(users)]  # per sender: trace indices
    for idx, (sender, _r, _t, _s) in enumerate(trace):
        arrivals[sender].append(idx)
    next_arrival = [0] * users
    queues = [deque() for _ in range(users)]
    # In-flight message state per trace index:
    # [cells_left, last_send_tick, latest_cell_delivery_tick]
    state = {}
    deliveries, entries = [], []
    sent = [bytearray(horizon) for _ in range(users)] if cover else None
    real_cells = cover_cells = 0

    for tick in range(horizon):
        for user in range(users):
            queue = queues[user]
            while next_arrival[user] < len(arrivals[user]):
                idx = arrivals[user][next_arrival[user]]
                if trace[idx][2] > tick:
                    break
                queue.append(idx)
                state[idx] = [_cells_for(trace[idx][3]), None, 0]
                next_arrival[user] += 1
            if queue:
                idx = queue[0]
                st = state[idx]
                st[0] -= 1
                st[1] = tick
                cell_delivery = tick + _geometric(delay_rng, MIX_DELAY_P)
                if cell_delivery > st[2]:
                    st[2] = cell_delivery
                real_cells += 1
                if cover:
                    sent[user][tick] = 1
                if st[0] == 0:
                    queue.popleft()
                    sender, receiver, msg_tick, size = trace[idx]
                    entries.append((st[1], sender, _cells_for(size)))
                    deliveries.append({
                        "sender": sender, "receiver": receiver,
                        "tick": msg_tick, "delivery_tick": st[2],
                        "cells": _cells_for(size),
                    })
            elif cover and cover_rng.random() < COVER_SEND_PROB:
                cover_cells += 1
                sent[user][tick] = 1
    wire = (real_cells + cover_cells) * CELL_WIRE_BYTES
    return deliveries, entries, wire, cover_cells, sent


# --------------------------------------------------------------------------
# Observer attacks. The observer knows the protocol (delay distributions,
# cell size, cover probability) but sees only policy-shaped metadata.
# --------------------------------------------------------------------------

_MIX_PDF = [0.0] + [MIX_DELAY_P * (1.0 - MIX_DELAY_P) ** (d - 1)
                    for d in range(1, ATTACK_WINDOW + 1)]


def _tor_pdf_table(max_delay: int = ATTACK_WINDOW) -> list:
    """Pdf of the sum of TOR_HOPS geometric hop delays, index = delay."""
    hop = [0.0] + [TOR_HOP_P * (1.0 - TOR_HOP_P) ** (d - 1)
                   for d in range(1, max_delay + 1)]
    pdf = [1.0] + [0.0] * max_delay
    for _ in range(TOR_HOPS):
        nxt = [0.0] * (max_delay + 1)
        for d, p in enumerate(pdf):
            if p == 0.0:
                continue
            for h in range(1, max_delay + 1 - d):
                nxt[d + h] += p * hop[h]
        pdf = nxt
    return pdf


_TOR_PDF = _tor_pdf_table()


def _entry_weights(delivery, entries, entry_ticks, users, pdf) -> list:
    """Timing+size correlation: score each sender by the entries of theirs
    that could have produced this exit under the known delay distribution."""
    weights = [0.0] * users
    exit_tick = delivery["delivery_tick"]
    want_cells = delivery["cells"]
    lo = bisect.bisect_left(entry_ticks, exit_tick - ATTACK_WINDOW)
    hi = bisect.bisect_left(entry_ticks, exit_tick)  # delay >= 1
    for i in range(lo, hi):
        tick, sender, cells = entries[i]
        match = SIZE_MATCH if cells == want_cells else SIZE_MISMATCH
        weights[sender] += pdf[exit_tick - tick] * match
    return weights


def _veil_stream_scores(sent, users, horizon) -> list:
    """score[user][tick] = sum_d pdf_mix(d) * sent[user][tick-d].

    The likelihood (up to a constant) that `user` originated a cell delivered
    at `tick`: they must have sent on the tick it entered the mix, and cover
    gaps elsewhere in their stream are uninformative. The geometric pdf
    gives an exact O(1) recurrence per tick.
    """
    scores = []
    q = 1.0 - MIX_DELAY_P
    for user in range(users):
        stream = sent[user]
        row = [0.0] * horizon
        acc = 0.0
        for tick in range(horizon):
            if tick > 0:
                acc = MIX_DELAY_P * stream[tick - 1] + q * acc
            row[tick] = acc
        scores.append(row)
    return scores


def _posterior(weights, receiver, users) -> list:
    w = list(weights)
    w[receiver] = 0.0  # no self-messages; observer knows that too
    total = sum(w)
    if total <= 0.0:  # nothing observed could explain it: uniform prior
        return [0.0 if s == receiver else 1.0 / (users - 1)
                for s in range(users)]
    return [x / total for x in w]


def _argmax_guess(scores, receiver, rng) -> int:
    best = max(s for i, s in enumerate(scores) if i != receiver)
    tied = [i for i, s in enumerate(scores)
            if i != receiver and s >= best - 1e-12]
    return tied[rng.randrange(len(tied))] if len(tied) > 1 else tied[0]


def _attack(policy, deliveries, entries, sent, users, horizon,
            seed, scenario, ticks):
    """Return (observer_accuracy, anonymity_set, intersection_accuracy)
    over delivered messages, from simulated observer metadata only."""
    if not deliveries:
        return 0.0, 0.0, 0.0
    rng = _seeded_rng("veil-attack", seed, scenario, policy, users, ticks)
    entries = sorted(entries)
    entry_ticks = [e[0] for e in entries]
    stream_scores = (_veil_stream_scores(sent, users, horizon)
                     if policy == "veil" else None)

    correct = 0
    anonymity_total = 0.0
    # Intersection attack state: per receiver, accumulated log-likelihood
    # per candidate sender over the whole run.
    alpha = 1.0 / (10 * users)
    log_alpha = math.log(alpha)
    inter_scores = {}
    inter_counts = {}

    for d in deliveries:
        if policy == "plain_e2e":
            weights = [0.0] * users
            weights[d["sender"]] = 1.0
        elif policy == "tor_like":
            weights = _entry_weights(d, entries, entry_ticks, users, _TOR_PDF)
        elif policy == "veil_no_cover":
            weights = _entry_weights(d, entries, entry_ticks, users, _MIX_PDF)
        else:  # veil
            t = min(d["delivery_tick"], horizon - 1)
            weights = [stream_scores[s][t] for s in range(users)]

        post = _posterior(weights, d["receiver"], users)
        if _argmax_guess(post, d["receiver"], rng) == d["sender"]:
            correct += 1
        entropy = -sum(p * math.log2(p) for p in post if p > 0.0)
        anonymity_total += 2.0 ** entropy

        scores = inter_scores.get(d["receiver"])
        if scores is None:
            scores = [0.0] * users
            inter_scores[d["receiver"]] = scores
            inter_counts[d["receiver"]] = 0
        for s in range(users):
            scores[s] += math.log(post[s] + alpha) if post[s] > 0.0 else log_alpha
        inter_counts[d["receiver"]] += 1

    # Intersection verdict: one committed sender guess per receiver.
    inter_guess = {r: _argmax_guess(scores, r, rng)
                   for r, scores in inter_scores.items()}
    inter_correct = sum(1 for d in deliveries
                        if inter_guess[d["receiver"]] == d["sender"])

    n = len(deliveries)
    return correct / n, anonymity_total / n, inter_correct / n


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def run_simulation(policy, scenario="normal", seed=42, users=None, ticks=None):
    """Simulate one policy under one scenario; return a JSON-serialisable dict.

    ``users`` / ``ticks`` override the scenario defaults. Raises ValueError
    for an unknown policy or scenario, or a degenerate size override.
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy: {policy!r} (expected one of {POLICIES})")
    if scenario not in SCENARIOS:
        raise ValueError(
            f"unknown scenario: {scenario!r} (expected one of {SCENARIOS})")
    defaults = _SCENARIO_DEFAULTS[scenario]
    users = defaults["users"] if users is None else int(users)
    ticks = defaults["ticks"] if ticks is None else int(ticks)
    if users < 2:
        raise ValueError(f"users must be >= 2, got {users}")
    if ticks < 1:
        raise ValueError(f"ticks must be >= 1, got {ticks}")

    trace = _generate_trace(scenario, seed, users, ticks)
    horizon = ticks + DRAIN_TICKS
    useful_bytes = sum(size for _s, _r, _t, size in trace)

    if policy == "plain_e2e":
        deliveries, entries, wire, cover_cells, sent = _shape_plain(trace, horizon)
    elif policy == "tor_like":
        deliveries, entries, wire, cover_cells, sent = _shape_tor(
            trace, horizon, seed, scenario, users, ticks)
    else:
        deliveries, entries, wire, cover_cells, sent = _shape_mix(
            trace, horizon, seed, scenario, users, ticks,
            cover=(policy == "veil"))

    delivered = [d for d in deliveries if d["delivery_tick"] < horizon]
    latencies = sorted(d["delivery_tick"] - d["tick"] for d in delivered)
    if latencies:
        mean_latency = sum(latencies) / len(latencies)
        # Nearest-rank p95.
        p95_latency = latencies[max(0, math.ceil(0.95 * len(latencies)) - 1)]
    else:
        mean_latency, p95_latency = 0.0, 0

    accuracy, anonymity, intersection = _attack(
        policy, delivered, entries, sent, users, horizon, seed, scenario, ticks)

    cover_bytes = cover_cells * CELL_WIRE_BYTES
    return {
        "policy": policy,
        "scenario": scenario,
        "seed": seed,
        "users": users,
        "ticks": ticks,
        "real_messages": len(trace),
        "delivered": len(delivered),
        "delivery_rate": round(len(delivered) / len(trace), 6) if trace else 0.0,
        "observer_accuracy": round(accuracy, 6),
        "observer_top1": round(accuracy, 6),
        "anonymity_set": round(anonymity, 4),
        "overhead_ratio": round(wire / useful_bytes, 4) if useful_bytes else 0.0,
        "cover_ratio": round(cover_bytes / wire, 6) if wire else 0.0,
        "wire_bytes": wire,
        "useful_bytes": useful_bytes,
        "mean_latency": round(mean_latency, 4),
        "p95_latency": p95_latency,
        "intersection_accuracy": round(intersection, 6),
        # Extras beyond the contract minimum, for bench/demo honesty:
        "chance_accuracy": round(1.0 / (users - 1), 6),
        "cover_cells": cover_cells,
        "cell_wire_bytes": CELL_WIRE_BYTES,
        "drain_ticks": DRAIN_TICKS,
        "trace_digest": _trace_digest(trace),
    }
