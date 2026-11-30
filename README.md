# slacheck

slacheck tells SREs whether the availability a service promises can be met by the services it calls, and gives each service the exact availability that would make the promise hold.

![slacheck rejects a 99.94% target on a seven-service shop, names the fix, and passes after it is applied](showcase/demo.gif)

Sloth, Pyrra and OpenSLO validate one objective at a time. slacheck reads the call graph as well: it compiles required calls and fallbacks into one decision diagram, counts a shared service once, and evaluates the entrypoint's availability exactly. From the same diagram it solves, for each service, the minimum availability that makes the target feasible with the others unchanged.

| Method | Held-out: infeasible found | Held-out: false positives | Held-out: exact thresholds | All 72 graphs: infeasible found | Public call graphs: infeasible found |
| --- | ---: | ---: | ---: | ---: | ---: |
| slacheck | **19/19** | **0** | **343/343** | **34/34** | **108/108** |
| Hand error-budget worksheet | 19/19 | 0 | not computed | 34/34, 4 false positives | 108/108 |
| slacheck paper v2 | 14/19 | 0 | 0/343 | 29/34, 8 false positives | 108/108, 16 false positives |
| Sloth | 0/19 | 0 | not computed | 0/34 | 0/108 |
| Pyrra | 0/19 | 0 | not computed | 0/34 | 0/108 |
| OpenSLO oslo | 0/19 | 0 | not computed | 0/34 | 0/108 |

The held-out and 72-graph columns come from `make bench` ([results](benchmarks/results.md)); the public column comes from `make bench-extended` ([results](benchmarks/extended.md)).

```sh
git clone --branch showcase/2026-11 https://github.com/Wassbdr/slcmca && cd slcmca
python -m venv .venv && .venv/bin/python -m pip install .
.venv/bin/slacheck check examples/shop.yaml --slo 99.94
```

The last command prints `Achievable: 99.915%`, the verdict `Infeasible`, the repair `payment: 99.95% -> 99.975% (+0.025 points)`, and exits 1. Text and SARIF round to four decimals, required values up and achievable values down; `--precision 10` prints more and `--format json` is never rounded.

## How it works

![The shop example, the four steps of a check, and the numbers it prints](showcase/how-it-works.png)

A topology file lists services with their measured availability and the calls between them. A call is required, or it is one of several alternatives where any one is enough. The checker builds a reduced ordered decision diagram of "the entrypoint answers" over one Boolean variable per service, so a database reached through two paths is counted once. The probability of that diagram is the achievable availability. It is linear in each service's availability, which gives each threshold in closed form.

[![Explainer video still: the shop call graph with payment raised to its threshold](showcase/stills/explainer.png)](showcase/videos/explainer.mp4)

Three additions build on the same diagram:

- **Shared zones.** Declare `common_causes` and a zone becomes one more variable that takes all its members down. `examples/shop-zones.yaml` passes 99.9% when its two databases are treated as independent (99.9149%) and fails once they share a zone (99.865%). See [shared zones](docs/correlated.md).
- **Joint repair.** `--joint-repair` finds the cheapest set of service changes when no single service can fix the target, and says whether that minimum is proven or only the best found with its gap. See [joint repair](docs/repair.md).
- **Export.** `slacheck export` writes Sloth, Pyrra or OpenSLO objectives from a topology that passes. See [interop](docs/interop.md).

## Use it on your own data

[![Demo video still: slacheck output for the infeasible shop target](showcase/stills/demo.png)](showcase/videos/demo.mp4)

Command line:

```sh
slacheck check topology.yaml --slo 99.95                  # text; exit 0 feasible, 1 infeasible, 2 invalid input
slacheck check topology.yaml --format json                # for scripts
slacheck check topology.yaml --format sarif               # for code scanning
slacheck check topology.yaml --slo 99.97 --joint-repair   # least-cost repair across services
slacheck export topology.yaml --format sloth --output slo/
```

Start from [`examples/shop.yaml`](examples/shop.yaml). The [tutorial](docs/tutorial.md) covers graphs built from OTLP, Jaeger or Tempo traces and targets read from OpenSLO files; the [worked examples](docs/examples.md) show three complete runs. `--improvement-costs costs.yaml` ranks repairs by a linear cost per percentage point.

Python:

```python
from slacheck.availability import check_availability
from slacheck.check_input import load_check_input

topology, _ = load_check_input("examples/shop.yaml")
check = check_availability(topology, 99.94)
print(check.achievable_pct, check.thresholds_pct["payment"])
```

Pull requests: the [composite action](action.yml) runs the check, uploads SARIF to GitHub code scanning and fails the job on an infeasible target. This repository runs it on its own examples in [`availability.yml`](.github/workflows/availability.yml).

```yaml
- uses: Wassbdr/slcmca@showcase/2026-11
  with:
    topology: topology.yaml
```

There is no web UI. The three interfaces are the CLI, the Python API and the action.

## Benchmarks

[![Results video still: infeasible commitments found per method](showcase/stills/results.png)](showcase/videos/results.mp4)

**Synthetic graphs, `make bench`.** 72 seeded graphs in a development and a held-out family, 34 infeasible commitments, checked against exhaustive state enumeration. Full tables, seeds and reference tool versions: [results](benchmarks/results.md), [protocol](benchmarks/README.md).

