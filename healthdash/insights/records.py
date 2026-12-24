"""
Insights from things that are typed in: test reports (the Labs page) and medication dates (Profile).

These are extras. Each one returns None when nothing has been typed in for it, and then it isn't
shown at all, not even under "Unlocking as data comes in".

Someone has a blood test once or twice a year, which is far too few to look for patterns in. So
these say where a number stands, whether it changed by more than it normally wobbles, and what the
Watch and the cuff were showing around then. They don't claim that one caused the other.
"""

import pandas as pd

from healthdash import heart_risk, labs
from healthdash.analysis import (CONFIDENCE_TEXT, compare_groups, confidence_label, sittings_in_last, taking_on,
                                 with_sign)
from healthdash.insights.common import comparison_chart, finding, needs_setup, not_enough_data
from healthdash.language import both

LAB_RANGES = both(" Labs differ a little, so the range printed on the report comes first.",
                  "各家化验室的标准略有不同，请以报告上印的参考范围为准。")


def day_text(day):
    return both(day.strftime("%b %-d, %Y"), "{}年{}月{}日".format(day.year, day.month, day.day))


def history(rows):
    """A small list of dated results: rows of (day, text). Newest first, at most 6."""
    items = [{"label": day_text(day), "value": text} for day, text in rows]
    return {"kind": "history", "items": items[::-1][:6]}


def plain(text):
    """The same text in both languages (numbers and units)."""
    return both(text, text)


# ---------------------------------------------------------------------------------
# Before and after a medication change
# ---------------------------------------------------------------------------------
SETTLING_DAYS = 14      # blood pressure medicine takes a couple of weeks to show its full effect
DAYS_BEFORE = 60
DAYS_AFTER = 90
SITTINGS_EACH = 5


def medication_changes(person):
    """Every dated change, oldest first: {"day", "english", "chinese"}. Changes on one day count as one."""
    by_day = {}
    for medication in person.get("medications") or []:
        for field, english, chinese in [("end", "stopping {}", "停用{}"), ("start", "starting {}", "开始服用{}")]:
            if medication.get(field):
                words = by_day.setdefault(medication[field], [])
                words.append((english.format(medication["name"]), chinese.format(medication["name"])))
    changes = []
    for day in sorted(by_day):
        changes.append({"day": pd.Timestamp(day), "english": " and ".join(words[0] for words in by_day[day]),
                        "chinese": "、".join(words[1] for words in by_day[day])})
    return changes


