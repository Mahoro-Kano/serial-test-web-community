# Community monitoring data contract v1

This project stores **anonymous observation metadata only**. There are two separate database modes:

- `live` is empty by default. `Store(path).ingest(payload)` accepts only validated observations deliberately submitted by a trusted collector. It doesn't probe systems, read logs or discover addresses.
- `demo` is seeded explicitly with `Store(path).seed_demo()`. All records are fictional, and its simulated clock is frozen at seeding. The database refuses live ingestion; use a different file for live mode. Existing live records cannot be converted into demo records. Demo seeding is idempotent.

Use an appropriate, non-public database path and access-restricted server. The store does not supply API authentication, transport security or authentication of collector claims; the server must authenticate collectors separately, reject excessively large input before parsing, and preserve the exact ingest contract. The sample and all demo data are entirely artificial.

## Ingest

JSON object with exactly the four top-level keys below. Arrays may be empty; every record must have exactly the documented fields. No user identity, source IP, hostname, account, credential, message body, prompt, response content, file path, URL, object ID or arbitrary unstructured fields are accepted. Use anonymous IDs and intentionally generic display labels; validation prohibits typical IP/address/account/URL punctuation but cannot determine whether a human-readable label is personally identifying.

```json
{
  "v": 1,
  "nodes": [
    {"id":"n-client","label":"Generic client","kind":"client","cpu":null,"memory":null,"disk":null,"last_seen":1800000000},
    {"id":"n-worker","label":"Generic worker","kind":"worker","cpu":42,"memory":51,"disk":18,"last_seen":1800000000}
  ],
  "edges": [
    {"id":"e-connection","source":"n-client","target":"n-worker","type":"http"}
  ],
  "traces": [
    {"id":"tr-sample","label":"Generic request","events":[
      {"source":"n-client","target":"n-worker","type":"request","at_ms":1799999999900,"status":"pending","bytes":120},
      {"source":"n-worker","target":"n-client","type":"response","at_ms":1800000000000,"status":"ok","bytes":320}
    ]}
  ]
}
```

Replace artificial timestamps with measured timestamps at collection. `last_seen` is integer Unix UTC seconds; `at_ms` is integer Unix UTC milliseconds. Accept last seven days through at most five seconds ahead of local receiver clock. All rows are validated before storage:

| Field | Meaning and accepted values |
| --- | --- |
| node id | `n-` + 1–24 lowercase ASCII letters/digits; anonymous |
| edge id | `e-` + 1–24 lowercase ASCII letters/digits |
| trace id | `tr-` + 1–24 lowercase ASCII letters/digits |
| label | 1–40 letters, digits, spaces and hyphens, starts/ends without space, includes a letter; no private real name |
| node kind | client, gateway, service, worker, storage, database, host |
| metrics | cpu, memory, disk percentages 0–100 or null if not observed |
| edge type | http, tls, tcp, queue, storage, other; distinct source and target |
| event type | request, processing, response, failure, connect, handshake, queue, storage |
| event status | ok, failed, pending, unknown |
| event bytes | integer 0–1,000,000,000 or null if not observed |

All endpoints must refer to existing nodes or nodes provided by the same report. A trace event may refer to itself for internal processing; a topology edge may not. Events must be nondecreasing in time. A trace begins with a non-response/non-failure stage; final `response` with ok/failed to the original source or explicit failed `failure` is terminal. Intermediate responses may have ok status without closing the complete trace. Terminal traces cannot be extended. To update a pending trace, send its entire previous exact event prefix plus appended stages; do not revise old events or reuse the trace ID. Exact duplicate reports are harmless. Nodes only update with newer timestamps and conflicting equal timestamps are rejected; prior edge definitions are immutable. A retry/new operation gets a new trace ID.

Store returns `{"ok":true,"accepted":{"nodes":n,"edges":n,"traces":n}}` on accepted input; count indicates records accepted in the request, not necessarily new rows. Invalid data raises sanitized `ValueError`; transaction rolls back on errors. Bounded arrays contain at most 128 records each, max 128 distinct nodes, 512 distinct edges, 32 events per trace. Latest 2,000 traces retained for a maximum of seven days; old rows pruned on ingestion, excluded on read. Latest 100 recent traces returned in snapshot; trends derive from retained traces. There is no indefinite historical/raw logging.

## Local CLI sample (synthetic data, standard library)
From project root, use an isolated database, not your production file:

