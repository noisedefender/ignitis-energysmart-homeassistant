#!/usr/bin/env python3
"""Checks that the Ignitis EnergySmart server answers for your account.

READ ONLY: the script signs in to your account and looks at what the server returns.
It changes and deletes nothing. The password and the token are never saved.
The result (without names, addresses and e-mail) is written to a NEW file ignitis_report_*.txt
that you can attach to a bug report.

    python ignitis_check.py
Needs only Python 3.9 or newer (no extra packages).
"""
import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

BASE = os.environ.get("IGNITIS_BASE", "https://energy-smart-api.ignitis.lt/api")
USER_AGENT = "HomeAssistant-Ignitis-check/0.4"

# These values are not personal (time and amount of energy), they are shown as they are.
TIME_KEYS = {"group", "startTime", "date", "current_date", "last_date",
             "data_updated_at", "current_hour", "last_hour"}
NUM_KEYS = {"consumed", "supplied", "price", "current_usage", "last_usage",
            "avg_usage", "min_usage", "max_usage", "avg", "min", "max"}

REPORT = []
SECRETS = []


def clean(text):
    text = str(text)
    for secret in SECRETS:
        if secret:
            text = text.replace(secret, "<hidden>")
    return text


def say(text=""):
    text = clean(text)
    print(text)
    REPORT.append(text)


def call(path, token=None, form=None, query=None):
    """One request to the server. Returns (status code, data)."""
    url = BASE.rstrip("/") + "/" + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    body = urllib.parse.urlencode(form).encode("utf-8") if form is not None else None
    req = urllib.request.Request(url, data=body, method="POST" if form is not None else "GET")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", USER_AGENT)
    if token:
        req.add_header("X-API-Key", token)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw)
            except ValueError:
                return resp.status, raw[:200]
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", "replace")[:200]
    except urllib.error.URLError as err:
        return 0, str(err.reason)


def shape(value, key=None):
    """Shows the 'shape' of an answer: which fields exist, without personal values."""
    if isinstance(value, dict):
        return {k: shape(v, k) for k, v in value.items()}
    if isinstance(value, list):
        head = ["list of %d" % len(value)]
        return head + [shape(value[0])] if value else head
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value if key in NUM_KEYS else "number"
    return value if key in TIME_KEYS else "text"


def show_shape(title, value):
    say(title)
    say(json.dumps(shape(value), ensure_ascii=False, indent=1))


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def check_object(number, obj):
    ids = []
    for name in ("uoid", "id"):
        if obj.get(name) is not None and obj.get(name) not in ids:
            ids.append(obj.get(name))
    say("")
    say("=== Object %d: trying the ids %s ===" % (number, ids))
    say("(the integration uses the first one, 'uoid')")

    work_id = None
    for oid in ids:
        code, summary = call("v2/objects/summary/%s" % oid, TOKEN)
        say("Summary (id %s): status %s" % (oid, code))
        if code == 200 and isinstance(summary, dict):
            work_id = oid
            show_shape("Shape of the summary:", summary)
            break
        say("   answer: " + str(summary)[:120])
    if work_id is None:
        say("None of the ids worked for the summary.")
        return

    day = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    for interval in ("hour", "quarter"):
        code, usage = call("v2/objects/usage/%s/day" % work_id, TOKEN,
                           query={"dateFrom": day, "dateTo": day, "interval": interval})
        say("Consumption for yesterday, step '%s': status %s" % (interval, code))
        if code != 200 or not isinstance(usage, dict):
            say("   answer: " + str(usage)[:120])
            continue
        items = usage.get("data") if isinstance(usage.get("data"), list) else []
        say("   data points: %d" % len(items))
        if items:
            total = sum(to_float(i.get("consumed")) for i in items if isinstance(i, dict))
            say("   sum of 'consumed' for the day: %.3f" % total)
            sample = {k: v for k, v in usage.items() if k != "data"}
            sample["data"] = items[:1]
            show_shape("Shape of the answer (the first point is shown in full):", sample)
            say("   first points: " + json.dumps(
                [{k: i.get(k) for k in ("group", "consumed", "supplied")} for i in items[:3]],
                ensure_ascii=False))
            return
    say("No data for yesterday with any step (this happens: the data arrives with a delay).")


def main():
    global TOKEN
    say("Check of the Ignitis EnergySmart server (read only)")
    email = os.environ.get("IGNITIS_EMAIL") or input("E-mail of the EnergySmart account: ").strip()
    password = os.environ.get("IGNITIS_PASSWORD") or getpass.getpass(
        "Password (nothing is shown while you type, this is normal): ")
    SECRETS.extend([email, password])

    code, data = call("users/login", form={"email": email, "password": password})
    if code != 200 or not isinstance(data, dict) or not data.get("token"):
        say("1. Sign in: FAILED (status %s): %s" % (code, str(data)[:150]))
        say("If you sign in to the app only with Smart-ID / Ignitis ID and not with a password, "
            "this is expected: the integration supports the password login only.")
        return
    TOKEN = data["token"]
    SECRETS.append(TOKEN)
    say("1. Sign in: OK. The answer has the fields: " + ", ".join(sorted(data.keys())))

    code, user = call("users/data", TOKEN)
    if code != 200 or not isinstance(user, dict):
        say("2. User data: status %s: %s" % (code, str(user)[:150]))
        return
    objects = [o for o in (user.get("objects") or []) if isinstance(o, dict)]
    say("2. User data: OK, metering objects: %d" % len(objects))
    show_shape("Shape of the user data:", user)
    for n, obj in enumerate(objects, 1):  # names and addresses only on the screen, not in the file
        inner = obj.get("object") if isinstance(obj.get("object"), dict) else {}
        print("   [%d] object id %s | %s | %s" % (
            n, obj.get("uoid") or obj.get("id"), obj.get("name") or inner.get("name"),
            obj.get("address") or inner.get("address")))

    for n, obj in enumerate(objects[:3], 1):
        check_object(n, obj)


TOKEN = None

if __name__ == "__main__":
    try:
        main()
    finally:
        name = "ignitis_report_%s.txt" % datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            with open(name, "x", encoding="utf-8") as fh:
                fh.write("\n".join(REPORT) + "\n")
            print("\nDone. The result without personal data is saved to the file: " + name)
        except OSError as err:
            print("\nCould not save the file: %s" % err)
        if sys.stdin.isatty() and not os.environ.get("IGNITIS_EMAIL"):
            input("Press Enter to close...")
