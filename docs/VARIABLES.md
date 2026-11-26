# Variables

## How they are named

```
[instance]/KIND/GROUP/NAME
```

| Part | Meaning | Example |
|---|---|---|
| `[instance]` | which device; from the device list. Left off for `/SYS/` and `/SCB/`. | `[123456]` |
| `KIND` | the device type, the same word as `name` in the device list | `XW`, `HVMPPT` |
| `GROUP` | a part of the device | `LOAD`, `CHG`, `DC`, `AC1_IN` |
| `NAME` | the figure. `CFG_` in front means a setting you can write. | `P`, `ENERGY_DAY`, `CFG_ABS_V` |

Two kinds have no instance:

- `/SYS/...` the whole system: totals the gateway works out from the devices.
- `/SCB/...` the gateway itself: network, Wi-Fi, cloud link, reboot. Passwords
  live here. Leave it alone unless you know the name.

And one name stands by itself: `DEVLIST`, the device list.

Device kinds the gateway has names for on firmware 1.18, from its page
script. We have only run `XW` (XW Pro) and `HVMPPT` (MPPT 100 600); the
device in each other row is our reading of the kind's name, not something we
tested:

| Kind | Device |
|---|---|
| `XW` | XW+ / XW Pro inverter/charger |
| `HVMPPT` | MPPT 80 600 / MPPT 100 600 charge controller |
| `MPPT` | MPPT 60 150 charge controller |
| `CSW` | Conext SW inverter/charger |
| `AGS` | automatic generator start |
| `BATTMON` | battery monitor |
| `SCP`, `SCP2` | system control panel |
| `BMS`, `SMBMS` | battery management systems |
| `GT`, `CL25` ... `CL60`, `CONEXT_RL`, `CONEXT_TL` | grid-tie inverters |
| `PM2XXX` ... `PM8000`, `IEM32XX`, `EM24`, `EM3500`, `WATTNODE`, `EZMETER` | power meters |
| `RSD` | rapid shutdown |

List the names for any of them with `insight_local.py names /KIND/`.

## Units

Read on a live system and checked against the page:

| Figure | Unit | Example | Means |
|---|---|---|---|
| power `P` | watts | `4310` | 4,310 W |
| DC voltage `V` | millivolts | `52660` | 52.66 V |
| AC voltage `V` | millivolts | `238380` | 238.38 V |
| current `I` | milliamps | `49050` | 49.05 A |
| frequency `F` | hundredths of a hertz | `5999` | 59.99 Hz |
| energy `ENERGY_*` | watt-hours | `6783` | 6.783 kWh |
| voltage settings `CFG_*_V` | millivolts | `56000` | 56.0 V |

Energy comes in `ENERGY_HOUR`, `_DAY`, `_WEEK`, `_MONTH`, `_YEAR` and
`_LIFETIME` for most groups.

Not every setting follows the table (times, percentages and choices have
their own scales). For a setting, compare what you read with what the page
shows before you trust a scale.

## Quality

Every value comes with a `quality`:

| Quality | Meaning |
|---|---|
| `G` | good |
| `ID` | seen on a device that is on the bus but not set up or not operating |
| `I` | seen on a sensor that is not fitted (an XW with no battery temperature sensor) |

Only `G` is a reading. The others often carry a `0` that is not real.

## The names we read every day

### System

| Name | What |
|---|---|
| `/SYS/PV_TOTAL/P` | solar power now, all charge controllers |
| `/SYS/PV_TOTAL/ENERGY_DAY` | solar energy today |
| `/SYS/PV_TOTAL/ENERGY_LIFETIME` | solar energy, all time |
| `/SYS/LOAD/P` | load now (see the warning in [API.md](API.md#traps)) |
| `/SYS/LOAD/ENERGY_DAY`, `/SYS/LOAD/ENERGY_LIFETIME` | load energy |
| `/SYS/BATT1/V`, `/SYS/BATT1/I`, `/SYS/BATT1/P` | battery bank 1 volts, amps, watts |
| `/SYS/BATT_CHG/ENERGY_LIFETIME` | energy into the battery, all time |
| `/SYS/BATT_INV/ENERGY_LIFETIME` | energy the inverters took from the battery, all time |
| `/SYS/GEN/P`, `/SYS/GEN/ENERGY_LIFETIME` | generator on AC2 |
| `/SYS/GRID_IN/P` | power in on AC1 (the grid, or a generator behind a transfer switch) |

### XW inverter/charger (`[instance]/XW/...`)

| Name | What |
|---|---|
| `LOAD/P`, `LOAD/V`, `LOAD/F` | output to the loads: watts, volts, frequency |
| `LOAD/ENERGY_DAY`, `LOAD/ENERGY_LIFETIME` | output energy |
| `DC/V`, `DC/I`, `DC/P` | battery side; positive is into the battery |
| `AC1_IN/P` | power in on AC1 |
| `AC2/P` | power in on AC2 |
| `INV/STS` | inverter state (codes below) |
| `CHG/STS` | charger state (codes below) |
| `INV/THROTTLED_STATUS` | not 0 = the unit is limiting its output |
| `FLT/ACTIVE`, `WRN/ACTIVE` | 1 = a fault / a warning is active |
| `DEV/CFG_OPMODE` | 2 = Standby, 3 = Operating (a setting: writing it switches the unit) |
| `LPHD/CFG_DEVICE_NAME` | the name given to the unit in Insight |
| `LPHD/CFG_DEVICE_INSTANCE` | the unit's device number |

### MPPT 80/100 600 charge controller (`[instance]/HVMPPT/...`)

| Name | What |
|---|---|
| `DC_IN/V`, `DC_IN/I`, `DC_IN/P` | the array |
| `DC_OUT/V`, `DC_OUT/I`, `DC_OUT/P` | into the battery |
| `DC_OUT/ENERGY_DAY` | harvested today |
| `CHG/STS` | charge stage (codes below) |
| `CHG/CFG_ABS_V`, `CHG/CFG_FLOAT_V`, `CHG/CFG_FLOAT_TERM_V` | charge voltages |
| `CHG/CFG_ALGORITHM` | which charge cycle the controller runs |
| `LPHD/CFG_DEVICE_NAME` | the name given to the unit in Insight |

## Status codes

These are the ones we have seen and matched to what the page showed. The
lists are not complete.

Charger state, `CHG/STS` (XW and HVMPPT):

| Code | State |
|---|---|
| 768 | not charging |
| 769 | bulk |
| 770 | absorption |
| 773 | float |
| 774 | no float |
| 777 | qualifying AC (XW) |
| 786 | absorption exit pending |

Inverter state, `XW/INV/STS`:

| Code | State |
|---|---|
| 1024 | inverting |
| 1025 | AC pass-through |
| 1028 | seen right after a unit was put in Standby |

The page turns codes into words from its own tables. If you need a code that
is not here, watch the page with the browser's developer tools open, or
compare the code with what the page shows for that unit at that moment.
