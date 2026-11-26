# insight-local

Read and write a Schneider Electric Insight gateway (InsightHome, InsightFacility,
Conext Gateway) from your own code, over the same local web API its own page uses.

No cloud account, no Modbus register map. One Python file, standard library only.

```python
from insight_local import Gateway, good

gw = Gateway("192.168.1.50", password="your gateway password")

print(gw.get("/SYS/PV_TOTAL/P"), "W of solar")
print(gw.get("/SYS/BATT1/V") / 1000, "V on the battery")

for d in gw.devices("XW"):                      # every XW inverter
    load = gw.read([gw.var(d["instance"], "/XW/LOAD/P")])
    print(d["instance"], load)
```

```
$ export INSIGHT_HOST=192.168.1.50 INSIGHT_PASS='...'
$ python3 insight_local.py read /SYS/PV_TOTAL/P /SYS/BATT1/V /SYS/LOAD/P
/SYS/PV_TOTAL/P  4310  [G]
/SYS/BATT1/V     52660  [G]
/SYS/LOAD/P      1840  [G]
$ python3 insight_local.py devices
$ python3 insight_local.py names /XW/CHG/        # every name the page knows for an XW's charger
$ python3 insight_local.py backup settings.json  # every setting of every device
```

## Why this exists

The gateway's web page shows everything the system knows: every inverter,
charge controller and battery monitor, live figures and every setting. It gets
all of it from three HTTP calls (`/auth`, `/vars`, `/set`). Schneider does not
document them. This repo does, and gives you a client that handles the one
thing that goes wrong for everyone who tries it: **logins**.

The gateway allows only a few logins at once and does not free one when a
client goes away. A script that logs in every time it runs fills the gateway
within minutes, and then nobody gets in, the web page included, until the old
logins run out (HTTP 429, "Maximum number of allowed users reached"). This
client logs in once, keeps the login in a private file, shares it between
every process on the machine, and makes a new one only when the gateway
itself says the old one is dead.

## What is in here

| | |
|---|---|
| [`insight_local.py`](insight_local.py) | the client and a command line tool |
| [`docs/API.md`](docs/API.md) | the HTTP calls, the login rules, how writes work, every trap we hit |
| [`docs/VARIABLES.md`](docs/VARIABLES.md) | how variables are named, units, status codes, the names we use daily |
| [`examples/`](examples) | a poller that writes CSV, and a house load that stays right |
| [`tests/`](tests) | tests against a stand-in gateway; nothing in them touches real hardware |

## Install

Copy `insight_local.py` next to your script, or:

```
pip install .
```

Python 3.8 or newer. No other packages.

## Settings

| Environment | Meaning |
|---|---|
| `INSIGHT_HOST` | the gateway's address on your LAN |
| `INSIGHT_USER` | account name, default `Admin` |
| `INSIGHT_PASS` | its password. Only used when a login has to be made. |
| `INSIGHT_STATE_DIR` | where logins are kept, default `~/.insight_local` (private to your user) |

Do not put the password on the command line. Use the environment or
`--password-file`.

## Writing settings

`gw.set(name, value)` and `insight_local.py set NAME VALUE --yes` write a
setting the way the page's Apply button does. Without `--yes` the command
only shows the current value.

This is real power equipment. A wrong charger voltage can ruin a battery
bank; a wrong grid setting can be unsafe and against your interconnection
agreement. Read [docs/API.md](docs/API.md#writing) first, take a `backup`,
change one thing at a time, and read the value back. An answer of
`result: 0` means the gateway accepted the write, not that the device applied
it.

## What it was tested on

One system: an Insight Facility gateway (part 865-0335) on firmware 1.18 with
four XW Pro inverters and nine MPPT 100 600 charge controllers on Xanbus, read
every 12 seconds for weeks. Reads, the device list, the name list and
backups in this repo were run against it. Writes were made with the same
calls from an earlier version of this code. Other gateways and firmware may
differ; if yours does, an issue with what you saw helps the next person.

## Not official

This is not a Schneider Electric product and is not supported by them. The
API is undocumented and a firmware update can change it. You use it at your
own risk. See [LICENSE](LICENSE).
