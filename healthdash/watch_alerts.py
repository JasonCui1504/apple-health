"""
Health alerts the Apple Watch has given: irregular rhythm, possible sleep apnea, and so on.

They arrive with the Apple Health export, and have been saved in the "events" table since the first
import. No alerts doesn't mean all is well: the Watch only gives the ones switched on in its settings,
and it isn't checking all the time.
"""

import pandas as pd

from healthdash import db
from healthdash.language import both

# Apple's name -> what we call it. The most important first: that's the order they're shown in.
ALERTS = {
    "IrregularHeartRhythmEvent": both("Irregular heart rhythm", "心律不齐"),
    "SleepApneaEvent": both("Possible sleep apnea", "可能有睡眠呼吸暂停"),
    "HypertensionEvent": both("Possible high blood pressure", "可能有高血压"),
    "LowHeartRateEvent": both("Low heart rate", "心率过低"),
    "HighHeartRateEvent": both("High heart rate while at rest", "静止时心率过高"),
}


def load_alerts(person_id):
    """Every alert, oldest first: [{"type": "SleepApneaEvent", "ts": ...}, ...]"""
    marks = ", ".join(["?"] * len(ALERTS))
    table = db.query("SELECT DISTINCT type, start_ts FROM events WHERE person_id = ? AND type IN (" + marks + ") "
                     "ORDER BY start_ts, type", [person_id] + list(ALERTS))
    return [{"type": row["type"], "ts": pd.Timestamp(row["start_ts"])} for row in table.to_dict("records")]


def by_type(alerts):
    """[(type, [times, oldest first]), ...], in the order of ALERTS, leaving out types with none."""
    groups = []
    for name in ALERTS:
        times = [alert["ts"] for alert in alerts if alert["type"] == name]
        if times:
            groups.append((name, times))
    return groups
