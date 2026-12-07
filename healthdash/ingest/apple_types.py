"""
Translating Apple Health's names and units into ours.

Apple calls heart rate "HKQuantityTypeIdentifierHeartRate". We call it "heart_rate".
Apple may record distance in miles or kilometers depending on the phone's settings;
we always store kilometers (and convert to miles only when showing it). That way the
database never mixes units.

To start tracking a new kind of Apple Health measurement, add a line to
QUANTITY_TYPES below. (Anything not listed is still saved under Apple's own name.)
"""

# Apple's prefixes for the two kinds of records.
QUANTITY_PREFIX = "HKQuantityTypeIdentifier"
CATEGORY_PREFIX = "HKCategoryTypeIdentifier"

BP_SYSTOLIC = QUANTITY_PREFIX + "BloodPressureSystolic"
BP_DIASTOLIC = QUANTITY_PREFIX + "BloodPressureDiastolic"
SLEEP = CATEGORY_PREFIX + "SleepAnalysis"

# Apple name (without the prefix)  ->  (our name, the unit we store it in)
QUANTITY_TYPES = {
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

# Apple's sleep values -> our short stage names.
SLEEP_STAGES = {
    "HKCategoryValueSleepAnalysisInBed": "inbed",
    "HKCategoryValueSleepAnalysisAsleep": "asleep",              # older iPhones
    "HKCategoryValueSleepAnalysisAsleepUnspecified": "asleep",
    "HKCategoryValueSleepAnalysisAsleepCore": "core",
    "HKCategoryValueSleepAnalysisAsleepDeep": "deep",
    "HKCategoryValueSleepAnalysisAsleepREM": "rem",
    "HKCategoryValueSleepAnalysisAwake": "awake",
}

# How to turn each unit Apple might use into the unit we store.
# (the unit we store, the unit Apple used) -> multiply by this number
MULTIPLY = {
    ("km", "km"): 1.0, ("km", "m"): 0.001, ("km", "mi"): 1.609344, ("km", "ft"): 0.0003048,
    ("km", "yd"): 0.0009144, ("km", "cm"): 0.00001,
    ("kcal", "kcal"): 1.0, ("kcal", "Cal"): 1.0, ("kcal", "cal"): 0.001, ("kcal", "kJ"): 1 / 4.184,
    ("kcal", "J"): 1 / 4184,
    ("kg", "kg"): 1.0, ("kg", "lb"): 0.45359237, ("kg", "g"): 0.001, ("kg", "st"): 6.35029318,
    ("km/hr", "km/hr"): 1.0, ("km/hr", "mi/hr"): 1.609344, ("km/hr", "m/s"): 3.6,
    ("min", "min"): 1.0, ("min", "s"): 1 / 60, ("min", "hr"): 60.0,
}


def convert(apple_name, value, apple_unit):
    """
    Convert one measurement into the unit we store.
    Returns None if the unit is one we don't recognise (the value is then skipped).
    """
    our_name, our_unit = QUANTITY_TYPES[apple_name]

    if our_unit == "degC":
        if apple_unit == "degF":
            return (value - 32) * 5 / 9
        return value

    if our_unit == "%":
        # Apple stores blood oxygen as a fraction (0.97) even though the unit says "%".
        if value <= 1.0:
            return value * 100
        return value

    if (our_unit, apple_unit) in MULTIPLY:
        return value * MULTIPLY[(our_unit, apple_unit)]

    if our_unit in ("km", "kcal", "kg", "km/hr"):
        return None  # a unit we can't convert: skip rather than store a wrong number

    return value  # bpm, ms, counts, ...: no conversion needed
