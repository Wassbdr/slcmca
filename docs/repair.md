# Repair several services at once

`slacheck check` ranks repairs that change one service. Some targets need
more than one:

```sh
slacheck check examples/shop.yaml --slo 99.97 --joint-repair
```

```text
No single-service improvement can meet this target.
Joint repair (minimum total cost):
  cart: 99.99% -> 99.995% (+0.005 points)
  catalog: 99.99% -> 99.995% (+0.005 points)
  payment: 99.95% -> 99.995% (+0.045 points)
  cost 0.055; achievable 99.97%
```

A repair moves one service to its exact threshold, or any number of services
to the levels 99%, 99.5%, 99.9%, 99.95%, 99.99%, 99.995% and 99.999%. The cost
is the summed increase in percentage points, weighted by
`--improvement-costs` when given.

When every reachable service is required, the minimum comes from a dynamic
programme over total cost. Topologies with fallbacks or common causes use
branch and bound on the decision diagram. Both prove that no
repair from the menu costs less, and only then is the repair called minimum
cost.

If the search reaches its limit of 200000 evaluations, the repair is reported
as the best found, with a lower bound on the cost of any repair and the gap
between the two:

```text
Joint repair (best found, not proven minimal; any repair costs at least 0.2104, gap 4.4%):
```

`--format json` carries the same repair under `joint_repair`, with `optimal`
false, `cost`, and `lower_bound`. When `optimal` is true, `lower_bound` equals
`cost`. The bound comes from the cheapest cost per unit of downtime removed,
so it is valid but not tight.

From Python:

```python
from slacheck.check_input import load_check_input
from slacheck.repair import joint_repair

topology, _ = load_check_input("examples/shop.yaml")
repair = joint_repair(topology, 99.97, levels_pct=(99.9, 99.99, 99.999))
```

Benchmark against a hand worksheet: [extended results](https://github.com/Wassbdr/slcmca/blob/showcase/2026-11/benchmarks/extended.md).
