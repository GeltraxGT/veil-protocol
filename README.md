# Veil Protocol

> **RESEARCH TOY — NOT SECURE MESSAGING.** A simulation of metadata-resistant
> messaging. No real cryptography, no real network, nothing here protects
> anyone. Content encryption is assumed to exist underneath and is not built;
> Veil studies only the metadata layer — who talks to whom, when, how much.

**Live demo:** https://geltraxgt.github.io/veil-protocol/
**Docs:** [SPEC.md](SPEC.md) · [THREAT_MODEL.md](THREAT_MODEL.md) · [WHY_NOT_YET.md](WHY_NOT_YET.md) · [CONTRACT.md](CONTRACT.md)

![Demo](docs/screenshots/demo.png)
![Constant streams into the mix](docs/screenshots/veil.gif)

## The idea
End-to-end encryption hides *what* you said. It usually does not hide that
you talked, to whom, when, or how much — and metadata is often enough.
Veil asks what it would cost to hide that too: every user sends identical
fixed-size cells at a constant rate whether or not they have anything to
say (cover traffic), sender identity is sealed, and a mix holds cells for a
random delay and releases real deliveries shuffled. On the wire, everyone
looks the same all the time.

## Benchmark (real run, `bench/results.json`, 4 policies × 6 scenarios × seeds 1/42/1337, means)
Observer accuracy = fraction of real messages whose sender→receiver link a
global passive observer's linkage attack gets right. Chance in `normal`
(50 users) ≈ 0.020.

| scenario | plain E2E | Tor-like | **Veil** | Veil, no cover | Veil overhead |
|---|---:|---:|---:|---:|---:|
| normal | 1.000 | 0.182 | **0.022** | 0.174 | 18.9× |
| sparse | 1.000 | 0.454 | **0.016** | 0.523 | **152.6×** |
| busy | 1.000 | 0.083 | **0.024** | 0.084 | 5.2× |
| bursty | 1.000 | 0.142 | **0.024** | 0.151 | 18.4× |
| small network (8 users) | 1.000 | 0.549 | **0.176** | 0.559 | 16.8× |
| intersection (repeated pairs) | 1.000 | 0.281 | **0.055** | 0.291 | 25.5× |

Intersection attack (long-term activity correlation, same table's runs):
Veil 0.018 in `normal` but **0.294** under repeated pairs — cover is
best-effort in the model (a backgrounded phone misses ticks), and those
gaps accumulate evidence over time. Tor-like and no-cover collapse to
0.87 there. Latency: plain 1 tick; Tor-like ~6; Veil ~5 mean, p95 13.
Delivery 1.000 everywhere — no loss is modelled, a stated limit.

## Honest reading
- **Cover traffic is the mechanism that works.** Padding + mix + sealed
  sender without cover (0.174) barely beats Tor-like timing correlation
  (0.182); adding constant-rate cover drops the observer to chance (0.022).
- **The bill is brutal where traffic is thin.** Sparse: 152.6× overhead —
  99% of wire bytes are cover. Even normal costs 18.9×. Busy networks
  amortise to 5.2×, still a lot to ask of a phone battery and data plan.
- **Small networks stay guessable.** 8 users: observer 0.176 vs chance
  0.143, anonymity set 6.9 vs 48.5. Anonymity is a crowd property; Veil
  cannot manufacture a crowd.
- **Time is the enemy.** Repeated pairs + imperfect cover → intersection
  accuracy 0.294, ~15× the normal figure. Perfect constant-rate forever
  is a phone-OS fantasy; every gap leaks.
- Plain E2E observer accuracy is 1.000 by construction — that is the
  point: content encryption alone leaves the social graph on the wire.

Why Signal/WhatsApp don't just do this: [WHY_NOT_YET.md](WHY_NOT_YET.md)
(bandwidth, battery, mobile background limits, abuse control, bootstrap).
What it does not defend: [THREAT_MODEL.md](THREAT_MODEL.md) (endpoint
compromise is fatal and out of scope; malicious mix, watermarking, Sybil
anonymity inflation are residual risks).

## Run it
```sh
git clone https://github.com/GeltraxGT/veil-protocol.git
cd veil-protocol
./bin/veil demo     # four policies, same seeded traffic
./bin/veil sim      # one scenario table
./bin/veil bench    # full grid -> bench/results.json
python3 -m unittest discover -s tests -v
```
Pure Python stdlib. Exit codes: 0 ok, 2 refused/bad input, 1 failed.

## Limits
Simulation with invented constants (512B cells, geometric mix delay,
cover reliability 0.88); no real crypto, network, loss, or endpoint model;
observer attacks are the ones implemented, not the best possible; demo
mirrors the rules at 8-person scale, benchmark numbers are authoritative.
A second implementation against SPEC.md is future work.

MIT licence. Crazy slate 9.
