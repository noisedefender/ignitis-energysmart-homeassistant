# Ignitis EnergySmart for Home Assistant

[Русская версия](README.ru.md)

An **unofficial** custom integration that brings your electricity consumption from the
**Ignitis EnergySmart** app (Lithuania) into Home Assistant: sensors, statistics for the
Energy dashboard, day/night (two-zone meter) split, money, and a ready-made dashboard tab.

> **Not affiliated with Ignitis.** This project is not made, endorsed or supported by AB Ignitis
> grupė or any of its companies. It uses the same undocumented server API as the official mobile app.
> That API can change or stop working at any time, and you use this integration at your own risk.
> It is read-only: it signs in and reads consumption data, nothing else.

## Features

- One device per metering object of your account, with sensors for consumption **yesterday**,
  **today**, **this month** and the **last hour**, and the time up to which data is available.
- **Two-zone meters:** consumption is split into **day** and **night** (yesterday and this month).
  Weekends and public holidays count as night, both can be changed in the options.
- **Money:** enter the price of a kWh for day and night and get **cost yesterday** and
  **cost this month**.
- **Statistics for the Energy dashboard:** hourly history (total, day, night, and energy given back
  to the grid if you have solar panels).
- **Dashboard tab** (Mushroom cards with a glow that follows your load) with a generator for any
  number of metering objects.
- Signs in again by itself when the token expires; asks for a new password if the saved one stops working.
- Polls the server once an hour. No cloud service of ours, no telemetry.

## Requirements

- Home Assistant **2025.11 or newer** (developed and tested on 2026.10).
- An EnergySmart account that you can sign in to with **e-mail and password**.
  Accounts that only use Smart-ID / Ignitis ID are not supported.
- Nothing limits this integration to one country in the store: if you have an EnergySmart
  account, you can add it.
- Tested with a residential account with two metering objects and a two-zone meter.
  Other setups should work but have not been tried. Please open an issue if something is different.

## Installation

### With HACS (recommended)

1. HACS -> three dots (top right) -> **Custom repositories**.
2. Repository: `https://github.com/noisedefender/ignitis-energysmart-homeassistant`, type: **Integration** -> **Add**.
3. Find **Ignitis EnergySmart** in HACS -> **Download**.
4. Restart Home Assistant (Settings -> System -> power button -> Restart Home Assistant).

### Manually

1. Download this repository and copy the folder `custom_components/ignitis_energysmart`
   into `/config/custom_components/` of your Home Assistant (create `custom_components` if it does not exist).
2. Restart Home Assistant.

## Setup

1. Settings -> Devices & services -> **Add integration** -> **Ignitis EnergySmart**.
2. Enter the e-mail and password of your EnergySmart account.
3. Wait one or two minutes. On the first start the integration reads the whole current month
   (one request per day and object), then it asks the server once an hour and only re-reads the last 3 days.

### Options (the Configure button)

Settings -> Devices & services -> Ignitis EnergySmart -> **Configure**.

