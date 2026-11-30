# SmartFactory Fog — project context for Claude Code

University project (module: DevOps & Distributed Systems, Fog/Edge computing). Team of 3-4 students.
The supervisor's top criterion: **make the collaboration between Fog nodes visible and impressive.**
Full proposal: `docs/SmartFactory_Fog_Dossier_Complet.pdf` (in French). Read it before big decisions.
Code comments and user-facing docs are in French; keep that. Talk to me in English or French, either is fine.

## What we are building
A simulated 3-station production line (A cutting, B assembly, C packaging). Each station is run by a Fog node
(same Docker image, env var `NODE_ID`). Nodes protect the human operator locally (no cloud in the safety loop),
share state over MQTT, elect a supervisor, and rebalance work so the line keeps producing when a station slows
down or fails. Everything is simulated (presence = MQTT message, machines = simulator). No computer vision, no ML
training, no certification claims.

Stack: Python 3.12, paho-mqtt **2.x** (always `mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)`), prometheus-client,
Flask+SQLite (cloud-api), Mosquitto, Prometheus, Grafana, Docker Compose, GitHub Actions.

## Model change: identical parallel machines
The three stations are IDENTICAL parallel machines (3 identical cells fed by one shared input stream), not pipeline
stages. Work is shared by moving pieces between machines.

- `plan.py`: `STEPS = 1` (or remove it). Line target = 120 pieces/min TOTAL (40 per machine). Capacities stay
  `NORMAL 54 / ATTENTION 27 / RALENTI 15 / PANNE 0 / DEAD 0` (pieces/min).
- `baseline_rate(target, states) = sum(min(target / n_machines, CAPACITY[s]))`: each machine keeps its fixed share,
  the excess is lost. `pieces_saved_per_min = line_plan rate - baseline`.
- Expected collaboration / baseline / saved: normal `120/120/0`, B `RALENTI 120/95/25`, B `ATTENTION 120/107/13`,
  B `PANNE 108/80/28`. Work distribution unchanged: `40,40,40 / 52.7,14.6,52.7 / 48,24,48 / 54,0,54`.
- Two kinds of failure must be demoable: (1) machine B breaks (`PANNE`) -> A and C absorb what they can (108/120);
  (2) fog node dies but its machine is fine -> the next alive node adopts the machine (`station_owner`), no throughput
  loss after the 6 s detection window (machine-sim safe-speed watchdog covers the gap).

## Core model (already implemented and tested in fog-node/)
- States, priority PANNE > RALENTI > ATTENTION > NORMAL. Capacity (pieces/min): 54 / 27 / 15 / 0 (+ DEAD = 0).
- Work is shared across three identical machines. The line target is 120 pieces/min total (40 each), not a serial pipeline.
- Failure prediction: least-squares slope of vibration over a 30 s window; critical threshold 7.0 mm/s.
- Heartbeat every 2 s, peer dead after 6 s. Supervisor = lowest alive id. Plan is a deterministic function of shared
  state, so any node can recompute it if no plan is received for 10 s. Safety never depends on the supervisor.
- MQTT topics: `usine/{M}/{vibration,temperature,energy,presence,cmd}`, `fog/{M}/{actuators,state}`,
  `fog/heartbeat/{M}`, `fog/leader`, `fog/line/plan`, `fog/maintenance` (see dossier section 4.3 for QoS/retained).

## Decisions already made (do not revisit)
- Supervisor = elected among the 3 nodes (lowest alive id). NO dedicated 4th orchestrator node: it would be a single
  point of failure and hide the collaboration between nodes. A two-level hierarchy is only a "future work" item.
- The leader is only needed for: arbitrating offload requests (never double-book spare capacity), publishing the plan,
  and updating KPI counters. Safety never depends on the leader or on any negotiation: local caps always win.
- Keep the earlier corrections: hysteresis (enter <60 s, leave >120 s), station adoption
  (ring A->B->C->A), presence as a lease (valid ~5 s, sensor republishes every 2 s), LWT with a per-process instance ID
  plus our own publish on SIGTERM, finer histogram buckets (0.0005..0.5 s), cloud outage must not slow the line in fog mode
  (fail-safe to 15 only in `DECISION_MODE=cloud` when the call fails), uplink in its own thread.

## Step 2 architecture
- machine-sim is a separate process (Edge), talks only over MQTT; fog-node never imports it. Watchdog in machine-sim:
  no actuator command for 5 s -> 15 pieces/min.
- Safety is event-driven: MQTT callbacks push events onto a `queue.Queue`, one control thread consumes it (no locks);
  presence handled as soon as dequeued (target well under 50 ms) + a 1 s tick for periodic work.
- `StationController` per station (vibration window, warning flag, human flag, state). Each node keeps passive
  controllers for ALL stations; only the current owner publishes `fog/{M}/state` (with `owner`).
  Heartbeat + LWT are per NODE; state + actuators are per STATION.