def around_medication_change(data):
    sittings = data["sittings"]
    changes = medication_changes(data["person"])
    if not changes or len(sittings) == 0:
        return None
    best = None
    for index, change in enumerate(changes):
        day = change["day"]
        # Stay clear of the changes before and after this one, so only one thing changes at a time.
        first = day - pd.Timedelta(days=DAYS_BEFORE)
        last = day + pd.Timedelta(days=DAYS_AFTER)
        if index > 0:
            first = max(first, changes[index - 1]["day"] + pd.Timedelta(days=SETTLING_DAYS))
        if index + 1 < len(changes):
            last = min(last, changes[index + 1]["day"] - pd.Timedelta(days=1))
        before = sittings[(sittings["day"] >= first) & (sittings["day"] < day)]
        after = sittings[(sittings["day"] >= day + pd.Timedelta(days=SETTLING_DAYS)) & (sittings["day"] <= last)]
        if len(before) == 0:
            continue   # nothing to compare with
        enough = min(len(before), len(after)) >= SITTINGS_EACH
        if enough or best is None or not best["enough"]:
            best = {"change": change, "before": before, "after": after, "enough": enough}   # the latest that works
    if best is None:
        return None

    change, before, after = best["change"], best["before"], best["after"]
    when = day_text(change["day"])
    if not best["enough"]:
        return not_enough_data(min(len(before), len(after)), both(
            "{} on {}: {} sittings before and {} after (counted from two weeks after the change).".format(
                change["english"].capitalize(), when["en"], len(before), len(after)),
            "{}{}：之前有{}次测量，之后有{}次（从改药两周后算起）。".format(
                when["zh"], change["chinese"], len(before), len(after))))

    result = compare_groups(after["systolic"], before["systolic"])
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    amount = "{:.0f}".format(abs(result["diff"]))
    if confidence == "unclear":
        tone = "neutral"
        headline = both("No clear change in blood pressure after {}.".format(change["english"]),
                        "{}之后，血压没有明显变化。".format(change["chinese"]))
    else:
        lower = result["diff"] < 0
        tone = "good" if lower else "watch"
        headline = both("Top number about {} mmHg {} after {}.".format(amount, "lower" if lower else "higher",
                                                                       change["english"]),
                        "{}之后，高压{}约 {} mmHg。".format(change["chinese"], "低" if lower else "高", amount))
    detail = both(
        "Changed on {}. Up to {} days before: {:.0f}/{:.0f} ({} sittings). From {} to {} days after: {:.0f}/{:.0f} "
        "({}). Likely range of the difference: {} to {} mmHg. {}. In trials, one blood pressure medicine at a "
        "standard dose lowers the top number by about 9 mmHg on average. Weather, weight and salt can change over the "
        "same weeks too, so this isn't proof it was the medicine.".format(
            when["en"], DAYS_BEFORE, result["mean_b"], before["diastolic"].mean(), result["n_b"], SETTLING_DAYS,
            DAYS_AFTER, result["mean_a"], after["diastolic"].mean(), result["n_a"], with_sign(result["low"]),
            with_sign(result["high"]), CONFIDENCE_TEXT[confidence]["en"]),
        "改药日期：{}。之前最多{}天：{:.0f}/{:.0f}（{}次测量）。之后第{}到{}天：{:.0f}/{:.0f}（{}次）。"
        "差异的可能范围：{} 到 {} mmHg。{}。临床试验中，一种降压药用标准剂量平均能让高压下降约9 mmHg。"
        "同一段时间里天气、体重和吃盐多少也可能变化，所以这不能证明就是药的作用。".format(
            when["zh"], DAYS_BEFORE, result["mean_b"], before["diastolic"].mean(), result["n_b"], SETTLING_DAYS,
            DAYS_AFTER, result["mean_a"], after["diastolic"].mean(), result["n_a"], with_sign(result["low"]),
            with_sign(result["high"]), CONFIDENCE_TEXT[confidence]["zh"]))
    chart = comparison_chart([(both("After", "之后"), after["systolic"]),
                              (both("Before", "之前"), before["systolic"])], result)
    return finding(have=min(len(before), len(after)), confidence=confidence, tone=tone, headline=headline,
                   detail=detail, chart=chart)


# ---------------------------------------------------------------------------------
# 10-year heart risk
# ---------------------------------------------------------------------------------
LABS_TOO_OLD_DAYS = 2 * 365


