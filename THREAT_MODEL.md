# Veil Protocol — Threat Model

> **RESEARCH TOY — NOT SECURE MESSAGING.** This document describes who the
> Veil simulation model does and does not defend against. The simulation
> measures a defined observer against a defined model; it is not a
> security proof, and no result here means any real person would be safe
> using a system built this way.

## 1. What is being protected, and what is not

**Asset:** communication metadata — who talks to whom, when, how often,
and how much — assuming message *content* is already protected by an
end-to-end encrypted layer that this project does not build.

**Not assets here:** content confidentiality (assumed, not provided),
endpoint integrity, account identity, contact lists, or availability.
If any of those fall, metadata protection is mostly moot (Section 6).

The design's claim, at its strongest, is narrow: *against a global
passive observer, in a sufficiently large and honest participant set,
constant-rate cover traffic plus padding, sealed sender, and mix
delay/shuffle drive per-message sender-receiver linkage toward chance,
at a measured bandwidth and latency cost.* Every qualifier in that
sentence is load-bearing. The rest of this document is about the
qualifiers.

## 2. Adversaries

| Adversary | Sees | Modelled? |
|---|---|---|
| Global passive observer | All ingress streams and all mix egress deliveries: timing, counts, sizes (sizes are constant under Veil) | Yes — the default observer; linkage accuracy is measured against it |
| Local passive observer | One user's link, or one network segment (ISP, employer, café Wi-Fi, national gateway for one region) | Partially — it sees a subset of the global view, so global results bound it, but local correlation with outside knowledge is not simulated |
| Malicious / compelled mix | Ingress connections, destination mailboxes, its own delay choices; can log, delay selectively, drop, or watermark | No — named as a residual risk; results do not survive it (Section 5) |
| Malicious participant (Sybil) | Their own cells (known cover), plus whatever the observer sees | Partially — `small_network` gestures at collapse; full Sybil accounting is not simulated |
| Active network adversary | Can delay, drop, duplicate, or inject traffic on links it controls | No — watermarking and related attacks are analysed, not simulated |
| Endpoint adversary | The device itself: keys, plaintext, contact list, notifications | Out of scope and fatal (Section 6) |
| Service operator with logs | Whatever the server/mix retained, subpoenaed or breached after the fact | No — the model keeps no logs; real deployments do, and retention policy becomes the real threat model |

## 3. The global passive observer (the measured adversary)

This adversary watches everything and touches nothing: every user's
constant-rate stream into the mix, and every delivery out of it. Against
plain E2E (`plain_e2e`) it simply reads sender, receiver, time, and size
off the wire — linkage accuracy is essentially perfect, which is the
baseline fact this project exists to illustrate: **E2E encryption hides
content, not relationships.**

Against a Tor-like onion model (`tor_like`) it cannot read the link
directly, but it sees entry events (sender, time, size) and exit events
(receiver, time, size) and correlates them. With distinctive sizes or
quiet periods, timing+size correlation is strong; this is the well-known
reason low-latency onion routing does not claim protection against a
global observer.

Against Veil, the ingress side gives the observer nothing per-message:
every stream is constant-rate, fixed-size cells, real and cover
indistinguishable (assumed — see SPEC.md Section 3). The observer's
remaining signals are:

- **Egress timing and count.** Deliveries leave the mix after random
  delay, shuffled. The observer knows *that* someone received a message
  at a given tick and must guess the sender among plausible participants.
  Per-message accuracy near chance is achievable when the anonymity set
  is large; it degrades exactly when the set is small or traffic sparse.
- **Aggregate volume.** Under the default terminating-cover profile,
  deliveries out of the mix equal real cells in, so total real traffic
  volume over time is visible even though senders are not. Forwarded
  cover would hide this at extra downstream cost (SPEC.md Section 5).
- **Participation.** Who is running a constant stream at all, and when
  they start/stop, is visible. In a world where few people do this,
  participation itself is a signal.
- **Long-term patterns.** See intersection attacks, Section 4. This is
  where per-message protection goes to die.

## 4. Intersection attacks (the long game)

Per-message unlinkability is not relationship unlinkability. If Alice
messages Bob repeatedly over weeks, an observer who sees Bob receive
deliveries at certain times, and sees the set of users active/participating
at those times, can intersect those sets across many observations. Even
if each single guess is near chance, the *intersection* of candidate
sender sets shrinks toward the true recurring sender — especially if
other participants come and go, have diurnal patterns, or only
occasionally participate.

Constant-rate sending blunts the crudest version (everyone is always
"active", so activity sets don't shrink), but it does not eliminate the
attack:

- Participants join, leave, lose connectivity, or let batteries die;
  each absence that coincides with "Bob received nothing" or presence
  that coincides with "Bob received" is evidence.
- If cover terminates at the mix, delivery timing still correlates
  weakly with sending bursts through queueing and mix delay
  distributions; repeated observations average out the randomness.
- Real social graphs are sparse and repetitive — the same few pairs talk
  — which is precisely the structure intersection attacks exploit. The
  simulation's `intersection` scenario (a few fixed pairs over a long
  run) and its `intersection_accuracy` metric exist to put a number on
  this instead of hand-waving it.