- `NodeCore` with injected clock and abstract `Bus` (`MqttBus` real, `InMemoryBus` for tests). Multi-node tests with fake time:
  kill A -> B leader and owner of A within 8 s; A returns -> ownership returns, no flapping; B PANNE -> 108;
  stale state -> DEAD; no plan for 10 s -> local recompute; only the leader publishes plan and KPIs.
- Plan flow: leader publishes `fog/line/plan` on every state change and every 5 s; each node applies
  `min(plan[me], local capacity)`. Metrics on `:8000`, safety latency measured from callback entry to actuator publish.
- Files: `fog-node/{main,node,station,bus,metrics,uplink}.py`, `machine-sim/main.py`.
  Order: Bus + NodeCore + in-memory tests -> MqttBus -> machine-sim -> Docker wiring.

## Collaboration features (core of the project, the supervisor's top criterion)
1. Offloading protocol (contract-net style), IN Step 2, behind a `PlanStrategy` seam (proportional plan = fallback).
   Each node has a PRIVATE spare margin from internal data (temperature headroom, tool wear, energy cost per extra
   piece), revealed only through offers. Topics: `fog/offload/request {id, from, pieces, ts}`,
   `fog/offload/offer {req, from, pieces, cost}`, `fog/offload/award {req, awards{node: pieces}}`.
   Leader collects offers ~300-500 ms, awards the cheapest allocation covering the request, serializes concurrent
   requests. No award within 2 s -> proportional plan. Pure functions `allocate_offers(request, offers)` and
   `node_margin(...)`, tested with `InMemoryBus` (two simultaneous requests, a refusing peer, a dead leader, request
   larger than total spare capacity -> partial cover, the rest is lost).
2. `COLLABORATION=on|off` env var. Off = nodes ignore offers/plans and act alone. Metrics: `negotiations_total`,
   `negotiation_duration_seconds`, `offload_pieces_total`, `negotiation_fallback_total`, messages by type.
   Same scenario must visibly differ on vs off (e.g. operator at B: 120 vs 95).
3. Operator following: `fog/{M}/alert {type:"operator_approaching", from}`. The neighbor enters a VIGILANCE state
   (reduced capacity; propose a value, add it to CAPACITY and the priority list) before its own sensor fires.
   Expose the lead time as a metric.
4. Bonus, only after 1-3 work: single shared maintenance crew, priority by time-to-failure (pure crew_queue +
   leader arbitration).
5. Optional later: non-linear energy model in machine-sim (efficiency drops near max capacity) so load
   balancing is a real trade-off and energy-per-piece means something.

## Deliberate changes vs. the dossier (do NOT revert)
1. **Hysteresis** on the maintenance warning (enter < 60 s, leave > 120 s). Without it, reducing load slows the drift,
   time-to-failure rises above 60 s, state flaps ATTENTION<->NORMAL. Covered by a simulation test.
2. **Owner liveness -> DEAD.** Retained `fog/{M}/state` of a dead node stays on the broker. A station is `DEAD` when
   no state exists or the owner in its latest state is not alive; state timestamps never decide liveness.
3. **Station adoption.** If a node dies, the next alive node in the ring A->B->C->A takes over its station
   (`election.station_owner`). State changes publish immediately, with a 10 s refresh; the simulator watchdog uses no
   actuator command for 5 s -> safe speed (15 u/min).
4. Use MQTT Last Will (LWT) on heartbeat for fast death detection.

## Known pitfalls to handle when writing the runtime
- Uplink to cloud (HTTP, 1.5 s timeout) must run in its own thread, never block the safety loop.
- In `DECISION_MODE=cloud`, if the cloud call fails, fail safe (slow to 15 u/min), never do nothing.
- Prometheus histogram default buckets start at 5 ms: define finer buckets for `safety_decision_latency_seconds`.
- Fog-vs-Cloud latency must not be a bare `sleep()`: inject real latency (`tc netem` or Toxiproxy) or say clearly it is simulated.
- Counters (`line_pieces_total`, `line_pieces_saved_total`) restart when the leader changes: aggregate with `sum(increase(...))`.
- CI: compose uses `build:`, so pushing to GHCR is useless unless compose switches to `image:`. Pick one.
- `depends_on` does not wait for the broker: clients must retry connecting.
- "Pieces saved" compares against a non-polyvalent line (baseline). That is a modeling assumption; say so in the demo.

## Requirements from the supervisor

- Final deployment uses 3 PCs: each runs one machine-sim and one fog-node (A, B, C), connected to one shared broker by
  IP via `MQTT_HOST` / `MQTT_PORT`. Never assume localhost or a shared clock. Network tests come later; currently
  development is on one PC.
- Reduce network load by reporting state on change and using a slow refresh instead of publishing every second.
  Measure messages per second before and after.
