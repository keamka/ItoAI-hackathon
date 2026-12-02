# Scooter Rebalancing Benchmark, Version 2

The suite contains 1,000 synthetic weekday scenarios. Vans start empty and
can carry up to 10 scooters. They travel on a directed road graph; each edge
has a distance and a travel time for morning, daytime, evening, and night.
Loading and unloading take no simulated time, and vans do not have to return
to their starting nodes.

| Group | Scenarios | Road nodes | Vans | Road closures |
|---|---:|---:|---:|---:|
| Easy | 331 | 8 | 2 | 1 |
| Medium | 330 | 24 | 3 | 1 |
| Hard | 330 | 64 | 5 | 2 |
| Control cases | 9 | 5 | 2 | 0–1 |

## Run the benchmark

Run these commands from `benchmarks_v2/` using Python 3.10 or later:

```bash
python3 make_baseline.py --cases cases --output results/baseline_explicit.csv
python3 scooter_solver.py --cases cases --output results/ours \
  --time-limit 4 --restarts 8 --workers 10 --paths explicit --route-sheets
python3 benchmark.py evaluate cases/edge_closure_detour.json \
  results/ours/edge_closure_detour.json
python3 -m unittest discover -s . -p 'test_*.py' -v
```

The main table requires an `edge_ids` list for every stop. For a separate
stops-only table, use `--paths auto --output results/stops_only`. Generate its
baseline with `python3 benchmark.py run --cases cases --output results/baseline.csv`.
That baseline includes `no_op` and `greedy`; neither is an optimality claim.

`generate.py` regenerates cases. Use `--count 250 --output /tmp/scooter-cases`
for a custom dataset or `--seeds 101 202 303` for specific seeds. The manifest
records a SHA-256 checksum for every case.

## Case format

| Field | Meaning |
|---|---|
| `nodes` | Road junctions or station locations. Coordinates, when present, are for visualisation. |
| `edges` | Directed roads with `id`, `from`, `to`, `distance_km`, and `travel_minutes` by period. Opposite directions have separate IDs. |
| `stations` | Scooter stations with `id`, `node_id`, `available`, and `target`. Total stock equals the sum of all targets. |
| `trucks` | Vans with `id`, `start_node_id`, `capacity`, and `initial_load`. |
| `events` | Scheduled closures: `at_minute` and the list of affected `edge_ids`. A closure applies before any new entry at that minute. |
| `period`, `deadline_minutes` | Travel-time key and the deadline measured from the start of the scenario. |

## Solution format

Routes list stops in visit order. The evaluator unloads before loading at a
stop. In explicit mode, specify every edge between the van's current node
and the stop, or `[]` if it is already there.

```json
{
  "routes": [
    {"truck_id": "v0", "stops": [
      {"station_id": "a", "pickup": 6, "edge_ids": []},
      {"station_id": "d", "drop": 6, "edge_ids": ["A_X", "X_C", "C_D"]}
    ]},
    {"truck_id": "v1", "stops": [
      {"station_id": "b", "pickup": 6, "edge_ids": []},
      {"station_id": "d", "drop": 6, "edge_ids": ["B_D"]}
    ]}
  ]
}
```

The evaluator checks connectivity and rejects entry to a closed road. A van
already on the road can finish traversing it. Without `edge_ids`, the evaluator
chooses the paths itself and may reroute around closures. Do not mix the two
modes in one table. Explicit routes planned against the supplied closure
schedule do not demonstrate replanning in response to an unexpected event.

## Metrics

- `complete`: all stops served, station targets met, and vans empty at the end.
  `unmet_target` reports any remaining deficit.
- `distance_km`: sum of the distances travelled by all vans. Compare this first,
  after checking completeness.
- `makespan_minutes`: time at which the last van finishes. Use this to break
  distance ties. `vehicle_minutes` is the sum of all van travel times.
- `routes`: evaluator replay, including visits, edge entry and exit times, van
  loads, unserved stops, and reroutes.

The `edge_closure_detour` example above is complete: `X_D` closes at minute 1,
so `v0` detours through `C` and finishes at minute 8; `v1` finishes at minute 3.
The total distance is 4.9 km. Without the closure, the control case finishes
in 4 minutes and covers 3.5 km.
