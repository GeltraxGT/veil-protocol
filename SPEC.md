# Veil Protocol — Specification (simulation model)

> **RESEARCH TOY — NOT SECURE MESSAGING.** This document specifies a
> *simulation model* for studying messaging metadata. It is not a protocol
> anyone should implement for real users, it contains no real cryptography,
> and nothing in it protects anyone. Message content is assumed to be
> encrypted by an underlying end-to-end (E2E) layer that this project does
> not build; Veil studies only the metadata layer: who talks to whom, when,
> and how much.

```
Status of this memo

   This is an RFC-style document written for a research simulation. It is
   explicitly NOT an IETF document: it has no RFC number, was not reviewed
   by the IETF, and must not be cited as an Internet standard or draft.
   Requirement keywords (MUST, SHOULD, MAY) describe the simulation model
   only, so that independent implementations of the model agree with each
   other. They impose no obligation on any real system.

Abstract

   Veil is a model of metadata-resistant messaging built from five
   mechanisms: fixed-size cells, constant-rate sending, cover traffic,
   sealed-sender envelopes, and a delaying/shuffling mix. Every user emits
   indistinguishable fixed-size cells at a constant rate whether or not
   they have anything to say; real message fragments ride in some of those
   cells and cover fills the rest. A mix holds cells for a random delay and
   releases deliveries in shuffled batches, so a global passive observer
   sees constant streams in and shuffled deliveries out, with no direct
   sender-to-receiver link to read off. This specification defines the
   cell format, schedule, cover generation, padding/splitting, envelope,
   mix rules, delivery, abuse cases, measurement rules, and limits of the
   model. Companion documents: THREAT_MODEL.md (who this does and does not
   defend against) and WHY_NOT_YET.md (why real messengers do not do this).
```

## 1. Terminology

- **Cell**: the fixed-size unit of transmission. All cells on the wire are
  the same size.
- **Tick**: the model's discrete time step. The constant-rate schedule is
  expressed in cells per tick; mapping a tick to wall-clock seconds is an
  interpretation choice (Section 4.3), not part of the model.
- **Real cell**: a cell carrying a fragment of a user's actual message.
- **Cover cell**: a cell carrying no user content, emitted so that the
  sending stream looks the same whether or not the user is talking.
- **Mix**: the relay that receives cells, holds real cells for a random
  delay, and releases deliveries in shuffled batches. The model uses a
  single logical mix; a real design would need several independent mixes
  (see THREAT_MODEL.md on malicious mixes).
- **Sealed sender**: the sender's identity is inside the E2E-encrypted
  envelope, so the mix/server learns the destination mailbox of a real
  cell but not who sent it.
- **Observer**: the adversary who watches network metadata. The default
  observer is global and passive (THREAT_MODEL.md).
- **Anonymity set**: the effective number of candidate senders for a given
  delivery, as computed by the simulation (entropy-based or counted; the
  implementation documents which).

## 2. Design goals and non-goals

Goals, in order:

1. **Unlinkability against a global passive observer**, as measured by the
   observer's linkage accuracy in simulation — not asserted, measured.
2. **Honest cost accounting**: every privacy claim is reported next to its
   bandwidth overhead, added latency, and delivery rate.
3. **Ablatability**: each mechanism can be switched off (notably cover
   traffic, via the `veil_no_cover` policy) so the model shows which
   mechanism does the work.

Non-goals:

- Content confidentiality (assumed from the E2E layer, not built here).
- Endpoint security. A compromised device is fatal and out of scope.
- Availability against an adversary who can block the service outright.
- Usability, account systems, contact discovery, group messaging, calls,
  media transfer, multi-device sync. All of these leak metadata in real
  systems; none are modelled.
- Deployment. This is a measurement instrument, not a product design.

## 3. Cell format

All cells MUST be exactly one fixed wire size. The model's default cell is
1024 bytes on the wire; the size is a parameter, but within a run it never
varies — a variable size is a fingerprint (THREAT_MODEL.md, size
fingerprinting).

Conceptual layout (the simulation does not serialise real bytes; this is
the shape a real design would need, and the accounting the model charges):

