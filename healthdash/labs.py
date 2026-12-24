"""
Numbers from blood and urine test reports, typed in on the Labs page.

Every test the page offers is in LAB_TESTS. Reports use different units in different
places (cholesterol is mg/dL in the US, mmol/L in China and Europe), so each test lists the
units it accepts and how to turn them into the one we store. The number is also kept
exactly as it was typed, so the page can show what's on the paper.

To add a test: add an entry to LAB_TESTS. It then appears on the Labs page and in the
doctor report by itself. (An insight about it is separate: see insights/records.py.)
"""

import math
from datetime import date

import pandas as pd

from healthdash import db
from healthdash.language import both


class LabProblem(Exception):
    """An error with a message meant for the person typing the numbers in."""


def times(factor):
    """A unit that converts by multiplying."""
    def convert(value):
        return value * factor
    return convert


def hba1c_from_mmol(value):
    return 0.09148 * value + 2.152


# "units": the first one is the unit we store. Each has a function that converts to it.
# "min"/"max": anything outside this (after converting) is a typing mistake or the wrong unit.
# "where": the group it's shown under on the Labs page.
LAB_TESTS = {
    "total_chol": {"label": both("Total cholesterol", "总胆固醇"), "where": "Cholesterol",
                   "units": {"mg/dL": times(1), "mmol/L": times(38.67)}, "min": 60, "max": 600, "decimals": 0},
    "ldl": {"label": both("LDL cholesterol", "低密度脂蛋白胆固醇（LDL）"), "where": "Cholesterol",
            "units": {"mg/dL": times(1), "mmol/L": times(38.67)}, "min": 10, "max": 500, "decimals": 0},
    "hdl": {"label": both("HDL cholesterol", "高密度脂蛋白胆固醇（HDL）"), "where": "Cholesterol",
            "units": {"mg/dL": times(1), "mmol/L": times(38.67)}, "min": 10, "max": 200, "decimals": 0},
    "triglycerides": {"label": both("Triglycerides", "甘油三酯"), "where": "Cholesterol",
                      "units": {"mg/dL": times(1), "mmol/L": times(88.57)}, "min": 20, "max": 5000, "decimals": 0},
    # Lp(a) in mg/dL and nmol/L measure different things and can't be converted, so they're two tests.
    "lpa_nmol": {"label": both("Lp(a), in nmol/L", "脂蛋白(a)，nmol/L"), "where": "Cholesterol",
                 "units": {"nmol/L": times(1)}, "min": 0, "max": 1000, "decimals": 0},
    "lpa_mg": {"label": both("Lp(a), in mg/dL", "脂蛋白(a)，mg/dL"), "where": "Cholesterol",
               "units": {"mg/dL": times(1), "mg/L": times(0.1)}, "min": 0, "max": 500, "decimals": 0},

    "creatinine": {"label": both("Creatinine (blood)", "血肌酐"), "where": "Kidneys",
                   "units": {"mg/dL": times(1), "µmol/L": times(1 / 88.42)}, "min": 0.2, "max": 15, "decimals": 2},
    "egfr": {"label": both("eGFR", "估算肾小球滤过率（eGFR）"), "where": "Kidneys",
             "units": {"mL/min/1.73m²": times(1)}, "min": 3, "max": 200, "decimals": 0},
    "uacr": {"label": both("Urine albumin-creatinine ratio", "尿白蛋白/肌酐比值"), "where": "Kidneys",
             "units": {"mg/g": times(1), "mg/mmol": times(8.84)}, "min": 0, "max": 15000, "decimals": 0},

    "hba1c": {"label": both("HbA1c", "糖化血红蛋白（HbA1c）"), "where": "Blood sugar",
              "units": {"%": times(1), "mmol/mol": hba1c_from_mmol}, "min": 3, "max": 20, "decimals": 1},
    "fasting_glucose": {"label": both("Fasting glucose", "空腹血糖"), "where": "Blood sugar",
                        "units": {"mg/dL": times(1), "mmol/L": times(18.016)}, "min": 35, "max": 800, "decimals": 0},

    "hemoglobin": {"label": both("Hemoglobin", "血红蛋白"), "where": "General",
                   "units": {"g/dL": times(1), "g/L": times(0.1)}, "min": 3, "max": 25, "decimals": 1},
    "tsh": {"label": both("TSH (thyroid)", "促甲状腺激素（TSH）"), "where": "General",
            "units": {"mIU/L": times(1)}, "min": 0, "max": 200, "decimals": 2},
    "crp": {"label": both("CRP (inflammation)", "C反应蛋白（CRP）"), "where": "General",
            "units": {"mg/L": times(1), "mg/dL": times(10)}, "min": 0, "max": 500, "decimals": 1},
}

GROUPS = ["Cholesterol", "Kidneys", "Blood sugar", "General"]

# Questions the heart-risk estimate needs besides the numbers. Saved in the person's "health_facts".
HEALTH_FACTS = {
    "heart_disease": "Ever had a heart attack, stroke or heart failure?",
    "diabetes": "Diabetes?",
    "smoker": "Smokes now (or quit within the last month)?",
    "statin": "Takes a cholesterol medication (a statin)?",
}


