# Failure scenarios

Each scenario is defined by one `.env` file in this directory and run through one Makefile target.

| Scenario | Failure settings | Expected outcome |
| --- | --- | --- |
| healthy | error rate 0, latency 0, no target | promote |
| error-spike | error rate 0.5, latency 0, no target | abort |
| latency-regression | error rate 0, latency 1000 ms, no target | abort |
| single-failing-endpoint | error rate 1.0, latency 0, target `POST /shipments` | pause |
| borderline | 0.10 error rate | pause |

Run a scenario with:

```bash
make scenario-healthy
make scenario-error-spike
make scenario-latency-regression
make scenario-single-failing-endpoint
make scenario-borderline
