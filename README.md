# slacheck

`slacheck` verifies whether the availability objective an entrypoint promises can actually be met by the services it calls, and computes the exact availability threshold each dependency needs to make the commitment hold.

![slacheck rejects a 99.94% target on a seven-service shop, names the fix, and passes after it is applied](showcase/demo.gif)

Sloth, Pyrra and OpenSLO validate single-service objectives and generate Prometheus rules. `slacheck` runs upstream on the call graph to verify feasibility: it compiles required calls and fallbacks into one reduced ordered binary decision diagram (BDD), counts shared dependencies once, solves exact single-service thresholds in closed form, and exports valid objectives to Sloth, Pyrra or OpenSLO via `slacheck export`.

| Method | Held-out: infeasible found | Held-out: false positives | Held-out: exact thresholds | All 72 graphs: infeasible found | Public call graphs: infeasible found |
| --- | ---: | ---: | ---: | ---: | ---: |
| **slacheck (exact BDD)** | **19/19** | **0** | **343/343** | **34/34** | **108/108** |
| Hand error-budget worksheet | 19/19 | 0 | not computed | 34/34, 4 false positives | 108/108 |
| slacheck v2 (conservative composition) | 14/19 | 0 | 0/343 | 29/34, 8 false positives | 108/108, 16 false positives |

The held-out and 72-graph columns come from `make bench` ([results](benchmarks/results.md)); the public call-graph column comes from `make bench-extended` ([results](benchmarks/extended.md)).

## Quickstart

```sh
git clone https://github.com/Wassbdr/slacheck && cd slacheck
python -m venv .venv && .venv/bin/python -m pip install .
.venv/bin/slacheck check examples/shop.yaml --slo 99.94
```

The command prints `Achievable: 99.915%`, the verdict `Infeasible`, the repair `payment: 99.95% -> 99.975% (+0.025 points)`, and exits `1`. Text and SARIF round to four decimals (required values up, achievable values down); `--precision 10` prints more and `--format json` is unrounded.

## How it works

![The shop example, the four steps of a check, and the numbers it prints](showcase/how-it-works.png)

A topology file lists services with their measured availability and directed calls (`conjunctive` required edges or `disjunctive` fallback groups). `slacheck` compiles `"the entrypoint answers"` into a reduced ordered BDD over one Boolean variable per service, so a database reached through two paths is counted once. Because the BDD evaluation polynomial is multilinear, each single-service repair threshold is solved in closed form.

[![Explainer video still: the shop call graph with payment raised to its threshold](showcase/stills/explainer.png)](showcase/videos/explainer.mp4)

Three capabilities build on the same diagram:

- **Shared failure zones.** Declare `common_causes` and a zone becomes a shared Boolean variable taking all its members down together (`examples/shop-zones.yaml` drops from 99.9149% independent to 99.865% once two databases share a zone; see [shared zones](docs/correlated.md)).
- **Minimum-cost joint repair.** `--joint-repair` searches via dynamic programming or BDD branch-and-bound for the cheapest set of service upgrades when no single service can fix the target, proving optimality or reporting the exact lower-bound gap ([joint repair](docs/repair.md)).
- **Ecosystem export & trace import.** Import call graphs from OTLP, Jaeger or Tempo (`slacheck import-trace`) and export verified SLOs to Sloth, Pyrra or OpenSLO (`slacheck export`; see [interop](docs/interop.md)).

## CLI, Python API and GitHub Action

[![Demo video still: slacheck output for the infeasible shop target](showcase/stills/demo.png)](showcase/videos/demo.mp4)

```sh
slacheck check topology.yaml --slo 99.95                  # text; exit 0 feasible, 1 infeasible, 2 invalid input
slacheck check topology.yaml --format json                # machine-readable JSON
slacheck check topology.yaml --format sarif               # GitHub code scanning SARIF
slacheck check topology.yaml --slo 99.97 --joint-repair   # least-cost multi-service repair
slacheck export topology.yaml --format sloth --output slo/
```

Start from [`examples/shop.yaml`](examples/shop.yaml), the [tutorial](docs/tutorial.md) and the [worked examples](docs/examples.md).

