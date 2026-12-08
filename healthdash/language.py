"""
Two languages: English and Simplified Chinese (简体中文).

Every piece of text the dashboard shows is written in both languages, right next to
each other, as a small dictionary:

    both("Steps", "步数")    ->    {"en": "Steps", "zh": "步数"}

The page shows whichever language is picked with the "English | 中文" switch.
To fix a translation, find the English sentence in the code and edit the Chinese
next to it. (The doctor's report and the PDF stay in English: they're for the doctor.)

This file also has the few word lists and number formats that differ between the two.
"""


def both(english, chinese):
    """A piece of text in both languages."""
    return {"en": english, "zh": chinese}


# ---------------------------------------------------------------------------------
# Words used in many places
# ---------------------------------------------------------------------------------
# Blood pressure categories (American Heart Association). analysis.bp_category gives
# the English name; this gives the Chinese one.
BP_CATEGORY_CHINESE = {
    "Normal": "正常",
    "Elevated": "偏高",
    "Stage 1 high": "1级高血压",
    "Stage 2 high": "2级高血压",
    "Severe range": "严重偏高",
}


def bp_category_both(english_label):
    """'Stage 1 high' -> {"en": "Stage 1 high", "zh": "1级高血压"}"""
    return both(english_label, BP_CATEGORY_CHINESE.get(english_label, english_label))


# How sure we are about a pattern (see analysis.confidence_label).
CONFIDENCE_TEXT = {
    "clear": both("Clear pattern", "明确规律"),
    "likely": both("Likely pattern, worth watching", "可能有规律，值得关注"),
    "unclear": both("No clear pattern yet", "暂无明确规律"),
}

MONTHS_CHINESE = ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"]


# ---------------------------------------------------------------------------------
# Numbers and times, written the Chinese way
# ---------------------------------------------------------------------------------
def hours_and_minutes_chinese(minutes):
    """445 -> '7小时25分'"""
    if minutes is None or minutes != minutes:   # missing (a missing number isn't equal to itself)
        return "–"
    minutes = int(round(minutes))
    return "{}小时{:02d}分".format(minutes // 60, minutes % 60)


def clock_time_chinese(minutes_from_midnight):
    """-30 -> '23:30' (Chinese usually writes times on a 24-hour clock)"""
    minutes = int(round(minutes_from_midnight)) % 1440
    return "{}:{:02d}".format(minutes // 60, minutes % 60)


def month_chinese(timestamp):
    """A date in November -> '11月'"""
    return MONTHS_CHINESE[timestamp.month - 1]