```
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
| Version | Flags |        Random cell nonce (16 bytes)         |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                                                               |
|        Sealed envelope (E2E-encrypted, fixed length)          |
|   - sender identity / certificate (inside encryption only)    |
|   - fragment sequence number and fragment count               |
|   - message fragment payload                                  |
|   - padding to fill the envelope                              |
|                                                               |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|        Destination mailbox token (real cells only;            |
|        cover cells carry an indistinguishable sink token)    |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

Rules:

- The envelope MUST be fixed-length and padded internally, so a short
  message and a full fragment produce identical cells.
- The nonce MUST be random per cell; cells MUST NOT carry sequence
  numbers, timestamps, or sender identifiers outside the envelope. Any
  such field would let the observer correlate ingress and egress.
- Real and cover cells MUST be indistinguishable to anyone except the
  mix (which must learn where a real cell goes) and the receiver (who
  opens the envelope). In the simulation this indistinguishability is
  assumed, not constructed: the model labels cells internally for
  accounting and never exposes the label to the observer. A real design
  would have to *earn* this property cryptographically; assuming it is
  the model's biggest simplification and is flagged as such.
- Usable payload per cell is what remains after envelope and cryptographic
  overhead. The model charges overhead explicitly: with a 1024-byte cell
  and, illustratively, 768 bytes of usable payload, a 100,000-byte message
  needs 131 cells. The exact payload capacity is a model parameter; the
  point is that it is always less than the wire size, so overhead is
  always greater than 1 even before cover traffic is counted.

## 4. Constant-rate schedule

### 4.1 Rule

Every participating user MUST emit exactly one cell per tick, every tick,
for as long as they participate — whether the cell is real or cover. The
stream MUST NOT speed up when the user is typing, slow down when idle, or
pause when the app is backgrounded. Any deviation correlated with real
activity is exactly the signal the design exists to remove.

Consequences that are features, not bugs:

- Sending a message does not create traffic; it *replaces* cover traffic.
- A burst of messages cannot be sent faster than one fragment per tick.
  Bursts queue (Section 6). There is no priority lane: a priority lane
  would be visible.
- Joining or leaving the participant set is visible (a stream starts or
  stops). The model does not hide participation itself.

### 4.2 Queueing

Each user has a FIFO queue of real fragments. At each tick, if the queue
is non-empty the next cell is real; otherwise it is cover. Real traffic
therefore experiences queueing delay proportional to burst size: a message
split into *k* fragments takes at least *k* ticks to leave the sender,
before mix delay. Interactive chat feels this as latency; the benchmark
reports mean and p95 latency so the cost is visible.

### 4.3 What a tick costs (interpretation)

The model is tick-based, but costs become concrete when a tick is mapped
to seconds. At one 1024-byte cell per interval, per user, upstream only,
excluding transport overhead (TLS/TCP/IP headers, retransmissions):

| Interval | Cells/day | Upstream/day |
|---------:|----------:|-------------:|
| 1 s      | 86,400    | 88.5 MB      |
| 5 s      | 17,280    | 17.7 MB      |
| 30 s     | 2,880     | 3.0 MB       |
| 60 s     | 1,440     | 1.5 MB       |

These are arithmetic illustrations, not benchmark results. They also
exclude the downstream side: to hide *receiving* patterns as thoroughly,
delivery/download would need to be constant-rate too (Section 8), roughly
doubling the traffic. WHY_NOT_YET.md develops the cost argument.

## 5. Cover generation

- When a user's queue is empty at a tick, the emitted cell MUST be cover.
- Cover cells MUST be indistinguishable from real cells to the observer
  (Section 3). In a real design this means cover must be generated with
  the same cryptographic operations, sizes, and timing as real cells;
  cheaper cover that differs in any observable way is a label that says
  "this user is idle", which is the opposite of the goal.
- Cover generation MUST NOT depend on the user's real activity pattern
  (e.g. "send cover only during waking hours" reintroduces a schedule
  fingerprint and shrinks the anonymity set at night).
- Default model: cover cells terminate at the mix (they are dropped after
  serving their purpose on the ingress link). This hides *who* is sending
  real cells but not *how much* real traffic exists in aggregate: the
  observer can count deliveries out of the mix. An optional
  forwarded-cover profile — cover cells delivered to random mailboxes so
  egress is also constant-rate — hides aggregate volume too, at the cost
  of downstream bandwidth and receiver battery spent decrypting junk.
  The simulation's default is terminating cover; results MUST state which
  profile was measured, because the two defend different things.

## 6. Padding and splitting

- Every message MUST be padded to a whole number of cells; the final
  fragment is padded inside the envelope. Message length is therefore
  visible only at cell granularity *to the receiver*, and not at all to
  the observer (who sees the constant stream regardless).
- Messages larger than one cell's payload MUST be split into fragments,
  each in its own cell, with sequence/count inside the envelope so the
  receiver can reassemble. Fragments enter the sender's FIFO queue
  (Section 4.2).
- There MUST NOT be a "small message" fast path with smaller cells or
  immediate sending. Size buckets (pad to the next of a few sizes) are a
  cheaper real-world compromise, but they leak the bucket; Veil's model
  deliberately pays for a single size so the cost of full padding is
  measured, and the ablation policies show what cheaper choices give up.

## 7. Sealed-sender envelope

- The sender's identity, and any sender certificate, MUST appear only
  inside the E2E-encrypted envelope. The mix learns: a cell arrived on
  some ingress connection (it necessarily knows which connection, though
  not — under the model — which cells on it are real), and for a real
  cell, the destination mailbox. It does not learn the sender from the
  envelope.
- The receiver, on opening the envelope, learns who sent the message and
  can authenticate them via the E2E layer. Replies are new messages
  through the same constant-rate stream; there is no reply channel that
  bypasses the schedule.
- Sealed sender removes the server's easy abuse lever: if the server
  cannot see who sent a cell, it cannot trivially rate-limit or block a
  spammer by identity. Section 10 covers the resulting abuse problem;
  real sealed-sender deployments pair it with anonymous rate-limiting
  tokens or similar, which this model does not build.

## 8. Mix delay, batching, and delivery

- The mix MUST hold each real cell for a random delay drawn independently
  per cell (model default: a geometric/exponential-style delay with a
  configurable mean, in ticks) and MUST release deliveries in shuffled
  order. Deterministic delay is not a mix: if every cell emerges exactly
  *d* ticks after entering, the observer just shifts the ingress timeline
  by *d* and correlates.
- Batching and delay trade against each other and against latency. A
  batch released only when it reaches a threshold size gives a larger
  anonymity set per delivery but unbounded delay when traffic is sparse;
  a pure random delay bounds expected latency but, in a small network,
  may release a delivery when only one plausible sender was active.
  The model measures both failure shapes via the `small_network` and
  `sparse` scenarios rather than assuming them away.
- Delivery is to the receiver's mailbox. The model assumes the receiver
  collects deliveries; *how* they collect is itself metadata. If
  receivers download only when notified, the download pattern reveals
  receiving activity even if sending is perfectly covered. Full symmetry
  requires constant-rate download (or constant-rate push of fixed-size
  cells), at roughly double the traffic cost. The simulation's observer
  sees deliveries leaving the mix; receiver-side collection patterns are
  noted as a residual risk in THREAT_MODEL.md, not modelled.
- Delivery MUST NOT be acknowledged over a side channel that correlates
  with the original message (read receipts, typing indicators, and
  presence are all metadata leaks in real messengers; the model has
  none of them, which is another way it is easier than reality).

## 9. Comparison policies (what the model measures against)

The simulation implements four policies over an identical seeded
real-message trace, so differences are attributable to the policy, not
the workload:

- `plain_e2e`: content encrypted, metadata fully exposed. The observer
  sees exact sender, receiver, tick, and size. This is the baseline that
  shows what E2E encryption alone does not hide.
- `tor_like`: a three-hop onion-style model. No direct sender-receiver
  link, but the observer sees entry (sender, tick, size) and exit
  (receiver, tick, size) and attacks with timing+size correlation.
- `veil`: the full design above — constant rate, cover, padding, sealed
  sender, mix delay/shuffle.
- `veil_no_cover`: ablation — padding, mix, and sealed sender, but cells
  are sent only when real. This isolates cover traffic's contribution:
  if `veil_no_cover` performed as well as `veil`, cover would be wasted
  bandwidth. (It does not; that is a result to measure, not assume.)

## 10. Abuse considerations

Metadata resistance removes the signals that abuse control usually relies
on. The model names these problems; it does not solve them.

- **Cover flooding.** Constant-rate sending caps each identity's rate,
  but an attacker with many identities multiplies their share of mix
  capacity and can crowd out honest cells or inflate costs. Per-identity
  caps are only as strong as identity is expensive (see Sybil below).
- **Sybil anonymity-set inflation.** If one attacker controls most
  "users", the nominal anonymity set is large and the effective one is
  tiny: the attacker knows their own cells are cover and discounts them.
  Any anonymity claim MUST be read as "among honest participants", and
  small or attacker-dominated networks collapse (measured, in miniature,
  by `small_network`).
- **Spam and harassment via sealed sender.** A server that cannot see
  senders cannot easily block them; receivers need client-side filtering,
  contact-only delivery, or anonymous rate-limit tokens. Each mitigation
  reintroduces some metadata or friction. Real sealed-sender systems
  accept this tension explicitly.
- **Mailbox storage exhaustion.** Undelivered real cells (and, under
  forwarded cover, junk) consume storage. Expiry policies then leak
  timing (a cell expiring says something about receiver absence).
- **Mix compromise and collusion.** A single logical mix is a single
  point of trust: a malicious or compelled mix that logs ingress
  connections and egress deliveries can correlate far better than the
  passive observer, especially combined with active delay manipulation
  (watermarking, THREAT_MODEL.md). Real mixnet designs distribute this
  trust across independently operated mixes; the model does not, and its
  results MUST NOT be read as surviving a malicious mix.
- **Timing watermarking.** An active adversary who can delay a target's
  ingress stream in a coded pattern may recognise the pattern in egress
  delivery timing despite random mix delay, if the delay distribution is
  too narrow. Widening the delay distribution costs latency; the trade
  is fundamental, not an implementation detail.

## 11. Measurement rules

Results from this model are only meaningful under stated rules:

1. **Fair trace.** For a given scenario and seed, the underlying
   real-message trace (who sends to whom, when, how large) MUST be
   identical across policies. The observer sees only policy-shaped
   metadata.
2. **Stated observer.** Every accuracy number MUST name the observer and
   attack it was measured against (default: global passive observer,
   best linkage attack implemented in the simulation). "Observer
   accuracy" without an observer is marketing.
3. **Chance baseline.** Linkage accuracy MUST be reported next to the
   chance level for the scenario's user count. Near-chance in a
   10-user network and near-chance in a 10,000-user network are
   different claims.
4. **Costs alongside privacy.** Observer accuracy MUST be reported with
   overhead ratio (wire bytes / useful bytes), cover ratio, mean and
   p95 latency, and delivery rate. A policy that wins on accuracy by
   spending 100x bandwidth or adding an hour of latency has not "won".
5. **Seeds and scenarios, not anecdotes.** Benchmarks run all policies x
   all scenarios x seeds {1, 42, 1337} (`bench/bench.py`) and report the
   full grid, including scenarios where the design does badly
   (`small_network`, `intersection`). Cherry-picked cells of the grid
   MUST NOT be quoted as the result.
6. **Intersection is a first-class metric.** Long-term linkage accuracy
   across the whole run (`intersection_accuracy`) is reported separately
   from per-message accuracy, because repeated contact patterns defeat
   per-message protections over time.
7. **No fabricated numbers.** If the simulation core is absent, the
   benchmark refuses to run (exit 2) rather than emitting plausible
   results. Documentation numbers are either measured by the benchmark
   or labelled as arithmetic illustrations.

## 12. Limits

- The model assumes cover/real indistinguishability, honest mix
  behaviour, and a functioning E2E layer. Each assumption is load-bearing
  and each is attacked in THREAT_MODEL.md.
- A single logical mix, no multi-hop path selection, no guard/exit
  distinction, no network-layer addressing (IP addresses, NAT, DNS, TLS
  fingerprints) — all abstracted away.
- No groups, calls, media, presence, typing, read receipts, contact
  discovery, backups, or multi-device behaviour. Real metadata leakage
  is dominated by exactly these features.
- Tick-based time hides clock skew, jitter, and processing delays that
  real correlation attacks exploit.
- Simulation accuracy numbers describe *this* observer against *this*
  model. They are evidence about design trade-offs, not a security proof
  and not a prediction about any real system.

## 13. Security considerations

This entire document is a security consideration, and its conclusion is
negative: **do not build this as specified and expect safety.** The model
exists to measure how much cover traffic, constant-rate sending, padding,
sealed sender, and mixing help against a defined observer, and what they
cost. Anyone needing metadata-resistant communication today should use
audited, deployed systems and understand their documented limits, not a
research toy.

## 14. IANA considerations

None. This is not an IETF document and requests no assignments.

## 15. References (background, not endorsement)

- Loopix and the mixnet literature (cover traffic, Poisson mixing,
  stratified mixes) — the closest deployed-research relatives of this
  model.
- Mixminion / Type III remailers — historical mix design and its abuse
  and reliability lessons.
- Signal's sealed-sender and private-contact-discovery write-ups —
  deployed partial steps discussed in WHY_NOT_YET.md.
- Tor design documentation — onion routing without cover traffic, the
  `tor_like` baseline's inspiration.
- Statistical disclosure / intersection-attack literature — why repeated
  observations defeat per-message anonymity over time.