```python
from slacheck.availability import check_availability
from slacheck.check_input import load_check_input

topology, _ = load_check_input("examples/shop.yaml")
check = check_availability(topology, 99.94)
print(check.achievable_pct, check.thresholds_pct["payment"])
```

Gate pull requests with the [composite GitHub Action](action.yml) (exercised in [`availability.yml`](.github/workflows/availability.yml)):

```yaml
- uses: Wassbdr/slacheck@v0.3.0
  with:
    topology: topology.yaml
```

## Benchmarks

[![Results video still: infeasible commitments found per method](showcase/stills/results.png)](showcase/videos/results.mp4)

**Synthetic graphs (`make bench`).** 72 seeded DAGs with diamond dependencies and fallback groups across development and held-out families (34 infeasible commitments), verified against exhaustive $2^N$ state enumeration ([results](benchmarks/results.md), [protocol](benchmarks/README.md)):

| Method | Held-out recall | Held-out precision | Development recall | Development precision | Thresholds matched |
| --- | ---: | ---: | ---: | ---: | ---: |
| **slacheck (exact BDD)** | **19/19** | **19/19** | **15/15** | **15/15** | **712/712** |
| Hand error-budget worksheet | 19/19 | 19/19 | 15/15 | 15/19 | not computed |
| slacheck v2 (conservative composition) | 14/19 | 14/14 | 15/15 | 15/23 | 0/712 |

**Public call graphs & joint repair (`make bench-extended`).** Evaluated on 19 external graphs (Online Boutique, DeathStarBench social network & hotel reservation, Sock Shop, five Train Ticket entrypoints, and ten Alibaba 2021/2022 microservice trace graphs; 108 infeasible commitments total), `slacheck` detects **108/108** infeasible targets with **0** false positives and matches **3,420/3,420** exact thresholds. Comparing `--joint-repair` against uniform error-budget splitting:

| Dataset | Infeasible | Solver cheaper | Proven minimal | Best found, largest gap | Median worksheet cost / solver cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Synthetic (branching + fallbacks) | 34 | **34/34** | 31/34 | 3, gap up to 4.4% | **5.01x** |
| Public applications (OB, DSB, SS, TT) | 59 | **59/59** | 59/59 | 0 | **1.32x** |
| Alibaba microservice traces | 49 | **49/49** | 49/49 | 0 | **1.13x** |

**Runtime.** Full CLI execution on 200-service topologies (including Python startup and YAML parsing) runs in **141 ms median** (282 ms max on Intel Xeon; 175 ms median on Ryzen 5 5600H WSL2).

## Limits

- Exactness holds relative to the declared model: distinct services fail independently unless grouped in `common_causes`, and a declared common cause takes all members down together (partial correlation is not modelled).
- Trace imports treat every observed call as required and cannot infer silent fallbacks; review imported topologies before enforcing gates.
- Cycles and graphs exceeding the 100,000 BDD node cap are rejected with an explicit split message.
- On 3/34 synthetic joint-repair cases, branch-and-bound hits its 200,000-evaluation cap and reports the best repair found alongside its proven lower-bound gap (at most 4.4%).

## Reproduce

```sh
python -m pip install -e '.[dev,docs]'
make check docs                  # ruff, mypy, pytest, mkdocs --strict
make bench-tools bench           # benchmarks/results.md
make bench-data bench-extended   # benchmarks/extended.md
make eval                        # v1/v2 table from the ISSRE 2026 industry-session study
```

`make eval` reproduces 67/113 detections for `v1` and 113/113 for `v2`, and `python scripts/realistic_study.py` reproduces 8/200 (4.0%) and 179/200 (89.5%) on a synthetic population. These are injected-fault results from the accompanying study presented in the ISSRE 2026 industry session, not production false-alarm rates (see [study mapping](docs/paper_mapping.md)).

## License

MIT, see [LICENSE](LICENSE). Public call graphs under `benchmarks/public/` come from Apache-2.0 repositories at the commits documented in [`scripts/public_topologies.py`](scripts/public_topologies.py).