- Work order (implemented): the line has an order (`fog/line/order`, retained; default `ORDER_PER_MACHINE=100` x 3,
  created by the leader if none exists, or by the dashboard "Nouvelle commande"). Each machine-sim counts its pieces and
  publishes `usine/{M}/production {order, produced, limit}` (retained, restored on restart). The leader publishes
  `fog/line/quotas` (retained): quota = produced + share of the remainder, split by `line_plan` rate. Recomputed when a
  machine's sensor state or online flag changes (not when only its fog node dies), and rebalanced when a machine finishes
  early. Actuators carry `order` + `limit`; the machine stops at its quota. `COLLABORATION=off` keeps the even split.
  Pure logic in `fog-node/order.py`, tests in `tests/test_order.py`.

### Confirmed runtime fixes

1. Startup/reconnect grace: for about 4 s after startup and each MQTT (re)connection, control only the local station,
   do not adopt stations or publish plans, KPIs, or awards, and do not treat never-seen peers as dead.
2. Detect duplicate node IDs using a random per-process instance ID in each heartbeat. A matching node ID with a
   different instance ID is fatal (`duplicate node id`). Machine-sim uses the same guard with `usine/{M}/alive`.
   MQTT client IDs must be unique (`fog-<id>`, `machine-<id>`, and tool IDs with a PID suffix).
3. `COLLABORATION=off` disables both offloading and station adoption.
4. Compute line-rate, baseline, and pieces-saved KPIs from awarded actuator rates. At normal temperature, node margin
   must offer the full spare capacity (14 pieces/min for 40 -> 54), reduced only above a threshold such as 55 C.
   Expected collaboration-on throughput: operator at B -> 120 total; B PANNE -> 108 total (A and C at 54).
5. On leaving PANNE or receiving `reparer`, clear the station vibration window and warning flag.
6. During negotiation, retain the previous actuator order until an award arrives.
7. Nodes, machine-sim, and `watch.py`, `inject.py`, and `event_log.py` accept `MQTT_HOST` / `MQTT_PORT` and
   `--host` / `--port`; default to `localhost:1883`.

### Clock independence and liveness

- Never compare a timestamp written by another host with the local clock. Heartbeat liveness, plan fallback age, and
  offload timeouts use local monotonic message-arrival time. Payload `ts` is for logs only.
- A peer is alive only while its heartbeat arrived within 6 s locally. A station is effectively `DEAD` if it has no
  state or if the owner in its latest state is not alive; state age does not decide death.
- Every MQTT client uses a 5 s keepalive by default, configurable via `MQTT_KEEPALIVE`, and reconnects with backoff.
- Fake-clock tests should skew payload timestamps by +/- 5 minutes without affecting freshness, election, or adoption.

## Conventions
- Decision logic = pure functions (no network, no globals) so it is unit-testable. I/O lives in `main.py` only.
- Tests: `pytest -q tests` (fallback: `python3 scripts/run_tests_nopytest.py`). Lint: `flake8 fog-node --max-line-length 100`.
- Every decision logs its reason, e.g. "B : présence humaine, plafond 15 u/min".
- Git: feature branches, PRs, CI green before merge. Small commits with clear messages.
- Work in small commits; run the tests after each sub-step.

## Roadmap
- [x] Step 1: pure logic + 17 tests (`fog-node/{rules,predictor,plan,election}.py`)
- [x] Step 2: node runtime (MQTT loop, heartbeat+LWT, adoption, metrics) + machine simulator
- [x] Work order: piece counters, quotas, redistribution of a stopped machine's remainder
- [ ] Step 3: cloud-api (/ingest, /decide), offline buffer, Fog/Cloud comparison
- [ ] Step 4: docker-compose, Prometheus, Grafana provisioning, CI/CD, demo script
- Bonus: web digital twin (MQTT over WebSocket), SQLite buffer, consensus on presence, Raspberry Pi.

## Open decision (ask the team before implementing Step 2's plan logic)
Load balancing: (a) supervisor computes the proportional plan (simple, already tested), or (b) add an offloading
protocol: a node requests help, peers answer with their spare margin, the plan follows from the offers
(more visible collaboration, ~2 extra days). Default recommendation: (b) if time allows.

### Step 2 plan (short, staged)
1. Build the bus abstraction and the `NodeCore` logic with fake-time tests. This gives us the deterministic state,
   heartbeat, leader, and adoption behavior before MQTT exists.
2. Add the real `MqttBus` and MQTT callbacks. Only after that, connect the broker topics and LWT.
3. Implement the machine-sim watchdog and safe-speed fallback. This is the edge-side protection for lost actuator commands.
4. Add the leader plan publication and local enforcement loop. Keep the logic in the node core, not in the broker.
5. Add metrics and cloud uplink isolation in a separate thread. Ensure cloud failures do not compromise local safety.

This is the official Step 2 sequence. No coding starts until approval.