```bash
python3 - <<'PY'
import time, tempfile
from pathlib import Path
from serialweb.store import Store
with tempfile.TemporaryDirectory() as d:
    s = Store(Path(d) / "sample.sqlite")
    t = int(time.time())
    report = {"v":1,"nodes":[
      {"id":"n-client","label":"Generic client","kind":"client","cpu":None,"memory":None,"disk":None,"last_seen":t},
      {"id":"n-worker","label":"Generic worker","kind":"worker","cpu":42,"memory":51,"disk":18,"last_seen":t}],
      "edges":[{"id":"e-link","source":"n-client","target":"n-worker","type":"http"}],
      "traces":[{"id":"tr-sample","label":"Generic request","events":[
        {"source":"n-client","target":"n-worker","type":"request","at_ms":t*1000-100,"status":"pending","bytes":120},
        {"source":"n-worker","target":"n-client","type":"response","at_ms":t*1000,"status":"ok","bytes":320}]}]}
    print(s.ingest(report))
    snap = s.snapshot()
    print(snap["mode"], len(snap["nodes"]), len(snap["traces"]))
    s.close()
PY
```

This writes only synthetic metadata to a temporary database and deletes it when the process exits. No network or model calls.

## Snapshot and semantics

`Store.snapshot()` returns one consistent dict:

- `mode`: demo or live.
- `nodes`: documented metrics and last_seen, plus derived `online` (last observation no older than 90 seconds). Lack of samples indicates **unobserved recently**, not proven machine or network failure.
- `edges`: fixed metadata only, not proof of present network connectivity.
- `traces`: up to 100 recent observed traces. Event labels are producer-supplied observations, not reconstructed packet traces. A handshake should only be supplied if independently observed; a response is not a client acknowledgment absent evidence.
- `alerts`: `{node,metric,severity,state,value}` with metrics cpu/memory/disk/missing; active or recovered; warning or critical. Resource warning requires two distinct consecutive valid observations at ≥80%, critical requires two at ≥95%, and recovery requires two at <75%, with each pair no more than 90s apart. Mixed elevated readings support warning, not instant critical. Readings 75–80 sustain prior active state; missing, stale, contradictory or duplicate samples do not become recovery evidence. Unknown clears the pending candidate but never clears a prior active alert. Recovery visible 24h. Missing after 90s no report, recovers when a newer sample arrives. Alerts are UI state only, not outbound notifications.
- `trends`: 24 UTC hourly buckets (24h) and 7 UTC daily buckets (7d), each `{at,requests,completed,failed,p95_ms}`. Buckets have Unix seconds and count each distinct trace whose first event falls in the bucket, terminal outcomes as described, p95 nearest-rank of elapsed first-to-terminal ms (including failures). Missing buckets are all null rather than zero; a pending observed trace yields actual counts requests≥1 and zero completed/failed. This is not a whole-system total or paid usage; limited retention and unsynchronized sender clocks may limit interpretation.
- `resource_history`: `{'24h':{nodeId:[...]},'7d':{nodeId:[...]}}`; per-node arrays of 24 UTC hourly or seven UTC daily records `{at,cpu,memory,disk,cpu_count,memory_count,disk_count}`. Metrics are actual observed sample-weighted means (no mean-of-means); counts number of valid samples per metric, and null with count zero if unobserved. Values can be fractional, percentages are 0–100. Only newly timestamped node readings contribute, never duplicate or older replays. Underlying SQLite retains at most 672 per-node 15-minute aggregate buckets for ≤7 days (latest bucket inclusive), separate sums/counts by metric, maximum 128 nodes. Current buckets can be partial. Demo includes explicitly synthetic history generated at six-hour intervals, a frozen demo clock, and distinct mode; never treat demo or mean values as actual online rate.
- `checks`: empty here; independent authenticated read-only check manager may attach its own data. Store `health()` is just SQLite SELECT 1, not network health proof.

Thread-safe within a store instance. Snapshot executes a read transaction; no heartbeats or synthetic live data are written on viewing. SQLite has bounded application rows, including resource_buckets and per-node/metric alert evidence; file allocation may retain reusable freed pages. Use separate databases for independent tenants/modes; never run multiple producer processes against a single store without unified authorization.

For the local HTTP server, use POST http://127.0.0.1:8765/api/report with Content-Type: application/json and the configured ingest-token in the Authorization: Bearer request header, never in URL, console output or sample code. The server uses distinct ingest and view credentials; see its runtime setup. The CLI sample above avoids credentials altogether.
