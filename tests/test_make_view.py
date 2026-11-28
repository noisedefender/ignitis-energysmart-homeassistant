"""make_view.py: builds the tab for any number of objects and never overwrites a file by accident."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

SPEC = importlib.util.spec_from_file_location(
    "make_view", Path(__file__).resolve().parents[1] / "dashboard" / "make_view.py"
)
make_view = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(make_view)


def test_one_section_per_object_and_no_placeholder_left():
    text = make_view.build_view(["111", "222", "333"])
    view = yaml.safe_load(text)
    assert view["type"] == "sections"
    assert len(view["sections"]) == 1 + 3  # header + three objects
    assert "__OBJECT_ID__" not in text
    for object_id in ("111", "222", "333"):
        assert f"ignitis_energysmart:consumption_day_{object_id}" in text
        assert text.count(f"('ignitis_energysmart', '{object_id}')") > 10
    assert "OBJECT SECTION" not in text  # the markers are only for the script


def test_the_template_itself_is_valid_yaml_with_one_object():
    template = make_view.TEMPLATE.read_text(encoding="utf-8")
    assert len(yaml.safe_load(template)["sections"]) == 2
    assert template.count("{%") > 100


@pytest.mark.parametrize("bad", [[], ["abc"], ["12 34"], ["1", "1"], ["123456789012345"], [""]])
def test_bad_ids_are_refused(bad):
    with pytest.raises(ValueError):
        make_view.build_view(bad)


def test_damaged_template_is_refused():
    with pytest.raises(ValueError):
        make_view.build_view(["1"], template="title: x\nsections: []\n")


def test_command_line_never_overwrites(tmp_path, capsys):
    target = tmp_path / "my_view.yaml"
    assert make_view.main(["123456", "-o", str(target)]) == 0
    first = target.read_text(encoding="utf-8")
    assert "123456" in first
    target.write_text("keep me", encoding="utf-8")
    assert make_view.main(["123456", "-o", str(target)]) == 2
    assert target.read_text(encoding="utf-8") == "keep me"
    assert "already exists" in capsys.readouterr().err
    assert make_view.main(["123456", "-o", str(target), "--force"]) == 0
    assert target.read_text(encoding="utf-8") == first
    assert make_view.main(["abc"]) == 2
