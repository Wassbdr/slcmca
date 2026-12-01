# Availability benchmark

After `python -m pip install -e .`, run `make bench-tools` on Linux x86-64
to download and verify the pinned releases into `.bench-tools/`:

| Tool | Linux x86-64 release |
| --- | --- |
| Sloth 0.11.0 | [sloth-linux-amd64](https://github.com/slok/sloth/releases/download/v0.11.0/sloth-linux-amd64) |
| Pyrra 0.8.4 | [Linux archive](https://github.com/prometheus-community/pyrra/releases/download/v0.8.4/pyrra_0.8.4_Linux_x86_64.tar.gz) |
| OpenSLO oslo 0.13.0 | [oslo-0.13.0-linux-amd64](https://github.com/OpenSLO/oslo/releases/download/v0.13.0/oslo-0.13.0-linux-amd64) |

On another platform, put the corresponding executables `sloth`, `pyrra`,
and `oslo` on PATH. Run `make bench` to write [results.md](results.md).
Missing tools are marked as "not installed"; the slacheck and worksheet
checks still run. No Prometheus server is needed.

- Development: the repository's Alibaba-inspired tree-like generator with
  occasional shared callees, seeds 11, 29 and 47.
- Held out: entrypoint with required stages, each using two interchangeable
  providers that depend on a shared service, seeds 101, 131 and 167.
- Twelve graphs per seed with 6 to 12 services. Inputs are synthetic; component
  unavailability is uniform from 0.01 to 0.8 percentage points. The commitment
  budget is drawn independently of these service availabilities. The first seed
  of each family also generates one 200-service graph for timing.
- The oracle enumerates every up/down assignment for small graphs and evaluates
  the topology as a Boolean success condition. For each service it also sums
  the probabilities of failure with the service forced up or down, then solves
  for the minimum service availability between these endpoints.

Reference commands: `sloth validate`, `pyrra generate`, and `oslo validate`.
Each receives the 30-day entrypoint objective and a synthetic request SLI
selector in its native format. They do not receive the graph because the
tested manifests cannot express dependency success conditions. The benchmark
checks that each command succeeds, including that Pyrra writes its rules.
Acceptance is not a feasibility verdict; the score counts no infeasibility
flags and no service thresholds. We do not compare monitoring or alerting.

The hand worksheet starts with the
[Google SRE Workbook error budget](https://sre.google/workbook/implementing-slos/):
allowed failed requests = (1 - goal) × total requests. It sums the failure
allowance for mandatory services once each (over the same request population).
A service reached by every redundant branch is mandatory and counted once.
This common conservative arithmetic for a required chain is not an exact
probability calculation and ignores residual failure in optional branches.
The Workbook explicitly cautions against ignoring common failure domains;
it does not prescribe this worksheet as a general graph solver.

Use `slacheck check examples/shop.yaml --slo 99.9` for the same
model on a declared topology. It operates on the declared availabilities
without paper-v2 safety margins. Distinct services with correlated failures
need a modeled shared dependency; the probabilities alone do not determine
their correlation. The graph is compiled to a reduced ordered decision
diagram, then one forward and one reverse pass solve the thresholds. Some
graphs require exponentially many decision nodes. The checker refuses scopes
too large to compile instead of substituting an approximation.

## Timing on other machines and runs

The runtime table in [results.md](results.md) is from the Intel Xeon machine
named in its header. The same 200-service CLI measurement, seven samples, run
by the owner on an AMD Ryzen 5 5600H / WSL2: 175 ms median, 229 ms max.

A fresh `make bench` run on 2026-11-30, on an Intel Xeon VM with the same CPU
label as the header of results.md, measured 180.13 ms median and 185.92 ms max
on the held-out graph (177.90 ms and 189.36 ms on the development graph). The
committed table was kept. Runtimes vary with the machine and its load; the
target is under 1 s for 200 services.

## Public call graphs

`make bench-extended` writes [extended.md](extended.md) and
[extended.json](extended.json). It evaluates call graphs that the author did
not write:

| Dataset | Source | Licence | In this repository |
| --- | --- | --- | --- |
| Online Boutique | [GoogleCloudPlatform/microservices-demo](https://github.com/GoogleCloudPlatform/microservices-demo) | Apache-2.0 | `public/online-boutique.yaml` |
| DeathStarBench social network and hotel reservation | [delimitrou/DeathStarBench](https://github.com/delimitrou/DeathStarBench) | Apache-2.0 | `public/social-network.yaml`, `public/hotel-reservation.yaml` |
| Train Ticket | [FudanSELab/train-ticket](https://github.com/FudanSELab/train-ticket) | Apache-2.0 | `public/train-ticket-*.yaml` |
| Sock Shop | [microservices-demo](https://github.com/microservices-demo) service repositories | Apache-2.0 | `public/sock-shop.yaml` |
| Alibaba microservice traces 2021 and 2022 | [alibaba/clusterdata](https://github.com/alibaba/clusterdata) | research and study use, no redistribution licence | not committed |

`python -m scripts.public_topologies` reads each application graph from source
at the commit pinned in [scripts/public_topologies.py](../scripts/public_topologies.py):
Kubernetes `*_ADDR` variables for Online Boutique, `config_json` lookups and
Lua clients for the social network, `srv-*` dials and store handles for hotel
reservation, `ts-*-service` names in Java sources for Train Ticket, and one
checked source pattern per edge for Sock Shop. Train Ticket has no single
front door in its sources, so the five uncalled services with the largest
reachable sets each give one graph. Back edges of call cycles are dropped.

`make bench-data` also downloads the first call graph file of each Alibaba
release (162 MB and 223 MB) into `.bench-data/`. For each release it takes the
200 most frequent entry services, builds the union call graph of their traces,
and keeps the first five with 5 to 60 services. Service identifiers in the
traces are already hashed; the derived files rename them `ms-00`, `ms-01` and
so on. Downstream services reached by `db`, `mc` or `mq` calls are stores.
Cite [Luo et al., SoCC 2021](https://doi.org/10.1145/3472883.3487003) when
using the traces.

### SLO assignment protocol

The public graphs carry no SLOs. The protocol below is fixed before any
checker runs and does not look at the graph:

1. Each service draws its availability uniformly from 99.9%, 99.95% and
   99.99%. Each store (database, cache, queue) draws from 99.95%, 99.99% and
   99.995%. These are the tiers cloud providers publish for single-zone
   compute and managed stores.
2. The draw is seeded by the graph name and a seed in 1, 2, 3.
3. Each assignment is checked against three entrypoint targets: 99%, 99.5%
   and 99.9%.
4. Every observed call is required. A trace or a source reference shows that
   a call happens, not that a fallback exists.

Step 4 makes the reference answer a closed form: the entrypoint availability
is the product over reachable services, and the threshold of a service is the
target divided by the product of the others. The benchmark computes this
independently of the decision diagram. It also means this dataset does not
exercise redundancy; the synthetic held-out family does.

### Joint repair

For every infeasible commitment, `joint_repair` is compared with a
worksheet repair: split the error budget evenly over the reachable services
and raise each service that exceeds its share to the next listed level. Both
use the same levels and the same cost, the summed increase in percentage
points. Small cases are also solved by trying every selection.