def ten_year_heart_risk(data):
    if not any(labs.results_for(data, test) for test in ["total_chol", "hdl"]):
        return None
    person = data["person"]
    facts = person.get("health_facts") or {}

    if facts.get("heart_disease"):
        return finding(have=3, headline=both("Not worked out: this estimate is for people who haven't had heart disease.",
                                             "没有计算：这个估算只适用于没有得过心脏病或中风的人。"),
                       detail=both("After a heart attack, stroke or heart failure, the risk is already known to be higher, "
                                   "and treatment goals come from the doctor.",
                                   "得过心脏病、中风或心力衰竭后，风险本来就更高，治疗目标由医生来定。"))

    # Total cholesterol and HDL from the same report.
    totals = {row["day"]: row for row in labs.results_for(data, "total_chol")}
    pairs = [(totals[row["day"]], row) for row in labs.results_for(data, "hdl") if row["day"] in totals]
    kidneys = labs.egfr_results(data)
    missing = []
    if not person.get("birth_year"):
        missing.append(both("birth year (Profile)", "出生年份（个人资料）"))
    if person.get("sex") not in ("male", "female"):
        missing.append(both("sex (Profile)", "性别（个人资料）"))
    if not pairs:
        missing.append(both("total and HDL cholesterol from the same date", "同一天的总胆固醇和HDL"))
    if not kidneys:
        missing.append(both("creatinine or eGFR", "肌酐或eGFR"))
    if any(facts.get(question) is None for question in labs.HEALTH_FACTS):
        missing.append(both("the four yes/no questions", "四个是/否问题"))
    if missing:
        in_profile = all("Profile" in item["en"] for item in missing)
        return needs_setup(both("Still needed: " + ", ".join(item["en"] for item in missing) + ".",
                                "还需要：" + "、".join(item["zh"] for item in missing) + "。"),
                           page="profile" if in_profile else "labs")

    total, hdl = pairs[-1]
    kidney = kidneys[-1]
    oldest = min(total["day"], kidney["day"])
    if (data["today"] - oldest).days > LABS_TOO_OLD_DAYS:
        return needs_setup(both("The latest cholesterol or kidney numbers are over two years old. Add newer ones.",
                                "最近的胆固醇或肾功能结果已超过两年，请补充新的结果。"), page="labs")
    last_90 = sittings_in_last(data, 90)
    if len(last_90) < 3:
        return not_enough_data(len(last_90), both("Also needs 3 blood pressure sittings in the last 90 days.",
                                                  "还需要最近90天内有3次血压测量。"))

    age = data["today"].year - person["birth_year"]
    systolic = last_90["systolic"].mean()
    outside = None
    if not heart_risk.YOUNGEST <= age <= heart_risk.OLDEST:
        outside = both("it covers ages 30 to 79", "它只适用于30到79岁")
    for name, value, label in [("total_chol", total["value"], both("total cholesterol", "总胆固醇")),
                               ("hdl", hdl["value"], both("HDL", "HDL")),
                               ("systolic", systolic, both("blood pressure", "血压"))]:
        low, high = heart_risk.LIMITS[name]
        if outside is None and not low <= value <= high:
            outside = both("the {} is outside the range it was built for".format(label["en"]),
                           "{}超出了它适用的范围".format(label["zh"]))
    if outside:
        return finding(have=len(last_90), headline=both("Not worked out: {}.".format(outside["en"]),
                                                        "没有计算：{}。".format(outside["zh"])),
                       detail=both("The calculator (PREVENT) isn't reliable outside the group it was made from. "
                                   "The doctor can judge the risk in other ways.",
                                   "这个计算器（PREVENT）对研究范围以外的人不可靠，医生可以用其他方法判断风险。"))

    on_bp_medicine = any(taking_on(medication, data["today"]) for medication in person.get("medications") or [])
    risk = heart_risk.ten_year_risk(
        sex=person["sex"], age=age, total_chol=total["value"], hdl=hdl["value"], systolic=systolic,
        egfr=kidney["value"], bp_meds=on_bp_medicine, statin=bool(facts["statin"]), diabetes=bool(facts["diabetes"]),
        smoker=bool(facts["smoker"]))
    # 7.5% is where the 2025 US blood pressure guideline suggests treating from 130/80.
    tone = "watch" if risk >= 7.5 else "neutral"
    medicine = both("on blood pressure medicine" if on_bp_medicine else "no blood pressure medicine",
                    "正在吃降压药" if on_bp_medicine else "没有吃降压药")
    return finding(
        have=len(last_90), tone=tone,
        headline=both("About {:.1f}% chance of a heart attack, stroke or heart failure in the next 10 years.".format(risk),
                      "未来10年发生心脏病发作、中风或心力衰竭的可能性约为 {:.1f}%。".format(risk)),
        detail=both(
            "Worked out with PREVENT, the American Heart Association's calculator. Used: age {}, your {:.0f} average top "
            "number over 90 days ({}), total cholesterol {} and HDL {} ({}), eGFR {:.0f} ({}), and the yes/no answers "
            "on the Labs page. US guidelines use 7.5% as one of the points for deciding about treatment at 130/80 or "
            "above. The calculator was made with clinic readings, and home readings often run a little lower. It "
            "describes groups of similar people, not you exactly.".format(
                age, systolic, medicine["en"], total["text"], hdl["text"], day_text(total["day"])["en"],
                kidney["value"], day_text(kidney["day"])["en"]),
            "用美国心脏协会的 PREVENT 计算器估算。用到的数据：年龄{}岁，最近90天平均高压 {:.0f}（{}），总胆固醇 {}、HDL {}"
            "（{}），eGFR {:.0f}（{}），以及化验页面上的是/否回答。血压在130/80或以上时，美国指南把7.5%作为决定是否治疗的"
            "参考点之一。这个计算器是用诊所血压建立的，在家测量的血压往往略低。它描述的是情况相似的人群，不是对您个人的准确预测。".format(
                age, systolic, medicine["zh"], total["text"], hdl["text"], day_text(total["day"])["zh"],
                kidney["value"], day_text(kidney["day"])["zh"])))


