# Use with Sloth, Pyrra, OpenSLO and code scanning

## Write the objectives the check accepted

Sloth, Pyrra and OpenSLO each hold one objective per service and do not see
the call graph. `slacheck export` writes one document per reachable service
from a topology that passes:

```sh
slacheck export examples/shop.yaml --format sloth --output slo/sloth
slacheck export examples/shop.yaml --format pyrra --output slo/pyrra
slacheck export examples/shop.yaml --format openslo --output slo/openslo
```

Each objective is the availability the topology declares for that service.
An annotation, `slacheck/minimum-availability-pct`, records the lowest value
that keeps the entrypoint target feasible with the other services unchanged.
Sloth gets the same value as the alert annotation
`slacheck_minimum_availability_pct`, because Prometheus annotation names
cannot contain `/`.

An infeasible target writes nothing and exits 1. `--repair` applies the
cheapest [joint repair](repair.md) first and prints the changes on stderr.

The default SLI is `http_requests_total{service="NAME"}` with `code=~"5.."`
as errors. Pass `--total-query` and `--error-query` with a `{service}`
placeholder for your own metrics. The test suite validates the output with
`sloth validate`, `pyrra generate` and `oslo validate` when the binaries from
`make bench-tools` are present.

## Annotate pull requests

[`.github/workflows/availability.yml`](https://github.com/Wassbdr/slcmca/blob/showcase/2026-11/.github/workflows/availability.yml)
runs the action on the two shop examples for every pull request and uploads
SARIF to GitHub code scanning. In your own repository:

```yaml
permissions:
  contents: read
  security-events: write
steps:
  - uses: actions/checkout@v4
  - uses: Wassbdr/slcmca@showcase/2026-11
    with:
      topology: topology.yaml
      category: slacheck/topology
```

Give each topology its own `category`; uploads with the same category
replace each other. Pull requests from forks cannot upload, so set
`upload-sarif: "false"` for them as the workflow above does.

An infeasible commitment is uploaded as an error, which fails the code scanning
check as well as the job. `level: warning` (CLI: `--sarif-level warning`) keeps
the annotation and the failing step but leaves the code scanning check green;
the workflow above uses it for the example that is infeasible on purpose.
