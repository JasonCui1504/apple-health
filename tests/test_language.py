"""Every piece of text the dashboard shows must exist in English AND Chinese."""

import re
from pathlib import Path

from healthdash import db
from healthdash.explanations import EXPLANATIONS
from healthdash.importer import import_file
from healthdash.payload import build_payload


def find_missing_translations(value, where, problems):
    """
    Walk through the payload (dicts inside lists inside dicts...) and write down every
    piece of text that has English but no Chinese, or the other way around.
    """
    if isinstance(value, dict):
        if "en" in value or "zh" in value:
            english = value.get("en")
            chinese = value.get("zh")
            if not english or not chinese:
                problems.append(where)
        for key in value:
            find_missing_translations(value[key], where + "." + str(key), problems)
    elif isinstance(value, list):
        for index in range(len(value)):
            find_missing_translations(value[index], where + "[" + str(index) + "]", problems)


def test_dashboard_text_is_in_both_languages(home, export_zip):
    dad = db.add_person("Dad")
    empty = db.add_person("Mom")   # no data at all: the "waiting for data" texts
    import_file(dad, export_zip)
    for person_id in [dad, empty]:
        problems = []
        find_missing_translations(build_payload(person_id), "payload", problems)
        assert problems == []


def test_every_question_mark_has_an_explanation(home, export_zip):
    """Each "?" the dashboard can show must have an entry in explanations.py."""
    app_js = (Path(__file__).parent.parent / "healthdash/web/static/app.js").read_text()
    # Keys written out in app.js, like "section_glance" or "goal_squares".
    used = re.findall(r'"((?:section|card|goal|chart|insight)_[a-z]+(?:_[a-z]+)*)"', app_js)
    assert len(used) > 5, "found no explanation keys in app.js"
    # Keys app.js builds by gluing: "card_" + card id, "goal_" + goal type, "confidence_" + level.
    dad = db.add_person("Dad")
    import_file(dad, export_zip)
    payload = build_payload(dad)
    for card in payload["cards"]:
        used.append("card_" + card["id"])
    for goal in payload["goals"]:
        used.append("goal_" + goal["type"])
    for level in ["clear", "likely", "unclear"]:
        used.append("confidence_" + level)
    for key in used:
        assert key in EXPLANATIONS, key
    for key in EXPLANATIONS:
        assert EXPLANATIONS[key]["en"] and EXPLANATIONS[key]["zh"], key
