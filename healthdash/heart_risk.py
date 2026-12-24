"""
The American Heart Association's PREVENT estimate: the chance of a heart attack, stroke or
heart failure in the next 10 years.

This is the "base" model for total cardiovascular disease, from:
    Khan SS, et al. Development and Validation of the American Heart Association's PREVENT
    Equations. Circulation. 2024;149(6):430-449. (Supplemental Table S12A)

The calculator covers people aged 30 to 79 who have never had heart disease or a stroke.
Don't change the numbers below: they're the published ones (tests/test_labs.py checks them against published examples).
"""

import math

YOUNGEST = 30
OLDEST = 79
# The range of values the calculator was built for: (lowest, highest).
LIMITS = {"total_chol": (130, 320), "hdl": (20, 100), "systolic": (90, 200)}

WEIGHTS = {
    "female": {
        "constant": -3.307728, "age": 0.7939329, "non_hdl": 0.0305239, "hdl": -0.1606857,
        "sbp_under_110": -0.2394003, "sbp_over_110": 0.3600781, "diabetes": 0.8667604, "smoker": 0.5360739,
        "egfr_under_60": 0.6045917, "egfr_over_60": 0.0433769, "bp_meds": 0.3151672, "statin": -0.1477655,
        "treated_sbp": -0.0663612, "treated_non_hdl": 0.1197879, "age_non_hdl": -0.0819715,
        "age_hdl": 0.0306769, "age_sbp": -0.0946348, "age_diabetes": -0.27057, "age_smoker": -0.078715,
        "age_egfr": -0.1637806},
    "male": {
        "constant": -3.031168, "age": 0.7688528, "non_hdl": 0.0736174, "hdl": -0.0954431,
        "sbp_under_110": -0.4347345, "sbp_over_110": 0.3362658, "diabetes": 0.7692857, "smoker": 0.4386871,
        "egfr_under_60": 0.5378979, "egfr_over_60": 0.0164827, "bp_meds": 0.288879, "statin": -0.1337349,
        "treated_sbp": -0.0475924, "treated_non_hdl": 0.150273, "age_non_hdl": -0.0517874,
        "age_hdl": 0.0191169, "age_sbp": -0.1049477, "age_diabetes": -0.2251948, "age_smoker": -0.0895067,
        "age_egfr": -0.1543702},
}


def ten_year_risk(sex, age, total_chol, hdl, systolic, egfr, bp_meds, statin, diabetes, smoker):
    """
    Cholesterol in mg/dL; the last four are True/False. Returns the risk as a percentage, e.g. 14.7.
    """
    weights = WEIGHTS[sex]
    decades = (age - 55) / 10
    non_hdl = (total_chol - hdl) / 38.67 - 3.5   # the formula uses mmol/L
    hdl_part = (hdl / 38.67 - 1.3) / 0.3
    sbp_under = (min(systolic, 110) - 110) / 20
    sbp_over = (max(systolic, 110) - 130) / 20
    egfr_under = (min(egfr, 60) - 60) / -15
    egfr_over = (max(egfr, 60) - 90) / -15
    parts = {
        "constant": 1, "age": decades, "non_hdl": non_hdl, "hdl": hdl_part,
        "sbp_under_110": sbp_under, "sbp_over_110": sbp_over, "diabetes": diabetes, "smoker": smoker,
        "egfr_under_60": egfr_under, "egfr_over_60": egfr_over, "bp_meds": bp_meds, "statin": statin,
        "treated_sbp": bp_meds * sbp_over, "treated_non_hdl": statin * non_hdl, "age_non_hdl": decades * non_hdl,
        "age_hdl": decades * hdl_part, "age_sbp": decades * sbp_over, "age_diabetes": decades * diabetes,
        "age_smoker": decades * smoker, "age_egfr": decades * egfr_under,
    }
    total = sum(weights[name] * float(parts[name]) for name in weights)
    return 100 / (1 + math.exp(-total))
