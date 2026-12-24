"""
Getting ready for a doctor's visit: the Visit page, and the one-page summary.

The summary answers what a doctor asks first: is blood pressure on target, what has changed since last
time, which medicines are taken (and missed), did anything worrying happen, and what does the patient
want to ask. The doctor report behind it has the details.

What's typed in on the Visit page is kept in person["visit"]:
    {"last": "2026-09-25", "next": "2027-01-05", "questions": ["..."],
     "missed": {"Amlodipine 5 mg": 1}, "missed_on": "2026-12-24"}
"""

from datetime import date

import pandas as pd

from healthdash import labs
from healthdash.analysis import compare_groups, confidence_label, sittings_in_last, taking_on
from healthdash.goals import DEFAULT_GOALS
from healthdash.report import (KG_TO_LB, MISSING, average_bp, build_report, extreme_sitting, long_date, period_average,
                               person_details, short_date, short_year_date)
from healthdash.watch_alerts import ALERTS, by_type

QUESTIONS = 3
READINGS_WANTED = 12      # the American Heart Association's minimum for judging home blood pressure
DAYS_BEFORE = 60          # how far back "before the last visit" goes
WITHOUT_A_VISIT = 30      # with no last visit filled in, "since" means the last 30 days
MOST_ROWS = 8             # so that it always stays one page


# ---------------------------------------------------------------------------------
# The Visit page
# ---------------------------------------------------------------------------------
class VisitProblem(Exception):
    """Something typed in on the Visit page can't be right, with a message for the page."""


def current_medications(person, day):
    return [medication for medication in person.get("medications") or [] if taking_on(medication, day)]


def visit_from_form(person, form, today=None):
    """Turn the form into what's kept in person["visit"]. Raises VisitProblem if something is wrong."""
    today = today or date.today()
    visit = {}
    for field, name in [("last", "last visit"), ("next", "next visit")]:
        typed = str(form.get(field, "")).strip()
        if typed:
            try:
                visit[field] = date.fromisoformat(typed).isoformat()
            except ValueError:
                raise VisitProblem("The date of the {} isn't a real date.".format(name))
    if visit.get("last", "") > today.isoformat():
        raise VisitProblem("The last visit can't be in the future.")
    visit["questions"] = [str(form.get("question_" + str(number), "")).strip()[:200] for number in range(QUESTIONS)]
    visit["questions"] = [question for question in visit["questions"] if question]
    missed = {}
    for number, medication in enumerate(current_medications(person, pd.Timestamp(today))):
        typed = str(form.get("missed_" + str(number), "")).strip()
        if typed:
            if not typed.isdigit() or int(typed) > 50:
                raise VisitProblem("Missed doses should be a whole number, like 0 or 2.")
            missed[medication["name"]] = int(typed)
    if missed:
        visit["missed"] = missed
        # Keep the day it was answered if the answer is the same (so an old answer can't look new).
        before = person.get("visit") or {}
        same = before.get("missed") == missed and before.get("missed_on")
        visit["missed_on"] = before["missed_on"] if same and not form.get("still_true") else today.isoformat()
    return visit


def after_the_visit(person, today=None):
    """The visit is over: it becomes the last one, and the page is cleared for the next."""
    today = (today or date.today()).isoformat()
    planned = (person.get("visit") or {}).get("next")
    return {"last": planned if planned and planned <= today else today, "questions": []}


# ---------------------------------------------------------------------------------
# The one-page summary (in English, for the doctor)
# ---------------------------------------------------------------------------------
def full_report(data, insights):
    """The doctor report with the one-page summary in front of it."""
    report = build_report(data, insights)
    report["summary"] = build_summary(data)
    return report


def build_summary(data):
    person, today = data["person"], data["today"]
    visit = person.get("visit") or {}
    has_visit = bool(visit.get("last"))
    since = pd.Timestamp(visit["last"]) if has_visit else today - pd.Timedelta(days=WITHOUT_A_VISIT - 1)
    since_text = "since the last visit ({})".format(short_year_date(since)) if has_visit else "in the last 30 days"
    period = "Data through {}.".format(long_date(today))
    if visit.get("next"):
        period = "For the visit on {}. ".format(long_date(pd.Timestamp(visit["next"]))) + period

    # Medications go by the real date: one started after the last import must not be missing.
    now = max(today, pd.Timestamp(date.today()))
    medications = medication_section(person, now, visit)
    questions = visit.get("questions") or []
    return {
        "title": "Visit summary: " + (person.get("name") or "Unnamed"),
        "details": person_details(person, today),
        "period": period,
        "sections": [
            blood_pressure_section(data, since, has_visit),
            {"title": "2. What changed " + since_text, "kind": "list", "items": changes(data, since, now)},
            medications,
            {"title": "4. Worth knowing, " + since_text, "kind": "table", "table": warning_signs(data, since)},
            {"title": "5. Questions for the doctor", "kind": "list", "numbered": bool(questions),
             "items": questions or ["None written down."]},
        ],
    }


