# The gateway's local web API

Everything here was worked out by watching the gateway's own web page and by
running a poller against one gateway for months (Insight Facility, firmware
1.18). Where something was not tested it says so.

The gateway serves HTTPS on port 443 with a self-signed certificate, so a
client has to turn certificate checking off or pin that certificate.

- [The three calls](#the-three-calls)
- [Logins: the part that bites](#logins-the-part-that-bites)
- [Reading](#reading)
- [Writing](#writing)
- [Finding variable names](#finding-variable-names)
- [Traps](#traps)

## The three calls

All three are `POST`. All three are sent with `Content-Type: application/json`
even though the body is plain `name=value` text. That is what the page does
and what the gateway expects.

### `POST /auth`

```
username=Admin&password=YOUR_PASSWORD&session=true
```

Answer:

```json
{"session": "a long random string"}
```

That string is the login. Send it on every later call in a header named
`authToken`:

```
authToken: a long random string
```

A full gateway answers 429 (see below). We did not record what a wrong
password answers; the client treats any answer without a `session` as a
failed login.

### `POST /vars`

```
name=/SYS/PV_TOTAL/P,/SYS/BATT1/V,[123456]/XW/LOAD/P
```

Names separated by commas, sent as they are (not URL-encoded). Answer:

```json
{
  "values": [
    {"name": "/SYS/PV_TOTAL/P", "value": 4310, "quality": "G"},
    {"name": "/SYS/BATT1/V", "value": 52660, "quality": "G"},
    {"name": "[123456]/XW/LOAD/P", "value": 612, "quality": "G"}
  ],
  "count": 3,
  "OTK": "64 hex characters",
  "responseTime": 1
}
```

### `POST /set`

```
[234567]/HVMPPT/CHG/CFG_ABS_V=56000
```

Answer:

```json
{"results": [{"name": "[234567]/HVMPPT/CHG/CFG_ABS_V", "result": 0}]}
```

`result: 0` means accepted. See [Writing](#writing).

## Logins: the part that bites

**The gateway has only a few login places, and a login is not freed when its
client goes away.** It stays until the gateway times it out. We do not know
the exact number of places or the exact timeout; we know that a dashboard that
logged in again after each restart and after each timed-out read filled the
gateway after a handful of restarts.

When the places are all taken, `/auth` answers:

```
HTTP 429  Maximum number of allowed users reached
```

and that goes for everyone, the gateway's own web page included. Nothing
clears it but waiting.

The rules that stopped it for us, and that `insight_local.py` follows:

1. **Log in once and keep the login.** Save it to a file only your user can
   read. Use it again on the next run.
2. **Share it.** Every process that only reads can use the same login.
3. **Replace a login only when the gateway says it is dead.** That means a
   401 or 403 on a plain read you know is fine. A timeout, a refused
   connection or a 500 is not proof: the login is very likely still good, and
   making another one costs a place.
4. **A 401 or 403 can also be about the request.** The gateway may refuse a
   name or a page while the login is fine. Before logging in again, try one
   cheap read (`/SYS/LOAD/P`). If that works, the login is alive and it is the
   request that is refused. Logging in again each time would eat every place.
5. **At most one login attempt a minute**, counted across all your
   processes. A loop that retries a failed login is how the gateway fills.
6. **On 429, stop and wait.** Do not retry in a loop.
7. **Give writers their own login.** See [Writing](#writing).

The page also has a `/logout` call. We have never used it to free a place and
do not know whether it does. If you test it, please open an issue.

In `insight_local.py` a login is named by `session=`:

```python
reader = Gateway(host, session="dashboard")   # shared by everything that reads
writer = Gateway(host, session="tools")       # its own login, for writes
```

Logins live in `~/.insight_local/<host>.<session>.token`, mode 600.

## Reading

- **A name the gateway does not know is left out of the answer.** No error,
  just fewer `values` than names asked for. Always look values up by name,
  never by position.
- **`quality` matters.** `"G"` is good. Anything else means the figure is not
  to be used: we have seen `"ID"` on a device that was on the bus but not yet
  set up, and `"I"` on a sensor that is not fitted. A bad-quality value is
  often `0`, which looks like a real reading. Treat it as unknown, not zero.
- **A device's variables need its instance in front**: `[123456]/XW/LOAD/P`.
  `/XW/LOAD/P` on its own returns nothing. The instance comes from the device
  list. See [VARIABLES.md](VARIABLES.md).
- **How many names in one request?** We send at most 40 and that has always
  worked. We have not looked for the real limit.
- **How often?** We read about 40 names every 12 seconds, all day, for weeks
  with no trouble. One request with many names is gentler than many requests.
- **Values are whole numbers in small units** (millivolts, milliamps, watts,
  watt-hours). See [VARIABLES.md](VARIABLES.md#units).

### The device list

Read the name `DEVLIST` like any other variable. Its value is a list:

```json
{
  "name": "XW",
  "instance": 123456,
  "isActive": "true",
  "isReady": "true",
  "busID": 2,
  "busAddr": 0,
  "attributes": {"opMode": "Operating", "warnings": "0", "alarms": "0", "interface": "xanbus"}
}
```

`name` is the kind of device (`XW`, `HVMPPT`, ...) and the first part of its
variable names. `instance` is the number for the brackets. Note that
`isActive` and its neighbours are the text `"true"` / `"false"`, not booleans.
`Gateway.devices()` also accepts the list as a JSON string inside the value.

## Writing

Read this whole part before you write anything.

**The one-time key.** Every answer from `/vars` and `/set` carries an `OTK`.
The page sends the newest one back on its next call in a header named `otk`,
and so do we. We have only ever written with the key present and have not
tested a write without it. Two things follow:

- A fresh process has no key yet. Do one read first, then the write.
  `Gateway.set()` does this for you.
- The key belongs to the login. If two programs use one login and both write,
  or one writes while the web page is open on the same login, they take each
  other's keys. Give anything that writes its own `session`.

**Accepted is not applied.** `result: 0` means the gateway took the value.
The device may still ignore it. Always read the variable back a few seconds
later.

**Some settings only take in Standby.** Changing an XW's device number
(`/XW/LPHD/CFG_DEVICE_INSTANCE`) answered `result: 0` and did nothing while
the inverter was running. It took when we put that unit in Standby first
(`/XW/DEV/CFG_OPMODE` = 2), wrote the setting, and put it back to Operating
(= 3). An inverter in Standby is not powering its loads. Know what is
connected to it before you try this.

**Some settings are locked.** The grid code settings stay read-only until the
grid code password has been written to `/SYS/GRIDCODE/PASSWORD` (the same
thing the page's password box does). The gateway forgets it again after a
while.

**Each setting has its limits beside it.** For a setting `CFG_X` the gateway
usually also has `CFG_X_MIN` and `CFG_X_MAX`. Read them and check your value
before you write.

**Stay away from the `/SCB/` names** unless you know exactly what one does.
That is the gateway itself: network settings, Wi-Fi, reboot
(`/SCB/LSYS/REBOOT`), factory reset (`/SCB/LSYS/FACTORYRESET`).

What we do for every change, and suggest you do:

1. `insight_local.py backup before.json`
2. Read the setting and its `_MIN` / `_MAX`.
3. Write one setting.
4. Read it back.
5. Keep a note of what was changed, from what, to what, and how to undo it.

## Finding variable names

The gateway's page loads a script, `/combox.js`, that contains every variable
name the page can show: about 6,700 on firmware 1.18, for every device type
the gateway supports, whether you own one or not. `Gateway.names()` fetches it
with your login and pulls the names out:

```
$ python3 insight_local.py names /HVMPPT/CHG/
/HVMPPT/CHG/CFG_ABS_V
/HVMPPT/CHG/CFG_ALGORITHM
/HVMPPT/CHG/CFG_FLOAT_TERM_V
/HVMPPT/CHG/CFG_FLOAT_V
...
```

The other way to learn what a page reads or what a button writes: open the
gateway's page in a browser, open the developer tools on the Network tab, and
watch the `/vars` and `/set` calls while you click.

## Traps

**`/SYS/LOAD/P` can lie.** `/SYS/...` names are totals the gateway works out
from the devices. When a fourth inverter was put on the Xanbus and not yet set
up (in `DEVLIST` with `isActive` false, its own figures quality `"ID"`),
`/SYS/LOAD/P` read a flat 0 W *with quality G*, and `/SYS/LOAD/ENERGY_DAY`
stopped counting, while every running inverter still reported its own load.
If the figure matters, add up each inverter's `[instance]/XW/LOAD/P` and keep
only the good ones. `examples/house_load.py` does this.

**The gateway's totals for a parallel stack can be wrong per unit.** With
several XWs, trust each unit's own figures over a system figure, and expect a
unit that is not operating to report quality other than `"G"`.

**Where generator power shows depends on the wiring.** A generator on the
inverters' AC2 input shows on `/SYS/GEN/P`. A generator brought in through an
external transfer switch onto AC1 shows only on `/SYS/GRID_IN/P`, because to
the inverter it is the grid.

**Signs.** `[instance]/XW/DC/P` and `/XW/DC/I` are positive into the battery
and negative out of it. `/SYS/LOAD/P` can read a few watts negative at no
load.

**The certificate.** Self-signed. `Gateway(verify_tls=False)` is the default.
Keep the gateway on a network you trust; the login travels on that
connection.

**Anyone with the login is the Admin.** The saved login file is as good as
the password until it runs out. Keep it private (the client writes it mode
600) and never put a proxy in front of the gateway that adds the login for
whoever asks, unless something else decides who may reach it.