# ---------------------------------------------------------------------------------
# Kidneys
# ---------------------------------------------------------------------------------
def kidneys(data):
    urine = labs.results_for(data, "uacr")
    filtering = labs.egfr_results(data)
    if not urine and not filtering:
        return None
    english, chinese, tone = [], [], "good"
    if urine:
        value = urine[-1]["value"]
        if value < 30:
            english.append("Urine albumin is in the normal range ({}).".format(urine[-1]["text"]))
            chinese.append("尿白蛋白在正常范围内（{}）。".format(urine[-1]["text"]))
        else:
            tone = "watch"
            level = both("raised", "偏高") if value < 300 else both("very high", "很高")
            english.append("Urine albumin is {} ({}).".format(level["en"], urine[-1]["text"]))
            chinese.append("尿白蛋白{}（{}）。".format(level["zh"], urine[-1]["text"]))
    if filtering:
        value = filtering[-1]["value"]
        if value >= 60:
            english.append("Kidney filtering (eGFR) is {:.0f}, above the cut-off of 60.".format(value))
            chinese.append("肾小球滤过率（eGFR）为 {:.0f}，高于60的界线。".format(value))
        else:
            tone = "watch"
            english.append("Kidney filtering (eGFR) is {:.0f}, below the cut-off of 60.".format(value))
            chinese.append("肾小球滤过率（eGFR）为 {:.0f}，低于60的界线。".format(value))

    # One line per report: the kidney numbers next to the blood pressure at the time.
    by_day = {}
    for row in urine:
        by_day.setdefault(row["day"], []).append("UACR " + row["text"])
    for row in filtering:
        by_day.setdefault(row["day"], []).append("eGFR {:.0f}".format(row["value"]))
    rows = []
    for day in sorted(by_day):
        text = " · ".join(by_day[day])
        pressure = pressure_before(data, day)
        rows.append((day, both(text + (" · BP " + pressure if pressure else ""),
                               text + (" · 血压 " + pressure if pressure else ""))))
    detail = both(
        "High blood pressure strains the kidneys, and struggling kidneys raise blood pressure, so they're worth watching "
        "together. BP is the home average over the 90 days before each test. Under 30 mg/g of urine albumin counts as "
        "normal, but it can easily be double or half the next time, so doctors repeat a high one before drawing "
        "conclusions. An eGFR under 60 matters when it lasts 3 months or more." + LAB_RANGES["en"],
        "高血压会损伤肾脏，肾脏不好又会让血压升高，所以值得放在一起看。血压是每次化验前90天在家测量的平均值。尿白蛋白/肌酐比值低于"
        "30 mg/g为正常，但下一次可能差一倍，所以偏高时医生会复查再下结论。eGFR低于60并持续3个月以上才有意义。" + LAB_RANGES["zh"])
    return finding(have=len(by_day), tone=tone, headline=both(" ".join(english), "".join(chinese)), detail=detail,
                   chart=history(rows))


def pressure_before(data, day):
    """'132/84': the home average over the 90 days up to this day (None with under 3 sittings)."""
    sittings = data["sittings"]
    if len(sittings) == 0:
        return None
    around = sittings[(sittings["day"] > day - pd.Timedelta(days=90)) & (sittings["day"] <= day)]
    if len(around) < 3:
        return None
    return "{:.0f}/{:.0f}".format(around["systolic"].mean(), around["diastolic"].mean())


