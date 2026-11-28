# Notes about the Ignitis EnergySmart server API

The API is **undocumented**. These notes come from analysing the EnergySmart mobile app
(package `lt.ignitis.smartapp`) and from live tests with a real account. It can change without notice.
Only what the integration uses is described here.

Base URL: `https://energy-smart-api.ignitis.lt/api`

## Sign in

`POST users/login`, form fields `email` and `password`
-> `{ "token": "...", "user": {...}, "unread_messages_count": 0, ... }`

Every following request carries the header `X-API-Key: <token>`. Treat the token like a password.
The integration signs in again when the server answers 401/403 or returns an empty object list.

Accounts that sign in only through Smart-ID / Ignitis ID use a different flow (`users/external/login`
with a ticket from the web sign-in page). It is **not** implemented.

## Metering objects

`GET users/data` -> profile plus `objects[]`. Fields of an object that matter:

| Field | Meaning |
| --- | --- |
| `uoid` | Id used in the data requests below (used by the integration as the object id). |
| `id` | Another id; the data requests were tested with `uoid`. |
| `name`, `address` | Names given by the user / address. |
| `object` | Details (`number`, `type`, `accountingType`, `supplierType`, ...). |

## Consumption

`GET v2/objects/usage/{uoid}/day?dateFrom=YYYY-MM-DD&dateTo=YYYY-MM-DD&interval=hour`

(`interval=quarter` gives 15-minute points; `week`, `month`, `year` exist as periods; the integration uses
`day` with `hour`, one request per day.)

Answer: `{ "summary": {...}, "data": [ ... ], ... }`. One point of `data`:

| Field | Meaning |
| --- | --- |
| `startTime` | Start of the hour, **local Lithuanian time without a time zone** (`2026-11-25 00:00:00`). |
| `consumed` | kWh taken from the grid in this hour. |
| `supplied` | kWh given back to the grid (solar panels). |
| `consumed_types`, `supplied_types` | Data quality (for example `"EST"` = estimated), **not** a tariff zone. Empty when there is no data yet. |
| `price` | Some price (in a test: 24.39874, the same for two different objects). Probably a market price; unit not verified; not used. |
| `stats`, `others`, `consumed_co2`, ... | Not used. |

Facts checked against a real account:

- The sum of `consumed` over the 24 points of a day matches `last_usage` of the summary (kWh).
- A day that has just started may list all 24 hours, with zeros and empty `*_types` for hours without
  data yet. The integration skips such hours.
- When clocks go back (October), the same local hour appears twice in a row; the integration tells them apart.
- Data is published with a delay (hours, sometimes about a day).

## Summary (not used by the integration)

`GET v2/objects/summary/{uoid}` -> `date`, `avg_usage`, `min_usage`, `max_usage`, `current_usage`,
`last_usage`, `last_hour`, `data_updated_at`, `data_status`, ...

## Errors

- A web firewall page containing the text `Request Rejected` can be returned instead of JSON.
  The integration treats it as a temporary problem.
- 429: rate limit. Temporary — the integration waits for the next poll and does not ask for a password.
- 401: the token is not accepted, so the integration signs in again.
- 403: treated as temporary (firewall or a short refusal) and retried with a new token. A 403 that
  comes right after a new sign-in means the key itself is refused, which opens the reauth step.
- 5xx: server problem, retried later.

## Day and night

The server does not report tariff zones. The integration computes them, see the README
("Day and night"). The schedule follows the two-zone tariff of the network operator ESO.
