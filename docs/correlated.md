# Shared zones and other common causes

By default every service fails on its own. Two replicas in one zone do not:
when the zone is out, both are. Declare what they share:

```yaml
common_causes:
  - name: zone-a
    availability_pct: 99.95
    members: [db-primary, db-replica]
```

Each service keeps its measured availability, zone outages included. The
checker splits it into the zone and a service-specific part, so a member is
up only when the zone and its own part are up. The zone is one more variable
in the decision diagram; the result is exact, not a bound. A service cannot
be more available than a cause it belongs to, and the check says so.

```sh
slacheck check examples/shop-zones.yaml
```

```text
Target: 99.9%
Achievable: 99.8650394953%
Ignoring common causes: 99.9149220825% (feasible)
```

The same seven availabilities pass at 99.9% when the two databases are
treated as independent and fail once they share `zone-a`. The output also
gives the minimum availability of the zone with everything else unchanged.

Limits: a cause takes all its members down together. Partial correlation,
such as a zone outage that degrades only some members, is not modelled.