# ---------------------------------------------------------------------------------
# Blood sugar, next to the 12 weeks before it
# ---------------------------------------------------------------------------------
WEEKS_BEFORE = 12   # HbA1c reflects roughly the last 8 to 12 weeks


def blood_sugar(data):
    # HbA1c says more, so it's used when there is one.
    test = "hba1c" if labs.results_for(data, "hba1c") else "fasting_glucose"
    results = labs.results_for(data, test)
    if not results:
        return None
    name = labs.LAB_TESTS[test]["label"]
    raised, diabetes_range = (5.7, 6.5) if test == "hba1c" else (100, 126)
    latest = results[-1]
    # Compare the number as it's printed (rounded), not a long decimal left over from converting units.
    value = round(latest["value"], labs.LAB_TESTS[test]["decimals"])
    if value < raised:
        level, tone = both("in the normal range", "在正常范围内"), "good"
    elif value < diabetes_range:
        level, tone = both("in the prediabetes range", "在糖尿病前期范围内"), "watch"
    else:
        level, tone = both("in the diabetes range", "在糖尿病范围内"), "watch"

    lifestyle = lifestyle_before(data, latest["day"])
    english = "{} is {}: {}.".format(name["en"], latest["text"], level["en"])
    chinese = "{}为 {}，{}。".format(name["zh"], latest["text"], level["zh"])
    detail_english = "In the {} weeks before this test: {}.".format(WEEKS_BEFORE, lifestyle["en"] or "no Watch data")
    detail_chinese = "这次化验前的{}周：{}。".format(WEEKS_BEFORE, lifestyle["zh"] or "没有手表数据")
    if len(results) > 1:
        earlier = results[-2]
        change = latest["value"] - earlier["value"]
        enough = abs(change) >= (0.5 if test == "hba1c" else 0.15 * earlier["value"])
        if enough:
            english += " {} since the last test.".format("Up" if change > 0 else "Down")
            chinese += "比上次{}。".format("升高了" if change > 0 else "下降了")
        else:
            english += " About the same as last time."
            chinese += "和上次差不多。"
        before = lifestyle_before(data, earlier["day"])
        if before["en"]:
            detail_english += " Before the earlier test ({}): {}.".format(day_text(earlier["day"])["en"], before["en"])
            detail_chinese += "再上一次化验（{}）之前：{}。".format(day_text(earlier["day"])["zh"], before["zh"])
    detail_english += (" Walking programs lower HbA1c by about half a point in people with type 2 diabetes. With so few "
                       "tests, this can't show what caused a change. A raised result needs a second test to confirm it.")
    detail_chinese += ("对2型糖尿病患者来说，坚持走路平均能让糖化血红蛋白下降约0.5个百分点。化验次数这么少，看不出变化的原因。"
                       "结果偏高时需要复查确认。")
    return finding(have=len(results), tone=tone, headline=both(english, chinese),
                   detail=both(detail_english + LAB_RANGES["en"], detail_chinese + LAB_RANGES["zh"]),
                   chart=history([(row["day"], plain(row["text"])) for row in results]))


def lifestyle_before(data, day):
    """'6,200 steps a day, 6.9 h sleep, resting heart rate 64': averages for the weeks before a test."""
    daily = data["daily"]
    english, chinese = [], []
    if len(daily):
        weeks = daily[(daily.index > day - pd.Timedelta(weeks=WEEKS_BEFORE)) & (daily.index <= day)]
        for column, divide, english_text, chinese_text in [
                ("steps", 1, "{:,.0f} steps a day", "每天{:,.0f}步"),
                ("sleep_min", 60, "{:.1f} h of sleep", "睡眠{:.1f}小时"),
                ("resting_hr", 1, "resting heart rate {:.0f}", "静息心率{:.0f}")]:
            if column in weeks and weeks[column].notna().sum() >= 14:
                average = weeks[column].mean() / divide
                english.append(english_text.format(average))
                chinese.append(chinese_text.format(average))
    return both(", ".join(english), "、".join(chinese))


