# Repair several services at once

`slacheck check` ranks repairs that change one service. Some targets need
more than one:

```sh
slacheck check examples/shop.yaml --slo 99.97 --joint-repair
```

```text
No single-service improvement can meet this target.
Joint repair (minimum total increase):
  cart: 99.99% -> 99.995% (+0.005 points)
  catalog: 99.99% -> 99.995% (+0.005 points)
  payment: 99.95% -> 99.995% (+0.045 points)
  cost 0.055; achievable 99.9700025001%
```

A repair moves one service to its exact threshold, or any number of services
to the levels 99%, 99.5%, 99.9%, 99.95%, 99.99%, 99.995% and 99.999%. The cost
is the summed increase in percentage points, weighted by
`--improvement-costs` when given.

When every reachable service is required, the minimum comes from a dynamic
programme over total cost. Topologies with fallbacks or common causes use
branch and bound on the decision diagram. If the search reaches its limit of
200000 evaluations, the output says `search limit reached, not proven` and
the JSON field `optimal` is false. `--format json` carries the same repair
under `joint_repair`.

From Python:

```python
from slacheck.check_input import load_check_input
from slacheck.repair import minimum_cost_repair

topology, _ = load_check_input("examples/shop.yaml")
repair = minimum_cost_repair(topology, 99.97, levels_pct=(99.9, 99.99, 99.999))
```

Benchmark against a hand worksheet: [extended results](https://github.com/Wassbdr/slcmca/blob/showcase/2026-11/benchmarks/extended.md).
