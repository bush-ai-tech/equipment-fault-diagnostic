# Equipment fault diagnostic assistant (IoT)

[![Tests](https://github.com/bush-ai-tech/equipment-fault-diagnostic/actions/workflows/tests.yml/badge.svg)](https://github.com/bush-ai-tech/equipment-fault-diagnostic/actions/workflows/tests.yml)

Machines like pumps, generators and asphalt plant equipment often fail before anyone
notices, and the fault is found only after downtime. This assistant reads sensor
data over MQTT, flags unusual readings, tells the operator what to check first, and
waits for a technician to confirm before any maintenance ticket is created.

**Built with:** Python, MQTT (Mosquitto + paho-mqtt), FastAPI, LangGraph, Langfuse,
SQLite, optional Claude for the operator message.

**Result:** on 130 simulated faults that weren't used for tuning, it caught 129 (99%)
and ranked the correct fault first in 127 (98%). It raised 2 false alarms in 90 normal
runs, and it created no tickets without a technician's approval. Median time from
fault onset to detection was 21 s. See [eval/results/RESULTS.md](eval/results/RESULTS.md).
The data is simulated, so this is not field accuracy.

![Suction pressure falls and vibration becomes unstable on a simulated pump; the fault is flagged 16 seconds after it starts](detection_example.png)

## How it works

```mermaid
flowchart LR
    S[Sensors or simulator] -->|MQTT| M[Mosquitto broker] --> D[Detector<br/>one per machine]
    D -->|incident + evidence| AS
    subgraph LangGraph incident workflow
        AS[assess:<br/>rank the faults] --> EX[explain:<br/>operator message] --> TR["technician_review<br/>(waits, state saved)"]
        TR -->|approve| CT[create_ticket]
        TR -->|reject| DI[dismiss]
    end
    API[FastAPI] <-->|review| TR
```

1. **Detection** ([detector.py](src/faultdiag/detector.py)). The detector learns each
   sensor's normal level and noise during warm-up, then watches for alarm-limit breaches,
   slow drifts (two-sided CUSUM), abnormal noise, and flat-lined signals (a stuck sensor).
   It also tracks slow ambient drift. When the operator changes the load, it
   re-learns the load-dependent baselines, so a load change isn't reported as a fault.
2. **Evidence window.** After the first flag, the detector collects 40 s more data and
   summarises every sensor: which way it moved, by how much, and whether it is noisy or stuck.
3. **Diagnosis** ([diagnosis.py](src/faultdiag/diagnosis.py)). Each known fault has a
   signature (for example, cavitation means suction pressure down and vibration noisy). The
   faults are ranked by how well they match the evidence. This step is deterministic, so
   it can be tested and explained.
4. **Operator message** ([explain.py](src/faultdiag/explain.py)). The operator message says
   what is abnormal, gives the likely cause and lists numbered checks. If `ANTHROPIC_API_KEY`
   is set, Claude writes it in plain language. It can't change the ranking or create
   tickets. Without a key, a template writes the message.
5. **Technician confirmation** ([graph.py](src/faultdiag/graph.py)). The LangGraph
   workflow stops at `technician_review` with `interrupt()`. Its state is saved in a SQLite
   checkpointer, so a restart doesn't lose the review. A technician then approves, rejects or
   corrects the fault code through the API. `create_ticket` is the only node that
   writes a ticket, and the workflow reaches it only after approval.

Machines modelled ([machines.py](src/faultdiag/machines.py)):

| Machine | Sensors | Faults |
|---|---|---|
| Centrifugal pump | bearing temp, vibration, discharge and suction pressure, motor current | bearing wear, cavitation, seal leak, discharge blockage |
| Diesel generator | coolant temp, oil pressure, vibration, exhaust temp, load | cooling failure, low oil pressure, injector fault |
| Asphalt drum dryer | trunnion temp, vibration, exhaust temp, baghouse ΔP, burner fuel | trunnion wear, baghouse blinding, burner fault |
| All | | sensor stuck / signal lost |

## Run it

With Docker:

```bash
cp .env.example .env            # optional: Claude and Langfuse keys
docker compose up -d mqtt api   # broker + API on :8000
docker compose --profile demo up simulator   # 4 machines, 3 with injected faults
pip install httpx               # the script below runs outside Docker
python eval/e2e_mqtt.py --expect 3 --reject D-301   # play the technician
```

Without Docker:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
mosquitto -d                                  # or any MQTT broker
uvicorn faultdiag.api:app --port 8000
python -m faultdiag.simulator --rate 50 \
  --machine P-101:pump:pump_cavitation:250 --machine G-201:generator:gen_cooling_failure:260
```

Open http://localhost:8000/docs for the API. Main endpoints:

| Method | Path | Purpose |
|---|---|---|
| GET | `/incidents?status=awaiting_technician` | Alerts waiting for a technician |
| GET | `/incidents/{id}` | Evidence, ranked faults, operator message, pending question |
| POST | `/incidents/{id}/review` | `{"technician": "...", "approved": true, "fault_code": null, "notes": "..."}` |
| GET | `/tickets` | Maintenance tickets (created only after approval) |
| GET | `/machines` | Latest reading per machine and any open incident |
| POST | `/readings` | HTTP ingest for gateways without MQTT |

Example operator message (from the end-to-end run in
[eval/results/e2e_mqtt_run.txt](eval/results/e2e_mqtt_run.txt)):

```
P-101: suction_pressure_bar down to 0.95 bar (normal 1.18).
Likely cause: Cavitation (insufficient suction head) (confidence: high).
Check first:
  1. Check the suction strainer/foot valve for blockage.
  2. Check the supply tank or sump level.
  3. Confirm the suction valve is fully open; listen for a gravel-like noise at the pump.
A technician must confirm before a maintenance ticket is created.
```

## Evaluation

```bash
python eval/run_eval.py --runs 10     # writes eval/results/{RESULTS.md,summary.json,runs.json}
pytest -q                             # 22 tests
```

Each evaluation run is 600 s of 1 Hz telemetry. Every fault starts at a random time
between 200 s and 330 s, ramps in over 60 to 200 s, and runs at 40% to 100% of full
strength. Normal runs include noise, ambient drift and load changes. The thresholds were
tuned on seeds 0 to 19, and the results below come from seeds 1000 and up.

| Metric | Result |
|---|---|
| Faults detected after onset | 129/130 (99%) |
| Correct fault ranked first | 127/130 (98%) |
| Mild faults (severity < 0.7) ranked first | 37/39 (95%) |
| False alarms on normal runs | 2/90 (2%) |
| Alarms raised before the fault started | 0 |
| Detection delay after onset, median / p90 | 21 s / 44 s |
| Tickets created without technician approval | 0 (unit tests and end-to-end MQTT run) |

The failures are listed in [RESULTS.md](eval/results/RESULTS.md). Mild injector faults
first show up as vibration only, before the exhaust temperature becomes unstable, so no
fault was ranked first in those runs. One burner fault was missed.

## Limitations

- **The data is simulated.** The simulator and the fault signatures come from the same
  engineering assumptions, so these numbers show the pipeline works. They are not field
  accuracy. On real equipment, set the sensor ranges and alarm limits from commissioning
  data, and add fault signatures from the site's maintenance history.
- The system only knows the faults listed above. An unfamiliar pattern is still raised
  as an incident with "no known fault pattern matches", but it isn't diagnosed.
- During warm-up and right after a load change, it learns new baselines (30 to 100 s).
  In that time only the hard alarm limits are active.
- The broker config is a demo (anonymous access). Use TLS and per-device credentials in
  production.

## Project layout

```
src/faultdiag/
  machines.py     sensors, limits and fault signatures per machine type
  simulator.py    telemetry generator with fault injection, MQTT publisher (CLI)
  detector.py     streaming anomaly detection and evidence summary
  diagnosis.py    fault ranking
  explain.py      operator message (template or Claude)
  graph.py        LangGraph incident workflow with technician interrupt
  service.py      wiring: detectors, graph, checkpointer, store
  mqtt_ingest.py  MQTT subscriber
  api.py          FastAPI app
  store.py        SQLite incidents, reviews, tickets
  tracing.py      optional Langfuse tracing
eval/             offline evaluation and end-to-end MQTT check, with saved results
tests/            unit, workflow and API tests
```

## About

Built by Eng. Bush Orina Mongare, an AI agent engineer in Nairobi. I build agents that do the work and ask a
human before anything risky. [Portfolio](https://visionary-brioche-332e7e.netlify.app/) · [LinkedIn](https://www.linkedin.com/in/eng-bush-mong%E2%80%99are-a66a90216/)

Released under the [MIT License](LICENSE).
