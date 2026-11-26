#!/usr/bin/env python3
"""The house load, added up from each inverter instead of taken from /SYS/LOAD/P.

/SYS/LOAD/P is the gateway's own total and it read a flat 0 W (marked good)
on our system while an extra inverter sat on the bus not yet set up. Each
running inverter's own figure stayed right. See docs/API.md, "Traps".

    INSIGHT_HOST=192.168.1.50 INSIGHT_PASS=... python3 examples/house_load.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from insight_local import Gateway, good


def house_load_w(gw):
    """Watts, or None when no inverter gave a good figure."""
    names = [gw.var(d["instance"], "/XW/LOAD/P") for d in gw.devices("XW")]
    vals = gw.read(names)
    figures = [w for w in (good(vals.get(n)) for n in names) if w is not None]
    return int(round(sum(figures))) if figures else None


if __name__ == "__main__":
    gw = Gateway(session="poller")
    print("each inverter added up:", house_load_w(gw), "W")
    print("the gateway's total:   ", gw.get("/SYS/LOAD/P"), "W")
