# Why Signal and WhatsApp Don't Do Full Cover Traffic (Yet)

> **RESEARCH TOY — NOT SECURE MESSAGING.** Veil is a simulation model.
> This document explains, without hype in either direction, why deployed
> messengers with hundreds of millions to billions of users have not
> adopted constant-rate cover traffic — and what partial steps they have
> taken instead. It is not a criticism of those teams: the reasons below
> are mostly good reasons.

A note on numbers: this slice ships before the simulation core, so there
are no benchmark results to quote yet, and none are invented here.
`bench/bench.py` refuses to run (exit 2) rather than fabricate numbers.
The figures below are labelled arithmetic from the model's cell size
(1024 bytes, SPEC.md Section 4.3); when the benchmark lands at
integration, its measured `overhead_ratio`, `cover_ratio`, and latency
numbers replace the illustrative multipliers, and this document should
be updated to cite them.

## 1. The bandwidth bill never stops

Ordinary messaging traffic is proportional to how much people talk.
Cover traffic is proportional to how many people merely *exist* on the
network, around the clock. One 1024-byte cell per interval, per user,
upstream only, before transport overhead:

| Interval | Per user/day | What it buys |
|---------:|-------------:|--------------|
| 1 s      | 88.5 MB      | Chat-like latency headroom |
| 5 s      | 17.7 MB      | Noticeable queueing delay |
| 30 s     | 3.0 MB       | Minutes-scale worst cases for bursts |
| 60 s     | 1.5 MB       | Store-and-forward, not chat |

Multiply by scale. If 100 million users are simultaneously participating
at one cell per 5 seconds, that is 20 million cells per second —
about 20 GB/s (160 Gbit/s) of ingress consisting almost entirely of
cover, sustained forever, plus the egress side, plus mix processing.
At a billion participants it is roughly 200 GB/s (~1.6 Tbit/s). These
are arithmetic illustrations, not measurements of any real service, but
the shape is the point: **cover traffic converts a messaging service's
cost from "proportional to use" to "proportional to population"**, and
the overwhelming majority of the bytes are deliberately useless. That
is the mechanism working as intended — and it is a hard sell against
every other use of the same money, especially for a free product or a
nonprofit.

Users pay too. 17.7 MB/day is ~530 MB/month of mobile data for the
privilege of *not* sending messages, before downstream cover. On
metered plans in much of the world, that is real money spent on
nothing visible. A privacy feature that visibly drains a data plan
will be turned off, and cover traffic that users turn off protects
only the users who remain — a smaller, more identifiable set
(Section 5).

## 2. Battery and the mobile OS say no

Bandwidth is the easy cost. The harder one is wakeups. A phone radio
that transmits every few seconds never sleeps; each transmission also
carries a "tail" period where the radio stays in a high-power state.
Constant-rate sending at chat-like intervals would be a first-order
battery drain, the kind users notice within a day and blame on the app.

Worse, modern mobile operating systems actively prevent this pattern.
iOS and Android aggressively suspend background apps, batch network
activity, and funnel wakeups through push-notification infrastructure
precisely to protect battery life. An app cannot simply decide to emit
a cell every five seconds forever; the OS will defer, coalesce, or
kill it, and the resulting irregular stream leaks exactly the activity
patterns cover was meant to hide. Working around this means fighting
the platform, risking app-store policy problems, and still losing on
devices with strict OEM battery managers.

There is also an irony: the push infrastructure that wakes the app for
real messages (Apple's and Google's) itself learns delivery timing.
Hiding metadata from the network while depending on a platform push
service for wakeups moves the metadata, it does not delete it.

## 3. Latency is a product feature

Mix delay and one-fragment-per-tick queueing add latency by design.
That is acceptable for email-like communication and corrosive for chat,
where people expect sub-second delivery, typing indicators, and read
receipts — each of which is itself a metadata leak that a Veil-style
design must either drop or cover. A messenger that is private but
feels broken loses users to one that feels instant, and a metadata
system's protection depends on how many ordinary users are in the set
(Section 5). The benchmark reports mean and p95 latency next to
observer accuracy for exactly this reason: the trade is the result.

## 4. Abuse control runs on metadata