# ---------------------------------------------------------------------------------
# Saving and loading
# ---------------------------------------------------------------------------------
def standard_unit(test):
    return next(iter(LAB_TESTS[test]["units"]))


def read_number(test, text, unit):
    """What was typed -> (the number as typed, the number in our unit). Raises LabProblem if it can't be right."""
    label = LAB_TESTS[test]["label"]["en"]
    units = LAB_TESTS[test]["units"]
    if unit not in units:
        raise LabProblem("{}: pick a unit from the list.".format(label))
    # Results under what the lab can measure are printed like "<3": save the 3.
    cleaned = text.strip().lstrip("<＜").strip().replace("，", ",")
    # "5,4" is how some countries write 5.4, but "1,250" is one thousand two hundred fifty.
    before, comma, after = cleaned.partition(",")
    if comma:
        cleaned = before + ("" if len(after) == 3 and before not in ["", "0"] else ".") + after
    try:
        typed = float(cleaned)
    except ValueError:
        raise LabProblem("{}: '{}' isn't a number.".format(label, text.strip()[:20]))
    value = units[unit](typed)
    if not math.isfinite(value) or not LAB_TESTS[test]["min"] <= value <= LAB_TESTS[test]["max"]:
        raise LabProblem("{}: {} {} doesn't look right. Check the number and the unit.".format(label, text.strip()[:20], unit))
    return typed, value


def save_report(person_id, day, numbers):
    """
    Save one report: `numbers` is {test: (text typed, unit)}. Nothing is saved unless every number
    makes sense. Typing the same test and date again replaces the old number.
    Returns how many numbers were saved.
    """
    try:
        day = date.fromisoformat(str(day))
    except ValueError:
        raise LabProblem("Fill in the date of the test.")
    if day > date.today() or day.year < 1950:
        raise LabProblem("The date of the test can't be in the future." if day > date.today()
                         else "Check the year of the test.")
    rows = []
    for test, (text, unit) in numbers.items():
        if test in LAB_TESTS and text.strip():
            typed, value = read_number(test, text, unit)
            rows.append([person_id, day, test, value, typed, unit])
    if not rows:
        raise LabProblem("Type at least one number.")
    for row in rows:
        db.execute("DELETE FROM lab_results WHERE person_id = ? AND day = ? AND test = ?", row[:3])
        db.execute("INSERT INTO lab_results (person_id, day, test, value, typed_value, typed_unit) "
                   "VALUES (?, ?, ?, ?, ?, ?)", row)
    return len(rows)


def delete_result(person_id, result_id):
    db.execute("DELETE FROM lab_results WHERE person_id = ? AND id = ?", [person_id, result_id])


def load_labs(person_id):
    """Every result, oldest first: columns id, day, test, value (our unit), typed_value, typed_unit."""
    table = db.query("SELECT id, day, test, value, typed_value, typed_unit FROM lab_results "
                     "WHERE person_id = ? ORDER BY day, id", [person_id])
    table["day"] = pd.to_datetime(table["day"])
    return table


def results_for(data, test):
    """One test's results as a list of {"day", "value", "text"}, oldest first. "text" is as typed: "5.4 mmol/L"."""
    labs = data.get("labs")
    if labs is None or len(labs) == 0:
        return []
    rows = []
    for row in labs[labs["test"] == test].to_dict("records"):
        rows.append({"day": row["day"], "value": row["value"], "text": typed_text(row["typed_value"], row["typed_unit"])})
    return rows


def latest(data, test):
    results = results_for(data, test)
    return results[-1] if results else None


def typed_text(value, unit):
    """(5.4, "mmol/L") -> '5.4 mmol/L'. Shows the number the way it's printed on the report."""
    return "{:.10g}{}{}".format(value, "" if unit == "%" else " ", unit)


def standard_text(test, value):
    """207.27 -> '207 mg/dL' (in the unit we store)."""
    return typed_text(round(value, LAB_TESTS[test]["decimals"]), standard_unit(test))


# ---------------------------------------------------------------------------------
# Kidney function from creatinine
# ---------------------------------------------------------------------------------
def egfr_from_creatinine(creatinine, age, sex):
    """The standard formula labs use (CKD-EPI 2021). Creatinine in mg/dL."""
    female = sex == "female"
    kappa = 0.7 if female else 0.9
    alpha = -0.241 if female else -0.302
    ratio = creatinine / kappa
    result = 142 * min(ratio, 1) ** alpha * max(ratio, 1) ** -1.200 * 0.9938 ** age
    return result * 1.012 if female else result


def egfr_results(data):
    """
    eGFR over time. Uses the lab's own number where there is one, and works it out from
    creatinine for the days without one (that needs the birth year and sex).
    """
    results = {}
    person = data["person"]
    if person.get("birth_year") and person.get("sex") in ("male", "female"):
        for row in results_for(data, "creatinine"):
            age = row["day"].year - person["birth_year"]
            if age >= 18:
                results[row["day"]] = egfr_from_creatinine(row["value"], age, person["sex"])
    for row in results_for(data, "egfr"):
        results[row["day"]] = row["value"]   # the lab's own number wins
    return [{"day": day, "value": results[day]} for day in sorted(results)]