def target_for(person):
    """The blood pressure target from the Goals page, or the usual 130/80."""
    goals = person.get("goals") if person.get("goals") is not None else DEFAULT_GOALS
    for goal in goals:
        if goal.get("type") == "bp":
            return round(goal["target"]), round(goal.get("target_bottom", 80))
    return 130, 80


def blood_pressure_section(data, since, has_visit):
    week = sittings_in_last(data, 7)
    longer, longer_name = sittings_in_last(data, 30), "Last 30 days"
    if has_visit and (data["today"] - since).days > 7:
        longer, longer_name = sittings_between(data, since, data["today"]), "Since the last visit"
    top_target, bottom_target = target_for(data["person"])
    target = "{}/{}".format(top_target, bottom_target)

    if len(week) == 0:
        verdict = "No readings in the last 7 days. Target: below {}.".format(target)
    else:
        top, bottom = round(week["systolic"].mean()), round(week["diastolic"].mean())
        on_target = top < top_target and bottom < bottom_target
        verdict = "average over the last 7 days. {} (below {}).".format(
            "On target" if on_target else "Not on target", target)
    rows = []
    for name, value in [("Average", average_bp), ("Morning average (sittings)", lambda s: period_average(s, "morning")),
                        ("Evening average (sittings)", lambda s: period_average(s, "evening")),
                        ("Highest", lambda s: extreme_sitting(s, highest=True)),
                        ("Lowest", lambda s: extreme_sitting(s, highest=False)), ("Readings", count_readings)]:
        rows.append([name, value(week), value(longer)])
    note = "Readings taken within 10 minutes of each other are averaged into one sitting."
    readings = int(week["readings"].sum()) if len(week) else 0
    if 0 < readings < READINGS_WANTED:
        note = "Only {} reading{} this week: at least {} are recommended before making decisions. ".format(
            readings, "" if readings == 1 else "s", READINGS_WANTED) + note
    return {"title": "1. Home blood pressure (mmHg)", "kind": "table", "big": average_bp(week), "big_text": verdict,
            "table": {"columns": ["Measure", "Last 7 days", longer_name], "rows": rows}, "note": note}


def count_readings(sittings):
    if len(sittings) == 0:
        return MISSING
    days = sittings["day"].nunique()
    return "{} on {} day{}".format(int(sittings["readings"].sum()), days, "" if days == 1 else "s")


def sittings_between(data, first, last):
    """Sittings from the first day up to and including the last."""
    sittings = data["sittings"]
    if len(sittings) == 0:
        return sittings
    return sittings[(sittings["day"] >= first) & (sittings["day"] <= last)]


def changes(data, since, now):
    items = []
    before = sittings_between(data, since - pd.Timedelta(days=DAYS_BEFORE), since - pd.Timedelta(days=1))
    after = sittings_between(data, since, data["today"])
    if len(before) >= 3 and len(after) >= 3:
        result = compare_groups(after["systolic"], before["systolic"])
        if confidence_label(result["p"], result["n_a"] + result["n_b"]) == "unclear":
            verdict = "no clear change"
        else:
            verdict = "top number about {:.0f} {}".format(abs(result["diff"]), "lower" if result["diff"] < 0 else "higher")
        items.append("Blood pressure: {}. Average {} since, {} in the {} days before.".format(
            verdict, average_bp(after), average_bp(before), DAYS_BEFORE))

    first, last = since.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")
    for medication in data["person"].get("medications") or []:
        for field, word in [("start", "Started"), ("end", "Stopped")]:
            if first <= (medication.get(field) or "") <= last:
                items.append("{} {} on {}.".format(word, medication["name"], short_date(pd.Timestamp(medication[field]))))

    for column, name, unit, multiply, smallest, days_needed in [("resting_hr", "Resting heart rate", "bpm", 1, 3, 3),
                                                                ("weight_kg", "Weight", "lb", KG_TO_LB, 4, 1)]:
        change = change_in(data, column, since, days_needed)
        if change is not None and abs(change[1] - change[0]) * multiply >= smallest:
            items.append("{}: {:.0f} {}, was {:.0f}.".format(name, change[1] * multiply, unit, change[0] * multiply))

    tests = []
    for test, about in labs.LAB_TESTS.items():
        results = labs.results_for(data, test)
        if results and results[-1]["day"] >= since:
            was = " (was {})".format(results[-2]["text"]) if len(results) > 1 else ""
            tests.append(about["label"]["en"].split(", in ")[0] + " " + results[-1]["text"] + was)
    if tests:
        more = ", and {} more in the report".format(len(tests) - 5) if len(tests) > 5 else ""
        items.append("New test results: " + ", ".join(tests[:5]) + more + ".")
    return items[:MOST_ROWS] or ["Nothing recorded."]