| Method | Held-out recall | Held-out precision | Development recall | Development precision | Thresholds matched |
| --- | ---: | ---: | ---: | ---: | ---: |
| slacheck | 19/19 | 19/19 | 15/15 | 15/15 | 712/712 |
| Hand error-budget worksheet | 19/19 | 19/19 | 15/15 | 15/19 | not computed |
| slacheck paper v2 | 14/19 | 14/14 | 15/15 | 15/23 | 0/712 |
| Sloth, Pyrra, OpenSLO oslo | 0/19 | n/a | 0/15 | n/a | not computed |

Sloth, Pyrra and oslo accept the reference manifests. They validate objectives or generate rules; their manifests cannot express which calls a service needs.

**Public call graphs, `make bench-extended`.** 19 graphs the author did not write: Online Boutique, DeathStarBench social network and hotel reservation, Sock Shop, five Train Ticket entrypoints, and ten graphs derived from the Alibaba 2021 and 2022 microservice traces. Availabilities are assigned by a seeded [protocol](benchmarks/README.md#public-call-graphs) and are a separate input from the graphs. Every observed call is treated as required, so the reference is a closed-form product and the hand worksheet is exact on this dataset.

| Dataset | Graphs | Infeasible | slacheck recall | slacheck false positives | Thresholds matched | Sloth, Pyrra, OpenSLO oslo |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Applications | 9 | 59 | 59/59 | 0 | 1386/1386 | 0/59 |
| Alibaba traces | 10 | 49 | 49/49 | 0 | 2034/2034 | 0/49 |

**Joint repair against a hand worksheet, `make bench-extended`.** The worksheet splits the error budget evenly and rounds each short service up to a listed level. Both always produce a working repair; the solver's is cheaper in every case.

| Dataset | Infeasible | Solver cheaper | Proven minimal | Best found, largest gap | Median worksheet cost / solver cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Synthetic | 34 | 34/34 | 31/34 | 3, gap up to 4.4% | 5.01 |
| Applications | 59 | 59/59 | 59/59 | 0 | 1.32 |
| Alibaba traces | 49 | 49/49 | 49/49 | 0 | 1.13 |

A repair is called minimum cost only when that is proven. The 3 others are the best found within the search limit; the gap is (cost - lower bound) / cost.

**Common cause, `make bench-extended`.** An API in front of two redundant databases at 99.9% each, both in one zone at 99.95%, target 99.95%: the independent model reports 99.9899% and feasible; the shared-zone model and an enumeration of the 16 states both give 99.9399% and infeasible.

**Runtime.** CLI on 200 services, seven samples per graph, process start and YAML reading included.

| Machine | Median | Max |
| --- | ---: | ---: |
| Intel Xeon, held-out graph ([results](benchmarks/results.md)) | 141.00 ms | 282.17 ms |
| Intel Xeon, development graph ([results](benchmarks/results.md)) | 141.32 ms | 281.72 ms |
| Intel Xeon VM, held-out graph, fresh `make bench` run on 2026-11-30 ([protocol](benchmarks/README.md)) | 180.13 ms | 185.92 ms |
| AMD Ryzen 5 5600H / WSL2 (measured by the owner, [protocol](benchmarks/README.md)) | 175 ms | 229 ms |

Runtimes vary with the machine and its load: the two Intel Xeon rows are the same benchmark on the same kind of VM on different days. The target is under 1 s for 200 services, and every run above meets it.

## Limits and failure cases

- The result is exact for the declared model only. Services fail independently unless a common cause is declared, and a declared cause takes every member down together. Partial correlation is not modelled.
- Trace sampling can omit calls. An imported graph treats every observed call as required and never infers redundancy; check it before trusting a verdict.
- Availabilities are inputs. A measurement taken over a short window makes the verdict as uncertain as the measurement.
- Joint repair chooses from a fixed list of levels plus the exact single-service thresholds. On 3 of the 34 synthetic cases the search stopped at its limit of 200000 evaluations. Those repairs are reported as best found, with a lower bound on the cost of any repair; the gap is at most 4.4%.
- The exact checker rejects call graphs with cycles and scopes that exceed its decision diagram limits. Split commitments by entrypoint when that happens.
- The Alibaba graphs are derived from one trace file per release and are not redistributed here; `make bench-data` downloads them (385 MB).
- `--method v2` is the conservative composition from the paper, kept for reproduction. It raised 16 false positives on the public graphs and missed 5 held-out commitments.

## Reproduce

```sh
python -m pip install -e '.[dev,docs]'
make check docs          # lint, types, tests, documentation
make bench-tools bench   # benchmarks/results.md
make bench-data bench-extended   # benchmarks/extended.md
make dist                # build, twine check, clean install, no upload
make eval                # paper table
```

`make eval` reproduces 67/113 detections for paper v1 and 113/113 for paper v2. `python scripts/realistic_study.py` reproduces 8/200 (4.0%) and 179/200 (89.5%) on a separate synthetic population. These are injected-fault results from the ISSRE 2026 paper, not production false-alarm rates. See the [paper mapping](docs/paper_mapping.md).

`bash showcase/make_showcase.sh --video` rebuilds the GIF, the three videos, the poster and the diagram from the result files. It needs VHS 0.10.0, ttyd 1.7.7, FFmpeg, jq and the cairo and pango libraries for Manim 0.19.0. Fonts are IBM Plex (OFL 1.1), shipped in `showcase/video/fonts`. Asset sizes and captions are listed in [`showcase/media.json`](showcase/media.json).

Releases are described in the [changelog](CHANGELOG.md) and the [release checklist](docs/release.md).

## Licence

MIT, see [LICENSE](LICENSE). Public call graphs under `benchmarks/public/` are extracted from Apache-2.0 repositories at the commits listed in [`scripts/public_topologies.py`](scripts/public_topologies.py).
