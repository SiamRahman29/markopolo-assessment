"""Finds the double refunds in the incident log, so the figures in docs/postmortem.md can be checked.

An order was paid twice if the worker sent its refund more than once. The provider completes a request even when
its answer comes too late for us (data/incident/report.txt), so a timed-out request counts as paid.

Run: python scripts/incident.py
"""
from collections import defaultdict
from pathlib import Path

LOG = Path(__file__).parent.parent / "data/incident/worker.log"


def main():
    requests, timed_out = defaultdict(list), set()
    for line in LOG.read_text().splitlines():
        at, worker, event, *rest = line.split()
        fields = dict(part.split("=", 1) for part in rest)
        if event == "payment.request":
            requests[fields["order"]].append((at[11:19], worker, int(fields["amount"])))
        elif event == "payment.error":
            timed_out.add(fields["order"])

    totals = defaultdict(lambda: [0, 0])
    print(f"{'order':10}{'cause':17}{'extra BDT':>9}  payments sent")
    for order, sent in sorted(requests.items()):
        if len(sent) == 1:
            continue
        cause = "retry on timeout" if order in timed_out else "second worker"
        extra = sum(amount for _, _, amount in sent[1:])
        totals[cause][0] += 1
        totals[cause][1] += extra
        print(f"{order:10}{cause:17}{extra:9,}  " + ", ".join(f"{at} {worker}" for at, worker, _ in sent))
    print()
    for cause, (orders, extra) in totals.items():
        print(f"{cause}: {orders} orders, BDT {extra:,}")
    print(f"total: {sum(t[0] for t in totals.values())} of {len(requests)} orders, "
          f"BDT {sum(t[1] for t in totals.values()):,} paid in error")


if __name__ == "__main__":
    main()
