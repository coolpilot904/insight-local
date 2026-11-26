#!/usr/bin/env python3
"""Log solar, load and battery to a CSV file once a minute.

    INSIGHT_HOST=192.168.1.50 INSIGHT_PASS=... python3 examples/poll_csv.py solar.csv

One request a minute on one shared login. A reading the gateway does not mark
good is written as an empty cell, never as 0.
"""
import csv
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from insight_local import Gateway, InsightError, SessionsFull, good

NAMES = ["/SYS/PV_TOTAL/P", "/SYS/LOAD/P", "/SYS/BATT1/V", "/SYS/BATT1/I", "/SYS/GEN/P"]


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "solar.csv"
    gw = Gateway(session="poller")
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        out = csv.writer(f)
        if new:
            out.writerow(["time", "pv_w", "load_w", "batt_v", "batt_a", "gen_w"])
        while True:
            try:
                vals = gw.read(NAMES)
                row = [good(vals.get(n)) for n in NAMES]
                if row[2] is not None:
                    row[2] = round(row[2] / 1000.0, 2)      # mV -> V
                if row[3] is not None:
                    row[3] = round(row[3] / 1000.0, 2)      # mA -> A
                out.writerow([time.strftime("%Y-%m-%d %H:%M:%S")] + ["" if v is None else v for v in row])
                f.flush()
            except SessionsFull:
                time.sleep(300)                             # every login place is taken: wait it out
            except (InsightError, OSError) as e:
                print(time.strftime("%H:%M:%S"), e, file=sys.stderr)
            time.sleep(60)


if __name__ == "__main__":
    main()