# ---------------------------------------------------------------------------------
# Cholesterol
# ---------------------------------------------------------------------------------
def cholesterol(data):
    results = labs.results_for(data, "ldl")
    if not results:
        return None
    latest = results[-1]
    level, tone = both("very high", "很高"), "watch"
    for limit, words, limit_tone in [(100, both("in the ideal range", "理想"), "good"),
                                     (130, both("near ideal", "接近理想"), "neutral"),
                                     (160, both("borderline high", "临界偏高"), "watch"),
                                     (190, both("high", "偏高"), "watch")]:
        if round(latest["value"]) < limit:
            level, tone = words, limit_tone
            break
    english = "LDL cholesterol is {}: {}.".format(latest["text"], level["en"])
    chinese = "LDL（“坏”胆固醇）为 {}：{}。".format(latest["text"], level["zh"])
    if len(results) > 1:
        change = (latest["value"] / results[-2]["value"] - 1) * 100
        if abs(change) >= 25:
            english += " {} {:.0f}% since the last test.".format("Up" if change > 0 else "Down", abs(change))
            chinese += "比上次{}了{:.0f}%。".format("升高" if change > 0 else "下降", abs(change))
        else:
            english += " No real change since the last test."
            chinese += "和上次相比没有实质变化。"
    detail = both(
        "LDL moves by about 9% from one test to the next with nothing going on, so a change under roughly 25% can be "
        "chance. These levels are for the general public: someone with diabetes, heart disease or a high 10-year risk is "
        "usually given a lower goal by the doctor.",
        "即使什么都没变，LDL每次化验也会有约9%的波动，所以变化小于25%左右可能只是巧合。这些标准适用于一般人群："
        "有糖尿病、心脏病或10年风险较高的人，医生通常会定更低的目标。")
    return finding(have=len(results), tone=tone, headline=both(english, chinese), detail=detail,
                   chart=history([(row["day"], plain(row["text"])) for row in results]))


def lipoprotein_a(data):
    result, high = labs.latest(data, "lpa_nmol"), 125
    if result is None:
        result, high = labs.latest(data, "lpa_mg"), 50
    if result is None:
        return None
    if result["value"] >= high:
        tone = "watch"
        headline = both("Lp(a) is high ({}), which adds to heart risk over a lifetime.".format(result["text"]),
                        "脂蛋白(a)偏高（{}），会增加一生的心脏病风险。".format(result["text"]))
    else:
        tone = "good"
        headline = both("Lp(a) isn't in the high range ({}).".format(result["text"]),
                        "脂蛋白(a)不属于偏高（{}）。".format(result["text"]))
    detail = both(
        "Lp(a) is a cholesterol particle that is mostly inherited. It counts as high from 125 nmol/L or 50 mg/dL. "
        "Lifestyle hardly changes it, so testing once as an adult is usually enough. If it's high, the doctor may be "
        "stricter about LDL and blood pressure, and close relatives may want to test too.",
        "脂蛋白(a)是一种主要由遗传决定的胆固醇颗粒，125 nmol/L或50 mg/dL以上算偏高。生活方式对它影响很小，"
        "所以成年后查一次通常就够了。如果偏高，医生可能会对LDL和血压要求更严，近亲也可以考虑检查。")
    return finding(have=1, tone=tone, headline=headline, detail=detail)


