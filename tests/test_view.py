"""The Lovelace tab: every template is rendered by the real template engine of Home Assistant.

The sensors come from the real integration (fake server), so the tab is tested the way it
will really be used: entities are found through the device, not by a fixed name.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import tinycss2
import yaml
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from homeassistant.helpers.template import Template

from .conftest import GARAGE, MAIN
from .test_ignitis import start

pytestmark = pytest.mark.usefixtures("recorder_mock", "enable_custom_integrations")

MAKE_VIEW = Path(__file__).resolve().parents[1] / "dashboard" / "make_view.py"
_spec = importlib.util.spec_from_file_location("make_view", MAKE_VIEW)
make_view = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_view)


def load_view():
    """The tab as a user gets it: made by make_view.py for the two test objects."""
    return yaml.safe_load(make_view.build_view([str(MAIN), str(GARAGE)]))


def walk(node, path=""):
    """Yield (path, text) for every string in the view that holds a template."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from walk(value, f"{path}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, f"{path}[{index}]")
    elif isinstance(node, str) and ("{%" in node or "{{" in node):
        yield path, node


def object_cards(view, uoid):
    """The cards of the section that belongs to one metering object."""
    for section in view["sections"]:
        if f"'{uoid}'" in yaml.safe_dump(section):
            return section["cards"]
    raise AssertionError(f"no section for {uoid}")


async def render(hass, text):
    return Template(text, hass).async_render(parse_result=False).strip()


def card_with_icon(cards, icon):
    found = [c for c in cards if c.get("icon") == icon]
    assert len(found) == 1, (icon, len(found))
    return found[0]


def test_file_is_a_single_view():
    view = load_view()
    assert view["type"] == "sections"
    assert "views" not in view  # only one tab, not a whole dashboard
    assert len(view["sections"]) == 3


async def test_every_template_renders_and_css_is_valid(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc, options={"day_price": 0.2, "night_price": 0.1})
    count = 0
    for path, text in walk(load_view()):
        result = await render(hass, text)
        count += 1
        assert "Error" not in result and "TemplateError" not in result, (path, result)
        if path.endswith("/style"):
            rules = tinycss2.parse_stylesheet(result, skip_comments=True, skip_whitespace=True)
            bad = [r for r in rules if r.type == "error"]
            assert not bad, (path, bad[:1])
    # 1 in the header + per object: 2 (name) + 4 (big card) + 4 x 2 (yesterday, month, day, night)
    # + 2 x 2 (the two money cards) = 18, for two objects
    assert count == 1 + 2 * 18


async def test_money_cards_with_prices(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc, options={"day_price": 0.2, "night_price": 0.1})
    view = load_view()
    for uoid, yesterday, month in ((MAIN, "4.00 €", "94.50 €"), (GARAGE, "0.40 €", "9.45 €")):
        cards = object_cards(view, uoid)
        cy = card_with_icon(cards, "mdi:currency-eur")
        cm = card_with_icon(cards, "mdi:cash-multiple")
        assert await render(hass, cy["primary"]) == yesterday
        assert await render(hass, cy["secondary"]) == "Cost yesterday"
        assert await render(hass, cm["primary"]) == month
        assert await render(hass, cm["secondary"]) == "Cost this month · through 27.11"
        assert cy["grid_options"]["columns"] == cm["grid_options"]["columns"] == 6


async def test_money_cards_without_prices_say_what_to_do(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc)
    cards = object_cards(load_view(), MAIN)
    for icon in ("mdi:currency-eur", "mdi:cash-multiple"):
        card = card_with_icon(cards, icon)
        assert await render(hass, card["primary"]) == "—"
        assert await render(hass, card["secondary"]) == "Set both prices in Configure"


async def test_old_cards_still_show_the_same_numbers(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc, options={"day_price": 0.2, "night_price": 0.1})
    cards = object_cards(load_view(), MAIN)
    assert await render(hass, card_with_icon(cards, "mdi:white-balance-sunny")["primary"]) == "309.00 kWh"
    assert await render(hass, card_with_icon(cards, "mdi:weather-night")["primary"]) == "327.00 kWh"
    assert await render(hass, card_with_icon(cards, "mdi:calendar-month")["primary"]) == "636.00 kWh"
    yesterday = card_with_icon(cards, "mdi:history")
    assert await render(hass, yesterday["primary"]) == "24.00 kWh"
    assert await render(hass, yesterday["secondary"]) == "Day 16.00 · Night 8.00"
    assert await render(hass, card_with_icon(cards, "mdi:lightning-bolt")["primary"]) == "12.00 kWh"


async def test_title_card_names_each_object(hass, entry, server, freezer, now_utc):
    await start(hass, entry, freezer, now_utc)
    view = load_view()
    titles = []
    for section in view["sections"][1:]:
        card = section["cards"][0]
        titles.append(await render(hass, card["title"]))
    assert titles == ["Main house", "Garage"] or sorted(titles) == ["Garage", "Main house"]
