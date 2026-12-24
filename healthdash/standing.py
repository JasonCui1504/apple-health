"""
The standing-up check: blood pressure sitting, then 1 and 3 minutes after standing up.

A big drop on standing can cause dizziness and falls. The cut-offs are the usual medical ones (the
CDC's STEADI sheet uses them too): the top number falls 20 or more, or the bottom number 10 or
more, or the person feels dizzy.

These checks have their own table, because standing readings must never count in the normal
averages. The sitting reading does count: whoever adds a check also saves it as an ordinary reading.
"""

import pandas as pd

from healthdash import db

BIG_DROP_TOP = 20
BIG_DROP_BOTTOM = 10
COLUMNS = ["sit_sys", "sit_dia", "sit_pulse", "one_sys", "one_dia", "one_pulse", "three_sys", "three_dia", "three_pulse"]

# A cuff that writes to Apple Health sends the standing readings there too. This piece of SQL leaves
# them out of the normal readings: same numbers as a check's standing reading, within 20 minutes of it.
NOT_STANDING = """
    NOT EXISTS (SELECT 1 FROM standing_checks AS c
                WHERE c.person_id = bp_readings.person_id
                  AND bp_readings.source NOT IN ('Phone app', 'Manual entry')
                  AND bp_readings.ts BETWEEN c.ts - INTERVAL 2 MINUTE AND c.ts + INTERVAL 20 MINUTE
                  AND ((bp_readings.systolic = c.one_sys AND bp_readings.diastolic = c.one_dia)
                       OR (bp_readings.systolic = c.three_sys AND bp_readings.diastolic = c.three_dia))
                  AND NOT (bp_readings.systolic = c.sit_sys AND bp_readings.diastolic = c.sit_dia))"""


class CheckProblem(ValueError):
    """Something is wrong with the numbers, with a message for the person typing them."""


def tidy_reading(reading, name):
    """[128, 82, 70] (pulse may be missing) -> three numbers. No reading at all gives three empty values."""
    if not reading or not any(reading):
        return [None, None, None]
    top, bottom, pulse = (list(reading) + [None])[:3]
    if not top or not bottom:
        raise CheckProblem("The {} reading needs both a top and a bottom number.".format(name))
    top, bottom, pulse = float(top), float(bottom), float(pulse) if pulse else None
    if not (50 <= top <= 300 and 30 <= bottom <= 200) or (pulse is not None and not 25 <= pulse <= 250):
        raise CheckProblem("The {} numbers look off. Please check them.".format(name))
    if bottom >= top:
        raise CheckProblem("In the {} reading, the top number should be bigger than the bottom one.".format(name))
    return [top, bottom, pulse]


def save_check(person_id, when, sitting, one_minute, three_minutes=None, dizzy=False, phone_id=None):
    """Save one check. Each reading is [top, bottom, pulse]. Returns True if it was new."""
    numbers = (tidy_reading(sitting, "sitting") + tidy_reading(one_minute, "1-minute")
               + tidy_reading(three_minutes, "3-minute"))
    if numbers[0] is None:
        raise CheckProblem("The sitting reading is missing.")
    if numbers[3] is None and numbers[6] is None and not dizzy:
        raise CheckProblem("Add at least one reading taken standing up.")
    if phone_id:
        same = db.query_value("SELECT count(*) FROM standing_checks WHERE person_id = ? AND phone_id = ?",
                              [person_id, phone_id])
    else:
        same = db.query_value("SELECT count(*) FROM standing_checks WHERE person_id = ? AND ts = ? AND sit_sys = ?",
                              [person_id, when, numbers[0]])
    if same:
        return False
    db.execute("INSERT INTO standing_checks (person_id, ts, " + ", ".join(COLUMNS) + ", dizzy, phone_id) "
               "VALUES (" + ", ".join(["?"] * (len(COLUMNS) + 4)) + ")",
               [person_id, when] + numbers + [bool(dizzy), phone_id])
    return True


def delete_check(person_id, check_id=None, phone_id=None):
    """Delete by our own id, or by the phone's. Returns True if it was here."""
    column, value = ("id", check_id) if phone_id is None else ("phone_id", phone_id)
    found = db.query_value("SELECT count(*) FROM standing_checks WHERE person_id = ? AND " + column + " = ?",
                           [person_id, value])
    db.execute("DELETE FROM standing_checks WHERE person_id = ? AND " + column + " = ?", [person_id, value])
    return found > 0


def load_checks(person_id):
    """
    Every check as a list of dictionaries, oldest first:
        {"id", "ts", "sitting": "138/84", "one": "116/76", "three": None, "dizzy": False,
         "drop_top": 22, "drop_bottom": 8, "big_drop": True, "flagged": True}
    drop_top and drop_bottom are the biggest falls (negative if it rose, None if not measured standing).
    """
    table = db.query("SELECT * FROM standing_checks WHERE person_id = ? ORDER BY ts, id", [person_id])
    checks = []
    for row in table.to_dict("records"):
        standing = [name for name in ["one", "three"] if not pd.isna(row[name + "_sys"])]
        drop_top = max([row["sit_sys"] - row[name + "_sys"] for name in standing], default=None)
        drop_bottom = max([row["sit_dia"] - row[name + "_dia"] for name in standing], default=None)
        big = bool(standing) and (drop_top >= BIG_DROP_TOP or drop_bottom >= BIG_DROP_BOTTOM)
        dizzy = bool(row["dizzy"])
        checks.append({"id": int(row["id"]), "ts": pd.Timestamp(row["ts"]), "sitting": reading_text(row, "sit"),
                       "one": reading_text(row, "one"), "three": reading_text(row, "three"), "dizzy": dizzy,
                       "drop_top": drop_top, "drop_bottom": drop_bottom, "big_drop": big, "flagged": big or dizzy})
    return checks


def reading_text(row, name):
    if pd.isna(row[name + "_sys"]):
        return None
    return "{:.0f}/{:.0f}".format(row[name + "_sys"], row[name + "_dia"])
