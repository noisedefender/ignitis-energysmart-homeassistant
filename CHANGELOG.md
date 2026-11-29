# Changelog

## 0.4.2
- The `Europe/Vilnius` time zone is no longer read from disk while the integration is being set
  up: it is resolved with `dt_util.async_get_time_zone` during the first refresh, so the event
  loop is not stalled (until then the coordinator uses the Home Assistant default zone).

## 0.4.1
- HTTP 429 (rate limit) is a temporary problem now: the integration waits for the next poll
  instead of asking for a new password.
- HTTP 403 is retried with a fresh sign-in; only a 403 right after a new sign-in means the key
  really is refused, and that opens the reauth step.
- `hacs.json` no longer restricts the integration to one country (`country` removed), so it is
  offered to everyone in the HACS store.

## 0.4.0
- Prices: new options "Day price" and "Night price" (EUR per kWh, 0 to 10).
- New sensors "Cost yesterday" and "Cost this month" (shown when both prices are set).
- Dashboard tab: two new cards with the cost; the tab is now built from a template for any number
  of objects (`dashboard/make_view.py`).
- Integration icon (the meter mark, the same as in the WAVIoT integration) and Russian text for
  the config flow and the options; the manifest now lists the codeowner, the issue tracker and
  the `energy.meters_monitoring` category.
- `hacs.json` marks the integration as Lithuania-only (`country: LT`), and the CI validation no
  longer ignores the brand images.

## 0.3.0
- Two-zone meters: consumption split into day and night (yesterday and this month),
  weekends and public holidays count as night, option for extra night dates.
- Statistics for the Energy dashboard for day and night separately.

## 0.2.0
- Sensor "Consumption this month".
- The first run reads the whole current month, later runs re-read the last 3 days.

## 0.1.0
- First version: consumption yesterday / today / last hour, "Data available until",
  hourly statistics for the Energy dashboard.
