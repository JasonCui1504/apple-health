"""Mapping from Apple HealthKit identifiers to our canonical names and units.

Canonical units: km, kcal, kg, degC, ms, bpm, %, min. Display conversion to US units
happens in the payload layer, so the database is unit-stable even if the phone's
locale changes between exports.
"""

from __future__ import annotations

QTY = "HKQuantityTypeIdentifier"
CAT = "HKCategoryTypeIdentifier"

# HK identifier suffix -> (canonical name, canonical unit)
QUANTITY_TYPES: dict[str, tuple[str, str]] = {
    "HeartRate": ("heart_rate", "bpm"),
    "RestingHeartRate": ("resting_hr", "bpm"),
    "WalkingHeartRateAverage": ("walking_hr", "bpm"),
    "HeartRateVariabilitySDNN": ("hrv", "ms"),
    "HeartRateRecoveryOneMinute": ("hr_recovery", "bpm"),
    "RespiratoryRate": ("resp_rate", "breaths/min"),
    "OxygenSaturation": ("spo2", "%"),
    "AppleSleepingWristTemperature": ("wrist_temp", "degC"),
    "VO2Max": ("vo2max", "mL/min·kg"),
    "StepCount": ("steps", "count"),
    "DistanceWalkingRunning": ("distance_km", "km"),
    "FlightsClimbed": ("flights", "count"),
    "ActiveEnergyBurned": ("active_kcal", "kcal"),
    "BasalEnergyBurned": ("basal_kcal", "kcal"),
    "AppleExerciseTime": ("exercise_min", "min"),
    "AppleStandTime": ("stand_min", "min"),
    "BodyMass": ("weight_kg", "kg"),
    "WalkingSpeed": ("walking_speed", "km/hr"),
    "WalkingSteadiness": ("walking_steadiness", "%"),
}

BP_SYSTOLIC = QTY + "BloodPressureSystolic"
BP_DIASTOLIC = QTY + "BloodPressureDiastolic"
SLEEP = CAT + "SleepAnalysis"

SLEEP_STAGES = {
    "HKCategoryValueSleepAnalysisInBed": "inbed",
    "HKCategoryValueSleepAnalysisAsleep": "asleep",  # pre-iOS 16
    "HKCategoryValueSleepAnalysisAsleepUnspecified": "asleep",
    "HKCategoryValueSleepAnalysisAsleepCore": "core",
    "HKCategoryValueSleepAnalysisAsleepDeep": "deep",
    "HKCategoryValueSleepAnalysisAsleepREM": "rem",
    "HKCategoryValueSleepAnalysisAwake": "awake",
}

_LENGTH_TO_KM = {"km": 1.0, "m": 0.001, "mi": 1.609344, "ft": 0.0003048, "yd": 0.0009144, "cm": 1e-5}
_ENERGY_TO_KCAL = {"kcal": 1.0, "Cal": 1.0, "cal": 0.001, "kJ": 1 / 4.184, "J": 1 / 4184}
_MASS_TO_KG = {"kg": 1.0, "lb": 0.45359237, "g": 0.001, "st": 6.35029318}
_SPEED_TO_KMH = {"km/hr": 1.0, "mi/hr": 1.609344, "m/s": 3.6}


def normalize(suffix: str, value: float, unit: str) -> float | None:
    """Convert a value to the canonical unit for its type. None means 'skip it'."""
    name, canon = QUANTITY_TYPES[suffix]
    if canon == "km":
        f = _LENGTH_TO_KM.get(unit)
        return value * f if f else None
    if canon == "kcal":
        f = _ENERGY_TO_KCAL.get(unit)
        return value * f if f else None
    if canon == "kg":
        f = _MASS_TO_KG.get(unit)
        return value * f if f else None
    if canon == "km/hr":
        f = _SPEED_TO_KMH.get(unit)
        return value * f if f else None
    if canon == "degC":
        return (value - 32) * 5 / 9 if unit == "degF" else value
    if canon == "%":
        # Apple exports SpO2 as a fraction (0.97) with unit "%".
        return value * 100 if value <= 1.0 else value
    if canon == "min" and unit in ("s", "sec"):
        return value / 60
    if canon == "min" and unit in ("hr", "h"):
        return value * 60
    return value
