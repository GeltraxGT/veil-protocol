# Veil Protocol — binding slice contract

> **RESEARCH TOY — NOT SECURE MESSAGING.** Simulation only. No real cryptography,
> no real network, no claim that any design here protects anyone. Content is
> assumed encrypted by an underlying E2E layer that this project does not build;
> Veil studies only the metadata layer: who talks to whom, when, and how much.

Owner confirmation (2026-12-13): "I confirm you may go ahead in all ten
crazy-slate-9 clones despite the execution-risk check: write and run code, PRs,
merge, benchmarks, deploy Pages"

## Idea
Metadata-resistant messaging: cover traffic, constant-rate sending, fixed-size
padding, mix delays, sealed sender. Measured against (a) plain E2E — content
encrypted, metadata fully exposed — and (b) a Tor-like onion model — no direct
link, but timing/size correlation at the edges. Attack simulations measure what
a global passive observer can still infer. Honest costs: bandwidth, latency,
battery, small-network collapse, intersection attacks over time.

## Slice A — core simulation (`veil/`, `tests/`)
Pure Python stdlib, deterministic per seed, JSON-serialisable results.

Public API (binding):
- `veil.POLICIES = ("plain_e2e", "tor_like", "veil", "veil_no_cover")`
- `veil.SCENARIOS = ("normal", "sparse", "busy", "bursty", "small_network", "intersection")`
- `veil.run_simulation(policy, scenario="normal", seed=42, users=None, ticks=None) -> dict`
  with at least keys: `policy, scenario, seed, users, ticks, real_messages,
  delivered, delivery_rate, observer_accuracy, observer_top1, anonymity_set,
  overhead_ratio, cover_ratio, wire_bytes, useful_bytes, mean_latency,
  p95_latency, intersection_accuracy`.
  - `observer_accuracy`: fraction of real messages whose (sender, receiver)
    pair the observer's best linkage attack identifies correctly.
  - `anonymity_set`: effective candidate senders per delivery (entropy-based
    or counted; document which).
  - `overhead_ratio`: wire_bytes / useful_bytes (>= 1 for veil; ~1 for plain).
  - `intersection_accuracy`: linkage accuracy using long-term activity
    intersection across the whole run (repeated-pair scenarios punish cover).
- Unknown policy/scenario raises `ValueError`.
- Identical seeded real-message trace across policies for a given
  scenario/seed (fair comparison); observer sees only policy-shaped metadata.
- Policies:
  - `plain_e2e`: observer sees exact sender, receiver, tick, size.
  - `tor_like`: 3-hop delay, observer sees entry (sender, tick, size) and exit
    (receiver, tick, size); attack = timing+size correlation.
  - `veil`: every user sends fixed-size cells at constant rate whether or not
    they have anything to say; sealed sender; mix holds cells a random delay
    and releases shuffled batches; padding to one cell size (large messages
    split). Observer sees constant streams in, shuffled deliveries out.
  - `veil_no_cover`: ablation — padding+mix+sealed sender, no cover traffic
    (sends only when real). Shows which mechanism does the work.
- Scenarios vary users, message rate, burstiness, repeated pairs
  (intersection: a few fixed pairs talk repeatedly over a long run).
- Tests cover: determinism, fair trace, plain observer ~perfect, veil
  observer near chance in normal, no-cover worse than veil, overhead > 1,
  delivery, ValueError, JSON serialisable, small-network anonymity smaller.

## Slice B — SPEC, THREAT_MODEL, WHY_NOT_YET, bench, CLI
- `SPEC.md`: RFC-style (explicitly NOT IETF): cell format, constant-rate
  schedule, cover generation, padding/splitting, sealed sender envelope, mix
  delay/batch rules, delivery, abuse (cover flooding, Sybil anonymity-set
  inflation, mix compromise, timing watermarking), measurement rules, limits.
  RESEARCH TOY banner at top.
- `THREAT_MODEL.md`: global passive observer, local observer, malicious mix,
  intersection attacks, timing correlation, size fingerprinting, active
  watermarking, endpoint compromise (out of scope, fatal), what Veil does
  NOT defend. Honest residual risks.
- `WHY_NOT_YET.md`: why Signal/WhatsApp don't do full cover traffic —
  bandwidth/battery/latency costs with numbers from the benchmark, mobile OS
  background limits, abuse/spam, small anonymity sets, deployment/bootstrap,
  years-to-develop argument, what partial steps exist (sealed sender, padding
  buckets, private contact discovery). No hype.
- `bench/bench.py`: runs all policies x scenarios x seeds, writes
  `bench/results.json`; refuses (exit 2) rather than fabricates if core absent.
- `bin/veil` CLI: `demo|bench|sim`, exit 0/2/1, executable bit set.
  `sim` prints a small table; `bench` writes results.json.

## Slice C — web demo (`web/`, root `index.html` redirect)
- Zero external resources, labelled in-browser simulation, RESEARCH TOY banner.
- Visual: users sending streams; plain mode shows visible sender->receiver
  lines; veil mode shows constant indistinguishable streams into a mix and
  shuffled deliveries out; observer panel guesses links with accuracy counter.
- Controls: policy toggle (plain/tor-like/veil/no-cover), scenario, cover
  rate; counters in words (observer accuracy, overhead, latency, anonymity
  set); keyboard accessible; prefers-reduced-motion respected; loading state.

## Integration (coordinator)
Real benchmark into README with honest losses, screenshots/GIF from the demo,
fresh-clone tests, CI green (Python 3.10 + 3.12), Pages 200, exec bits.