Spam, harassment, scams, and coordinated abuse are fought largely with
metadata: who sent how much to whom, how fast, with what reputation.
Sealed sender and cover traffic deliberately destroy those signals.
A server that cannot tell who sent a cell, or whether a cell is even
real, cannot easily rate-limit a spammer, enforce blocks at the
network layer, or detect a flooding campaign. Mitigations exist —
anonymous rate-limiting tokens, contact-only delivery, client-side
filtering, proof-of-work or payment gates — but each adds friction,
complexity, or new metadata of its own, and none is free at WhatsApp
scale. For a platform whose biggest daily problem is abuse rather
than state-level metadata surveillance, trading abuse visibility for
metadata resistance is a genuinely hard call, not an oversight.

## 5. The anonymity set has to bootstrap

Cover traffic only hides you among other people sending cover traffic.
On day one, the set is tiny and self-selected: the people running
constant streams are exactly the people an observer would most like to
watch, and participation itself becomes the signal. Protection improves
with adoption, but adoption is slowed by the costs in Sections 1–3,
which are paid immediately and individually, while the benefit is
collective and delayed. This bootstrap problem is why metadata
resistance tends to appear first in niche tools for high-risk users —
where a small set is still worth having — rather than as a default in
mass-market messengers, where turning it on for everyone at once is
the only version that fully works and also the most expensive version
to ship.

Small sets also fail quietly: a country, language community, or time
zone with few participants at 3 a.m. has a small effective anonymity
set regardless of global user counts. The simulation's
`small_network` and `sparse` scenarios exist to show this collapse in
miniature.

## 6. Deployment is measured in years

Even with unlimited budget and platform cooperation, shipping this
means: a new protocol layer, new client behaviour on every platform,
mix infrastructure operated by parties users must trust (or a
distributed mixnet with its own incentive and reliability problems),
formal analysis and independent audits, abuse mitigations, migration
for existing users, and years of operating it before the anonymity set
is large and stable enough for the protection to mean what the design
says. During those years the system is at its most vulnerable
(small set, immature implementation) while attracting the most
scrutiny. Meanwhile the threat model keeps moving: intersection
attacks (THREAT_MODEL.md Section 4) mean even a perfect deployment
raises the cost of relationship identification rather than preventing
it, which complicates the honest sales pitch to users and regulators
alike.

## 7. What partial steps already exist

The absence of full cover traffic is not an absence of metadata work.
Deployed or researched steps that buy part of the protection at a
fraction of the cost:

- **Sealed sender** (deployed by Signal): the server delivers messages
  without learning who sent them, removing sender identity from server
  logs. It does not hide timing, volume, or the receiver.
- **Padding to size buckets**: messages padded so exact length is not
  visible; leaks the bucket, costs a little bandwidth, no cover needed.
- **Private contact discovery** (e.g. Signal's enclave-based design):
  reduces what the server learns about your social graph when finding
  contacts.
- **Onion routing / relays** (Tor; consumer relays such as Apple's
  iCloud Private Relay for web traffic): hides who is talking to which
  service from local observers, without cover traffic — and therefore
  without protection against a global timing observer.
- **Mixnets** (Loopix research; Nym and similar networks): cover
  traffic and mixing as a network layer, accepting the latency and
  bootstrap costs for users who opt in.
- **Disappearing messages, minimal retention, no-ads business models**:
  reducing what exists to be logged, subpoenaed, or breached — often
  the cheapest metadata protection available.

Each step is a point on the cost/protection curve. Veil's simulation
exists to measure where the far end of that curve — full constant-rate
cover — actually lands, including the scenarios where it does badly,
so the argument about whether to pay for it can be had with numbers
instead of slogans.

## 8. Bottom line

Signal and WhatsApp don't do full cover traffic because it costs
continuous bandwidth per user rather than per message, drains battery
against the mobile OS's design, adds latency to a product sold on
immediacy, blinds abuse control, only works once almost everyone is
already doing it, and takes years to deploy safely — all to raise,
not eliminate, the cost of metadata analysis by a patient global
observer. Those are engineering and product realities, not a lack of
imagination. The honest question Veil can help answer is narrower:
*how much* protection does the full design buy, against a stated
observer, at *what* measured overhead and latency — and in which
regimes (small, sparse, repetitive) does it stop buying much at all?
