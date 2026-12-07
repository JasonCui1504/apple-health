"""Generate a realistic *synthetic* Apple Health export.zip for demos and tests.

The structure mirrors a real export (DTD header, <Me>, Records from iPhone + Watch,
blood pressure Correlations from the iHealth app, sleep stages, Workouts with
WorkoutStatistics, ActivitySummary). Effects are planted on purpose so the insight
engine has something to find: short sleep and low activity raise blood pressure.
NOTHING here is real data.
"""

from __future__ import annotations

import io
import math
import random
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

HEADER = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE HealthData [
<!ELEMENT HealthData (ExportDate,Me,(Record|Correlation|Workout|ActivitySummary|ClinicalRecord|Audiogram|VisionPrescription)*)>
<!ATTLIST HealthData locale CDATA #REQUIRED>
<!ELEMENT ExportDate EMPTY>
<!ATTLIST ExportDate value CDATA #REQUIRED>
<!ELEMENT Record ((MetadataEntry|HeartRateVariabilityMetadataList)*)>
<!ATTLIST Record type CDATA #REQUIRED unit CDATA #IMPLIED value CDATA #IMPLIED sourceName CDATA #REQUIRED>
]>
<HealthData locale="en_US">
"""

WATCH = "Dad’s Apple Watch"
PHONE = "Dad’s iPhone"
IHEALTH = "iHealth MyVitals"
TZ = "-0800"


def _fmt(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S ") + TZ


def _rec(out, typ, unit, value, start, end=None, src=WATCH, extra=""):
    end = end or start
    s = _fmt(start)
    out.write(f' <Record type="{typ}" sourceName="{src}" sourceVersion="12.1" unit="{unit}" '
              f'creationDate="{_fmt(end)}" startDate="{s}" endDate="{_fmt(end)}" value="{value}"{extra}/>\n')


def generate(path: Path, days: int = 180, end: date | None = None, seed: int = 7,
             bp_per_week: float = 3.0, owner: str = "Dad", with_bp: bool = True) -> dict:
    rnd = random.Random(seed)
    end = end or date.today()
    start_day = end - timedelta(days=days - 1)
    watch, phone = WATCH.replace("Dad", owner), PHONE.replace("Dad", owner)
    out = io.StringIO()
    out.write(HEADER)
    out.write(f' <ExportDate value="{_fmt(datetime.combine(end, datetime.min.time()) + timedelta(hours=20))}"/>\n')
    birthday, sex = ("1963-09-02", "Female") if owner == "Mom" else ("1961-04-12", "Male")
    out.write(f' <Me HKCharacteristicTypeIdentifierDateOfBirth="{birthday}" '
              f'HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSex{sex}" '
              'HKCharacteristicTypeIdentifierBloodType="HKBloodTypeNotSet" '
              'HKCharacteristicTypeIdentifierFitzpatrickSkinType="HKFitzpatrickSkinTypeNotSet" '
              'HKCharacteristicTypeIdentifierCardioFitnessMedicationsUse="None"/>\n')
    Q = "HKQuantityTypeIdentifier"
    stats = {"bp": 0, "days": days}
    prev_steps, prev_sleep = 7000.0, 7.0
    bp_tracking = []

    for i in range(days):
        d = start_day + timedelta(days=i)
        day0 = datetime.combine(d, datetime.min.time())
        progress = i / max(days - 1, 1)  # slowly getting fitter over the period
        weekend = d.weekday() >= 5

        # ---- sleep (night ending this morning) ---------------------------------
        sleep_h = max(4.2, min(9.0, rnd.gauss(6.9, 0.85)))
        bed = day0 - timedelta(hours=1) + timedelta(minutes=rnd.gauss(0, 35) + (40 if weekend else 0))
        t = bed
        asleep_total = 0.0
        out.write(f' <Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{phone}" '
                  f'startDate="{_fmt(bed - timedelta(minutes=15))}" '
                  f'endDate="{_fmt(bed + timedelta(hours=sleep_h, minutes=25))}" '
                  f'value="HKCategoryValueSleepAnalysisInBed"/>\n')
        while asleep_total < sleep_h * 60:
            for stage, mean in (("Core", 45), ("Deep", 18 if sleep_h > 6 else 12), ("Core", 20), ("REM", 22)):
                m = max(4, rnd.gauss(mean, mean * 0.3))
                out.write(f' <Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{watch}" '
                          f'startDate="{_fmt(t)}" endDate="{_fmt(t + timedelta(minutes=m))}" '
                          f'value="HKCategoryValueSleepAnalysisAsleep{stage}"/>\n')
                t += timedelta(minutes=m)
                asleep_total += m
            if rnd.random() < 0.35:
                m = rnd.uniform(2, 9)
                out.write(f' <Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="{watch}" '
                          f'startDate="{_fmt(t)}" endDate="{_fmt(t + timedelta(minutes=m))}" '
                          f'value="HKCategoryValueSleepAnalysisAwake"/>\n')
                t += timedelta(minutes=m)
        wake = t
        short = sleep_h < 6.3

        # nightly vitals
        _rec(out, Q + "AppleSleepingWristTemperature", "degC", round(rnd.gauss(35.4, 0.25) + (0.4 if rnd.random() < 0.03 else 0), 2),
             bed + timedelta(hours=1), wake)
        _rec(out, Q + "RespiratoryRate", "count/min", round(rnd.gauss(14.5, 0.8), 1), bed + timedelta(hours=2))
        for k in range(3):
            _rec(out, Q + "OxygenSaturation", "%", round(min(1.0, rnd.gauss(0.955, 0.012)), 2),
                 bed + timedelta(hours=1 + 2 * k))

        # ---- heart --------------------------------------------------------------
        rhr = 64 - 4 * progress + (2.5 if short else 0) + rnd.gauss(0, 1.4)
        hrv = 34 + 6 * progress - (5 if short else 0) + rnd.gauss(0, 5)
        _rec(out, Q + "RestingHeartRate", "count/min", round(rhr), day0 + timedelta(hours=7), day0 + timedelta(hours=23))
        _rec(out, Q + "WalkingHeartRateAverage", "count/min", round(rhr + 33 + rnd.gauss(0, 3)), day0 + timedelta(hours=9),
             day0 + timedelta(hours=21))
        for k in range(rnd.choice([3, 4, 5])):
            _rec(out, Q + "HeartRateVariabilitySDNN", "ms", round(max(8, hrv + rnd.gauss(0, 7)), 1),
                 day0 + timedelta(hours=1 + k * 5), day0 + timedelta(hours=1 + k * 5, minutes=1))
        m = 0
        while m < 24 * 60:
            ts = day0 + timedelta(minutes=m)
            awake = wake <= ts < day0 + timedelta(hours=23)
            base = rhr + (14 if awake else -3) + 8 * math.sin(m / 1440 * math.pi)
            _rec(out, Q + "HeartRate", "count/min", round(base + rnd.gauss(0, 4)), ts,
                 extra="")
            m += rnd.randint(4, 7) if awake else rnd.randint(8, 14)

        # ---- activity -----------------------------------------------------------
        target = (6200 if weekend else 7800) + 2500 * progress + rnd.gauss(0, 2300)
        target = max(900, target)
        steps_total = 0
        for h in range(7, 22):
            share = target / 15 * rnd.uniform(0.3, 1.7)
            st = day0 + timedelta(hours=h, minutes=rnd.randint(0, 20))
            en = st + timedelta(minutes=rnd.randint(10, 35))
            n = int(share)
            steps_total += n
            _rec(out, Q + "StepCount", "count", n, st, en, src=watch)
            # iPhone counts many of the same steps -> tests de-duplication
            _rec(out, Q + "StepCount", "count", int(n * rnd.uniform(0.6, 0.95)), st, en, src=phone)
            _rec(out, Q + "DistanceWalkingRunning", "mi", round(n * 0.00045, 3), st, en, src=watch)
            _rec(out, Q + "ActiveEnergyBurned", "Cal", round(n * 0.045 + rnd.uniform(3, 9), 2), st, en, src=watch)
            if rnd.random() < 0.25:
                _rec(out, Q + "FlightsClimbed", "count", rnd.randint(1, 3), st, en, src=phone)
            if rnd.random() < 0.8:
                out.write(f' <Record type="HKCategoryTypeIdentifierAppleStandHour" sourceName="{watch}" '
                          f'startDate="{_fmt(day0 + timedelta(hours=h))}" endDate="{_fmt(day0 + timedelta(hours=h + 1))}" '
                          f'value="HKCategoryValueAppleStandHourStood"/>\n')
        _rec(out, Q + "BasalEnergyBurned", "Cal", round(rnd.gauss(1690, 25)), day0, day0 + timedelta(hours=23, minutes=59))
        exercise = 0
        if rnd.random() < 0.35 + 0.25 * progress:
            dur = max(15, rnd.gauss(38, 10))
            ws = day0 + timedelta(hours=rnd.choice([7, 8, 17, 18]), minutes=rnd.randint(0, 50))
            we = ws + timedelta(minutes=dur)
            dist_mi = dur / 60 * 3.1
            kcal = dur * 5.2
            exercise = dur
            out.write(f' <Workout workoutActivityType="HKWorkoutActivityTypeWalking" duration="{dur:.2f}" '
                      f'durationUnit="min" sourceName="{watch}" sourceVersion="12.1" creationDate="{_fmt(we)}" '
                      f'startDate="{_fmt(ws)}" endDate="{_fmt(we)}">\n'
                      f'  <MetadataEntry key="HKIndoorWorkout" value="0"/>\n'
                      f'  <WorkoutStatistics type="{Q}ActiveEnergyBurned" startDate="{_fmt(ws)}" endDate="{_fmt(we)}" sum="{kcal:.1f}" unit="Cal"/>\n'
                      f'  <WorkoutStatistics type="{Q}DistanceWalkingRunning" startDate="{_fmt(ws)}" endDate="{_fmt(we)}" sum="{dist_mi:.2f}" unit="mi"/>\n'
                      f'  <WorkoutStatistics type="{Q}HeartRate" startDate="{_fmt(ws)}" endDate="{_fmt(we)}" average="{rhr + 45:.0f}" minimum="{rhr + 20:.0f}" maximum="{rhr + 65:.0f}" unit="count/min"/>\n'
                      f' </Workout>\n')
            _rec(out, Q + "AppleExerciseTime", "min", round(dur), ws, we)
        if d.weekday() == 6:
            _rec(out, Q + "VO2Max", "mL/min·kg", round(31.5 + 2.2 * progress + rnd.gauss(0, 0.4), 2),
                 day0 + timedelta(hours=9))
        if d.weekday() == 0:
            _rec(out, Q + "BodyMass", "lb", round(188 - 4 * progress + rnd.gauss(0, 0.8), 1),
                 day0 + timedelta(hours=7, minutes=5), src=phone)
        out.write(f' <ActivitySummary dateComponents="{d.isoformat()}" activeEnergyBurned="{steps_total * 0.045 + 90:.1f}" '
                  f'activeEnergyBurnedGoal="500" activeEnergyBurnedUnit="Cal" appleMoveTime="0" appleMoveTimeGoal="0" '
                  f'appleExerciseTime="{exercise:.0f}" appleExerciseTimeGoal="30" appleStandHours="{rnd.randint(8, 13)}" '
                  f'appleStandHoursGoal="12"/>\n')

        # ---- blood pressure (iHealth -> Apple Health) ---------------------------
        if with_bp and rnd.random() < bp_per_week / 7:
            evening = rnd.random() < 0.4
            when = (day0 + timedelta(hours=19, minutes=rnd.randint(0, 90))) if evening else \
                (wake + timedelta(minutes=rnd.randint(20, 70)))
            sys_ = (139 - 7 * progress + (6 if short else 0) - (prev_steps - 8000) * 0.0009
                    - (3 if evening else 0) + rnd.gauss(0, 5.5))
            dia = 0.55 * sys_ + 12 + rnd.gauss(0, 3.5)
            for k in range(2):  # AHA: two readings a minute apart
                ts = when + timedelta(minutes=k * 1.5)
                s_v, d_v = round(sys_ + rnd.gauss(0, 2.5)), round(dia + rnd.gauss(0, 2))
                pulse = round(rhr + 6 + rnd.gauss(0, 3))
                out.write(f' <Correlation type="HKCorrelationTypeIdentifierBloodPressure" sourceName="{IHEALTH}" '
                          f'sourceVersion="4.12" creationDate="{_fmt(ts)}" startDate="{_fmt(ts)}" endDate="{_fmt(ts)}">\n')
                for typ, val in (("Systolic", s_v), ("Diastolic", d_v)):
                    out.write(f'  <Record type="{Q}BloodPressure{typ}" sourceName="{IHEALTH}" sourceVersion="4.12" '
                              f'unit="mmHg" creationDate="{_fmt(ts)}" startDate="{_fmt(ts)}" endDate="{_fmt(ts)}" value="{val}"/>\n')
                out.write(' </Correlation>\n')
                _rec(out, Q + "HeartRate", "count/min", pulse, ts, src=IHEALTH)
                stats["bp"] += 1
            bp_tracking.append(when)
        prev_steps, prev_sleep = steps_total, sleep_h

    out.write("</HealthData>\n")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("apple_health_export/export.xml", out.getvalue())
        zf.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>")
    stats["path"] = str(path)
    return stats