| Option | What it does |
| --- | --- |
| Public holidays count as night | On by default. List of holidays: see [Day and night](#day-and-night-two-zone-meters). |
| Extra night days | Optional extra dates billed as night, like `2027-03-29, 2028-04-17`. |
| Day price (EUR per kWh) | Optional. Full price of one kWh in the day zone, with VAT. Example `0.1850`. |
| Night price (EUR per kWh) | Optional. Same for the night zone. Both prices are needed to see money. |

Saving the options reloads the integration by itself. Prices from 0 to 10 are accepted
(this protects you from typing cents instead of euros).

## What you get

Every metering object becomes a device with these sensors:

| Sensor | Unit | Notes |
| --- | --- | --- |
| Consumption yesterday | kWh | The freshest complete day. |
| Consumption today | kWh | Hours that are already over and published by Ignitis. |
| Consumption this month | kWh | Attributes `days_counted` and `through` (last day included). |
| Day tariff yesterday / Night tariff yesterday | kWh | |
| Day tariff this month / Night tariff this month | kWh | |
| Cost yesterday / Cost this month | EUR | Only when both prices are set, otherwise `unknown`. |
| Consumption last hour | kWh | Attribute `hour_start`. |
| Data available until | timestamp | Diagnostic. |

Ignitis publishes meter data **with a delay** (often several hours, sometimes about a day), so "today"
can be empty or partial. "Yesterday" is what to rely on.

### Day and night (two-zone meters)

Ignitis does not tell which kWh were billed in which zone, so the integration splits the hours itself,
using the two-zone schedule of the Lithuanian network operator ESO:

- **Day:** Monday to Friday 07:00-23:00 **winter time** all year round
  (in summer this is 08:00-24:00 on the clock).
- **Night:** everything else, including all of Saturday and Sunday.
- **Public holidays** count as night (switchable): 1 Jan, 16 Feb, 11 Mar, 1 May, 24 Jun, 6 Jul,
  15 Aug, 1 Nov, 24, 25 and 26 Dec. Easter Monday and 2 Nov are *not* in the list;
  add them under "Extra night days" if your meter treats them as night.

> The rules and the holiday list match the author's meter. **Compare the monthly day/night totals
> with your bill or the Ignitis app once** and adjust the options if they differ.

### Money

`cost = day kWh x day price + night kWh x night price`

- Prices are saved in the integration options, so the cost sensors can be used anywhere
  (dashboard, Energy dashboard, automations).
- Use the **full price per kWh with VAT**. If your bill lists the price in several lines (energy,
  distribution, fees), add them up.
- Fixed monthly fees are **not** included, so the total is a bit lower than the bill.
- The whole month is calculated with the prices set **now** (price history is not kept).

### Energy dashboard

Statistics are written for every object (the number is the object id):

| Statistic id | Meaning |
| --- | --- |
| `ignitis_energysmart:consumption_<id>` | Total consumption |
| `ignitis_energysmart:consumption_day_<id>` | Day zone only |
| `ignitis_energysmart:consumption_night_<id>` | Night zone only |
| `ignitis_energysmart:return_<id>` | Energy given to the grid (only if there is any) |

Settings -> Dashboards -> Energy -> Electricity grid -> **Add consumption**.
Either pick the total, **or** pick *day* and *night* as two separate sources (each with its own
**Use a static price**). Do not add the total together with day and night, or everything is counted twice.

## Dashboard tab

A ready-made tab with a glowing "Today" card (green / orange / red depending on the last hour compared
to yesterday's average), yesterday, this month, day, night, cost and two graphs (per day for 14 days,
per hour for 2 days). Every metering object gets its own section.

**Needs** (install from HACS -> Frontend): [Mushroom](https://github.com/piitaya/lovelace-mushroom)
and [card-mod](https://github.com/thomasloven/lovelace-card-mod).

1. **Find your object id(s).** Any of these works:
   - Developer tools -> **Statistics**: look for `ignitis_energysmart:consumption_123456`,
     the number is the object id. If you have several objects, the statistic name
     (`Ignitis <object name> consumption`) tells which is which.
   - Run `python tools/ignitis_check.py`: it prints `object id ...` next to the object name.
2. **Build the tab.** Open a terminal in the `dashboard` folder and run
   `python make_view.py 123456 789012 -o my_view.yaml` (your ids; one id per object).
   It never overwrites an existing file. Without Python: copy `ignitis_view.template.yaml`,
   replace `__OBJECT_ID__` everywhere with your id (Find & Replace in any text editor), and for a second
   object copy the whole block between the two `OBJECT SECTION` comment lines.
3. **Create a new, empty tab** in your dashboard (edit mode -> the `+` next to the tab names).
4. Open that new tab -> **Edit view** -> three dots -> **Edit in YAML** -> select all (Ctrl+A) ->
   paste the content of `my_view.yaml` -> **Save**.
   Pasting **replaces everything that is in the tab you are editing**, so never do it in a tab you want to keep.

The cards find the sensors through the device of each object, not by a fixed name. If you rename
entities to something that no longer contains the original names (for example `consumption_this_month`),
the cards show "—".

## Troubleshooting

- **"Wrong e-mail or password"**: check that you can sign in to the EnergySmart app with the same
  e-mail and password. Accounts that sign in only with Smart-ID are not supported.
- **Everything shows `unknown` right after the start**: wait 1-2 minutes, the first run reads the whole month.
- **Cost shows `unknown` or "—"**: set **both** prices in Configure.
- **No data for today**: normal, see the delay above. Look at the *Data available until* sensor.
- **"Request Rejected" in the log**: the server's security filter refused a request. The integration tries
  again in an hour. If it never goes away, open an issue.
- **HTTP 429 in the log**: the server limited how often you may ask. The integration waits for the next
  poll and does not ask for a new password.
- **HTTP 403 in the log**: retried with a new token. If Home Assistant then asks you to sign in again,
  the saved password really stopped working.
- Something else: run `python tools/ignitis_check.py` (read only, it hides your name, address,
  e-mail and password) and attach the `ignitis_report_*.txt` file to an issue, together with the lines
  containing `ignitis` from Settings -> System -> Logs.
  Debug log: add to `configuration.yaml`
  `logger: logs: custom_components.ignitis_energysmart: debug`.

## How it works

- Sign in with `POST users/login`, then every request carries the token in the `X-API-Key` header.
- Metering objects come from `users/data`, hourly consumption from
  `v2/objects/usage/<id>/day?interval=hour`, one request per day.
- Hourly values are written as external statistics (so the history is correct even if Ignitis
  corrects old values: the last 3 days are rewritten on every update).
- Details: [docs/API.md](docs/API.md).

Your password is stored in Home Assistant's config entry storage (as with most integrations)
and sent only to `energy-smart-api.ignitis.lt`.

## Development

```
pip install -r requirements_test.txt
pytest
```

The tests (59) run the real integration inside a test Home Assistant against a fake Ignitis server,
render every template of the dashboard tab with Home Assistant's own template engine, and check the
tab generator. Python 3.14 is needed for Home Assistant 2026.10.

```
custom_components/ignitis_energysmart/   the integration
dashboard/                               dashboard tab template and generator
docs/API.md                              notes about the server API
tools/ignitis_check.py                   read-only check of your account
tests/                                   automated tests
```

Pull requests and issues are welcome. A day/night rule or holiday list that differs from yours
is a good reason to open an issue.

## License

MIT, see [LICENSE](LICENSE).