Honest summary: cover traffic raises the cost and observation time of
relationship identification; it does not make long-term relationships
invisible to a patient global observer. Any claim otherwise would be
false advertising.

## 5. Attacks the model names but does not simulate

### Timing correlation
Random mix delay decorrelates ingress and egress only as well as its
distribution is wide relative to traffic patterns. Narrow delay, low
traffic, or distinctive burst shapes (a 131-fragment message entering a
queue produces a long run of real cells; egress deliveries to one
mailbox in a corresponding window are suggestive) all help the observer.
Widening delay costs latency directly. There is no free parameter here,
only a trade.

### Size fingerprinting
Fixed-size cells remove per-message size signals *on the modelled
links*. Real systems leak size elsewhere: attachment uploads, media
CDNs, backup sizes, push-notification payloads, and the simple fact that
a long conversation produces more deliveries than a short one. Padding
to buckets (the cheaper real-world compromise) leaks the bucket. Veil
pays for one size everywhere in-model and still cannot speak for the
out-of-model channels.

### Active watermarking
An adversary who can delay a target's ingress cells in a coded pattern
(e.g. bursts and pauses spelling a signature) may detect that pattern,
smeared but recognisable, in egress delivery timing — defeating mix
delay without breaking any cryptography. Defences (very wide delay
distributions, constant-rate egress with forwarded cover) cost latency
and bandwidth. The simulation's observer is passive; watermarking
resistance is **not** measured and must not be inferred.

### Malicious mix
The model has one logical mix and assumes it behaves. A malicious or
compelled mix sees which ingress connection each cell arrived on and
which mailbox each real cell is delivered to; with logging plus its
control over delays, it can correlate far beyond the passive observer,
and can watermark selectively. Sealed sender limits what the mix learns
from the envelope (not the sender identity), but connection-level
metadata remains. Real mixnets distribute trust across independently
operated mixes precisely because of this; Veil's numbers assume an
honest mix and collapse without one.

### Sybil and anonymity-set inflation
Anonymity is counted in honest participants. An attacker running many
fake participants knows their cells are cover and discounts them,
shrinking the effective anonymity set for everyone else. If honest
participation is small — early deployment, a niche community, a single
country's users at 3 a.m. — the set is small no matter what the nominal
user count says. The `small_network` scenario measures the shape of
this collapse; it cannot measure a real adversary's budget.

### Receiver-side leakage
Sending is covered; receiving, in the model, is a delivery leaving the
mix. In reality the receiver's device must wake, download, decrypt, and
notify. Push notifications (via Apple/Google infrastructure), download
timing, read receipts, typing indicators, and presence each leak
receiving activity and often the counterpart's identity to *someone*.
Constant-rate download would close part of this at roughly double the
traffic cost and significant battery cost. Not modelled; residual risk.

### Contact discovery and social graph
Finding who to message usually requires uploading or querying contact
information. Private contact discovery (e.g. enclave-based designs)
reduces server knowledge but is its own hard problem with its own trust
assumptions. The model assumes users already know each other's
mailboxes. A real system's social graph may leak here before Veil's
mechanisms ever get a chance.

## 6. Endpoint compromise: out of scope, fatal

If an adversary controls or observes the endpoint — malware, seized
unlocked device, compromised OS, malicious keyboard, cloud backup with
keys, screenshots, the other party to the conversation — metadata
protection is irrelevant. They see plaintext, contacts, and history
directly. This is not a caveat to skim: for many real at-risk users,
endpoint and counterpart risk dominate network metadata risk. Veil
defends one layer, against one class of observer, under stated
assumptions. It does not make a person safe.

## 7. What Veil does NOT defend (checklist)

- Content, if the assumed E2E layer is absent or broken.
- Endpoint compromise, counterpart disclosure, backups, screenshots.
- A malicious, compelled, or logging mix/server.
- Active watermarking, traffic injection, or selective dropping.
- Sybil-dominated or simply small anonymity sets.
- Long-term relationship identification by a patient observer
  (mitigated in cost, not prevented).
- Participation itself: that you run this at all, and when.
- Aggregate real-traffic volume (default terminating-cover profile).
- Receiver-side patterns: push, download timing, receipts, presence.
- Contact discovery / social-graph leakage.
- Availability: blocking, throttling, or deplatforming the service.
- Anything about groups, calls, media, or multi-device sync.

## 8. Residual risks, stated plainly

1. The model's central assumption — real and cover cells perfectly
   indistinguishable, mix honest — is exactly what a real implementation
   would struggle to achieve and an adversary would attack first.
2. Measured observer accuracy is accuracy of *the implemented attack*.
   A better attack (more side information, longer observation, machine
   learning over features the model doesn't emit) does better. Numbers
   are lower bounds on adversary capability, not upper bounds.
3. Small, sparse, bursty, or repetitive-traffic regimes degrade
   protection sharply; the benchmark grid includes them so the failure
   shape is published, not hidden.
4. Costs are real and continuous: bandwidth, battery, latency, server
   capacity. A protection users turn off, or that only the already-safe
   can afford, protects few people (WHY_NOT_YET.md).
5. Metadata resistance can create a false sense of security that changes
   behaviour for the worse. The RESEARCH TOY banner is part of the
   threat model, not decoration.