def change_in(data, column, since, days_needed):
    """(average over the 2 weeks before `since`, average over the latest 2 weeks after it), or None."""
    daily, two_weeks = data["daily"], pd.Timedelta(days=14)
    if column not in daily:
        return None
    before = daily.loc[(daily.index >= since - two_weeks) & (daily.index < since), column].dropna()
    now = daily.loc[(daily.index >= max(since, data["today"] - two_weeks)) & (daily.index <= data["today"]), column].dropna()
    if len(before) < days_needed or len(now) < days_needed:
        return None
    return before.mean(), now.mean()


def medication_section(person, today, visit):
    title = "3. Blood pressure medications"
    medications = current_medications(person, today)
    if not medications:
        return {"title": title, "kind": "list", "items": ["None listed."]}
    missed = visit.get("missed") or {}
    rows = []
    for medication in medications[:MOST_ROWS]:
        since = short_year_date(pd.Timestamp(medication["start"])) if medication.get("start") else MISSING
        rows.append([medication["name"], medication.get("time") or MISSING, since,
                     str(missed.get(medication["name"], "Not recorded"))])
    notes = []
    if len(medications) > MOST_ROWS:
        notes.append("{} more in the full report.".format(len(medications) - MOST_ROWS))
    if visit.get("missed_on") and any(medication["name"] in missed for medication in medications):
        notes.append("Missed doses are what the patient said on {}, for the 7 days before that.".format(
            short_year_date(pd.Timestamp(visit["missed_on"]))))
    return {"title": title, "kind": "table", "note": " ".join(notes), "table": {
        "columns": ["Medication", "Usual time", "Taking since", "Doses missed in 7 days"], "rows": rows,
        "widths": [0.4, 0.16, 0.2, 0.24]}}


def warning_signs(data, since):
    return {"columns": ["Check", "Result"], "widths": [0.32, 0.68], "rows": [
        ["Readings above 180 or 120", readings_like(data, since, lambda r: (r["systolic"] > 180) | (r["diastolic"] > 120))],
        ["Top number below 90", readings_like(data, since, lambda r: r["systolic"] < 90)],
        ["Standing-up check", standing_text(data, since)],
        ["Apple Watch alerts", alerts_text(data, since)]]}


def readings_like(data, since, test):
    readings = data["readings"]
    if len(readings):
        readings = readings[readings["ts"] >= since]
    if len(readings) == 0:
        return "No readings"
    found = readings[test(readings)]
    if len(found) == 0:
        return "None"
    last = found.iloc[-1]
    return "{} of {} readings, latest {:.0f}/{:.0f} on {}".format(
        len(found), len(readings), last["systolic"], last["diastolic"], short_date(last["ts"]))


def standing_text(data, since):
    checks = data["checks"]
    if not checks:
        return "Not done"
    flagged = [check for check in checks if check["flagged"] and check["ts"] >= since]
    recent = [check for check in checks if check["ts"] >= since]
    if not recent:
        return "Not done in this time (last on {})".format(short_year_date(checks[-1]["ts"]))
    if not flagged:
        return "No big drop or dizziness in {} check{}".format(len(recent), "" if len(recent) == 1 else "s")
    last = flagged[-1]
    parts = []
    if last["one"]:
        parts.append(last["one"] + " after 1 min standing")
    if last["three"]:
        parts.append(last["three"] + " after 3 min")
    return "Big drop or dizziness in {} of {}. Latest, {}: {} sitting{}{}".format(
        len(flagged), len(recent), short_date(last["ts"]), last["sitting"],
        "".join(", " + part for part in parts), ", dizzy" if last["dizzy"] else "")


def alerts_text(data, since):
    if len(data["daily"]) == 0:
        return "No Watch data"
    parts = []
    for name, times in by_type(data["alerts"]):
        new = [time for time in times if time >= since]
        if new:
            parts.append("{}: {}, latest {}".format(ALERTS[name]["en"], len(new), short_date(new[-1])))
    if parts:
        return "; ".join(parts)
    return "None recorded (the Watch only records alerts that are switched on)"
