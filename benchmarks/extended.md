# Public call graphs, joint repair and common causes

Regenerate with `make bench-extended`. Protocol and sources: [README](README.md).

## Public call graphs

Call graphs not written by the author. Each graph gets three seeded SLO assignments
and three targets (99%, 99.5%, 99.9%). Every call is required, so the reference
verdict and thresholds are the closed-form product over reachable services.

### Applications

9 graphs, 81 commitments, 59 infeasible.

| Method | Recall | Precision | False positives | Thresholds matched |
| --- | ---: | ---: | ---: | ---: |
| slacheck independent | 59/59 | 59/59 | 0 | 1386/1386 |
| slacheck v2 | 59/59 | 59/74 | 15 | not computed |
| Hand error budget | 59/59 | 59/59 | 0 | not computed |
| Sloth | 0/59 | n/a | 0 | not computed |
| Pyrra | 0/59 | n/a | 0 | not computed |
| OpenSLO | 0/59 | n/a | 0 | not computed |

### Alibaba traces

10 graphs, 90 commitments, 49 infeasible.

| Method | Recall | Precision | False positives | Thresholds matched |
| --- | ---: | ---: | ---: | ---: |
| slacheck independent | 49/49 | 49/49 | 0 | 2034/2034 |
| slacheck v2 | 49/49 | 49/50 | 1 | not computed |
| Hand error budget | 49/49 | 49/49 | 0 | not computed |
| Sloth | 0/49 | n/a | 0 | not computed |
| Pyrra | 0/49 | n/a | 0 | not computed |
| OpenSLO | 0/49 | n/a | 0 | not computed |

## Joint repair

Infeasible commitments only. A repair moves one service to its exact threshold, or
any number of services to levels in 99%, 99.5%, 99.9%, 99.95%, 99.99%, 99.995%, 99.999%.
The solver minimises the summed increase in percentage points. The worksheet
splits the error budget evenly and rounds each short service up to a listed level.
Proven minimal: the dynamic programme applied, or the branch and bound finished
within 200000 evaluations. Otherwise the repair is the best found within
that limit, and the gap is (cost - lower bound) / cost, where no repair from the
menu costs less than the lower bound. Equal to
enumeration: solver cost equals the cheapest selection found by trying every one,
on the cases with at most 50000 selections.

| Dataset | Infeasible | Solver repairs | Proven minimal | Best found, largest gap | Equal to enumeration | Worksheet repairs that work | Solver cheaper | Solver dearer | Median worksheet cost / solver cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Synthetic | 34 | 34/34 | 31/34 | 3, gap up to 4.4% | 2/2 | 34/34 | 34/34 | 0/34 | 5.01 |
| Applications | 59 | 59/59 | 59/59 | 0 | 0/0 | 59/59 | 59/59 | 0/59 | 1.32 |
| Alibaba traces | 49 | 49/49 | 49/49 | 0 | 8/8 | 49/49 | 49/49 | 0/49 | 1.13 |

Solver repairs below the infeasible count mean no selection from the menu meets the
target. The cost ratio covers the cases where the worksheet repair works.

## Common cause

An API in front of two redundant databases at 99.9% each, both in one zone at 99.95%.
Target 99.95%. The service availabilities are the same in both rows.

| Model | Achievable | Verdict |
| --- | ---: | --- |
| Independent service states | 99.9899% | feasible |
| Shared zone | 99.9399% | infeasible |
| Enumeration of the 16 states | 99.9399% | infeasible |

Percentages are rounded down to four decimals; `extended.json` keeps every digit.
The shared-zone value and the enumeration differ by less than 1e-9 points.