# ---------------------------------------------------------------------------------
# Hemoglobin, thyroid and inflammation, next to resting heart rate
# ---------------------------------------------------------------------------------
def heart_rate_and_blood_tests(data):
    sex = data["person"].get("sex")
    found = []        # what's out of range: (English, Chinese, does it push the heart rate up +1 or down -1?)
    days = []
    rows = {}
    for test in ["hemoglobin", "tsh", "crp"]:
        result = labs.latest(data, test)
        if result is None:
            continue
        days.append(result["day"])
        rows.setdefault(result["day"], []).append((labs.LAB_TESTS[test]["label"], result["text"]))
        value = result["value"]
        # The World Health Organization's cut-off for anemia: 13 for men, 12 for women.
        if test == "hemoglobin" and value < (13 if sex == "male" else 12):
            found.append(("low hemoglobin", "血红蛋白偏低", 1))
        if test == "tsh" and value < 0.4:
            found.append(("low TSH (an overactive thyroid)", "TSH偏低（甲状腺功能亢进）", 1))
        if test == "tsh" and value > 4.5:
            found.append(("high TSH (an underactive thyroid)", "TSH偏高（甲状腺功能减退）", -1))
        if test == "crp" and value >= 10:
            found.append(("high CRP (inflammation or infection)", "CRP偏高（炎症或感染）", 1))
    if not days:
        return None

    # Resting heart rate in the 2 weeks either side of the newest test, against the 2 months before that.
    day = max(days)
    shift = None
    daily = data["daily"]
    if "resting_hr" in daily:
        rate = daily["resting_hr"].dropna()
        two_weeks = pd.Timedelta(days=14)
        around = rate[(rate.index >= day - two_weeks) & (rate.index <= day + two_weeks)]
        before = rate[(rate.index < day - two_weeks) & (rate.index >= day - pd.Timedelta(days=74))]
        if len(around) >= 7 and len(before) >= 14:
            shift = around.mean() - before.mean()

    moved = shift is not None and abs(shift) >= 3
    matching = [item for item in found if moved and (shift > 0) == (item[2] > 0)]
    if moved:
        moved_text = both("Resting heart rate was {:.0f} bpm {} than usual around this test".format(
                              abs(shift), "higher" if shift > 0 else "lower"),
                          "这次化验前后，静息心率比平时{}约 {:.0f} 次/分".format("高" if shift > 0 else "低", abs(shift)))
    if matching:
        headline = both("{}. {} can do that.".format(
                            moved_text["en"], " and ".join(item[0] for item in matching)[0].upper()
                            + " and ".join(item[0] for item in matching)[1:]),
                        "{}，{}可能是原因之一。".format(moved_text["zh"], "、".join(item[1] for item in matching)))
    elif found:
        headline = both("Outside the usual range: {}.".format(", ".join(item[0] for item in found)),
                        "超出常见范围：{}。".format("、".join(item[1] for item in found)))
    elif moved:
        headline = both(moved_text["en"] + ", and these tests don't explain it.",
                        moved_text["zh"] + "，这些化验结果没有给出解释。")
    else:
        headline = both("Nothing in these tests that would change the resting heart rate.",
                        "这些化验中没有会影响静息心率的异常。")
    if shift is None:
        compared = both("There isn't enough resting heart rate data around the test to compare.",
                        "化验前后的静息心率数据不够，无法比较。")
    else:
        compared = both("Resting heart rate in the 2 weeks either side of the test was {} bpm compared with the 2 months "
                        "before.".format(with_sign(shift, 1)),
                        "化验前后两周的静息心率与之前两个月相比：{} 次/分。".format(with_sign(shift, 1)))
    detail = both(
        compared["en"] + " Low hemoglobin, an overactive thyroid and inflammation tend to raise the heart rate; an "
        "underactive thyroid tends to lower it. Many other things do too, so treat this as something to ask the doctor."
        + LAB_RANGES["en"],
        compared["zh"] + "血红蛋白低、甲状腺功能亢进和炎症往往会让心率升高；甲状腺功能减退往往会让心率降低。"
        "其他原因也很多，所以请把这当作可以问医生的问题。" + LAB_RANGES["zh"])
    chart_rows = []
    for test_day in sorted(rows):
        chart_rows.append((test_day, both(" · ".join(label["en"] + " " + text for label, text in rows[test_day]),
                                          " · ".join(label["zh"] + " " + text for label, text in rows[test_day]))))
    return finding(have=len(rows), tone="watch" if found else "neutral", headline=headline, detail=detail,
                   chart=history(chart_rows))
