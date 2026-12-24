"""
Insights from the standing-up check and the Watch's own health alerts.

Like the ones in records.py, these return None, and stay hidden, when there's nothing to show.
"""

import pandas as pd

from healthdash.insights.common import finding
from healthdash.insights.records import day_text, history, plain
from healthdash.language import both
from healthdash.standing import BIG_DROP_BOTTOM, BIG_DROP_TOP
from healthdash.watch_alerts import ALERTS, by_type

RECENT_DAYS = 180   # an alert older than this is still listed, but no longer marked as something to watch


def standing_up(data):
    checks = data["checks"]
    if not checks:
        return None
    last = checks[-1]
    flagged = [check for check in checks if check["flagged"]]
    standing = last["one"] or last["three"]
    if last["big_drop"]:
        lowest = {"top": max(last["drop_top"], 0), "bottom": max(last["drop_bottom"], 0)}
        headline = both(
            "Blood pressure fell by {top:.0f} (top) and {bottom:.0f} (bottom) on standing up. That's a big drop: "
            "tell the doctor.".format(**lowest),
            "站起来后，高压下降 {top:.0f}，低压下降 {bottom:.0f}。降幅较大，请告诉医生。".format(**lowest))
    elif last["dizzy"]:
        headline = both("Dizzy on standing up in the latest check. Tell the doctor, even without a big drop.",
                        "最近一次检查站起来时头晕。即使血压没有大幅下降，也请告诉医生。")
    else:
        headline = both("No big drop on standing up in the latest check ({} to {}).".format(last["sitting"], standing),
                        "最近一次检查，站起来后血压没有大幅下降（{} → {}）。".format(last["sitting"], standing))
    detail = both(
        "Checks with a big drop or dizziness: {} of {}. A big drop means the top number falls {} or more, or the bottom "
        "number {} or more, within 3 minutes of standing. In older adults this goes with more falls. Starting from "
        "sitting can miss a drop that shows after lying down, so a doctor may repeat it that way. Standing up slowly "
        "helps. Don't stop or change a medicine because of this without asking the doctor.".format(
            len(flagged), len(checks), BIG_DROP_TOP, BIG_DROP_BOTTOM),
        "共检查{1}次，其中{0}次降幅较大或感到头晕。“降幅较大”指站起后3分钟内，高压下降{2}或以上，或低压下降{3}或以上。"
        "对老年人来说，这与更容易跌倒有关。从坐姿开始测，可能漏掉躺下后站起才出现的下降，医生可能会让您躺着再测。"
        "起身慢一些会有帮助。没有问过医生，请不要因此自行停药或改药。".format(
            len(flagged), len(checks), BIG_DROP_TOP, BIG_DROP_BOTTOM))
    rows = []
    for check in checks:
        numbers = " → ".join(text for text in [check["sitting"], check["one"], check["three"]] if text)
        rows.append((check["ts"], both(numbers + " · dizzy", numbers + " · 头晕") if check["dizzy"] else plain(numbers)))
    return finding(have=len(checks), headline=headline, detail=detail, chart=history(rows),
                   tone="watch" if last["flagged"] else "good")


# What each alert means, for "How this was worked out".
MEANING = {
    "IrregularHeartRhythmEvent": both(
        "Irregular rhythm can be a sign of atrial fibrillation, which raises the risk of stroke and can be treated. In the "
        "Apple Heart Study, 84% of the repeat alerts checked against a heart monitor were atrial fibrillation.",
        "心律不齐可能是心房颤动（房颤）的迹象。房颤会增加中风风险，但可以治疗。"
        "在苹果心脏研究中，与心电监测对照的再次提醒里，84%确实是房颤。"),
    "SleepApneaEvent": both(
        "Sleep apnea means breathing keeps stopping during sleep. It can raise blood pressure, and a sleep test confirms it.",
        "睡眠呼吸暂停是指睡觉时呼吸反复停顿。它会让血压升高，需要做睡眠监测来确认。"),
    "HypertensionEvent": both(
        "This alert comes from the Watch's pulse sensor, not a cuff. The cuff readings here are the better guide.",
        "这个提醒来自手表的脉搏传感器，不是袖带测量。请以这里的血压计读数为准。"),
    "LowHeartRateEvent": both(
        "The heart rate stayed under the limit set on the Watch. That can be normal in fit people, or come from some "
        "blood pressure medicines (such as beta blockers).",
        "心率持续低于手表上设定的下限。体能好的人可能是正常的，也可能是某些降压药（如β受体阻滞剂）引起的。"),
    "HighHeartRateEvent": both(
        "The heart rate went over the limit set on the Watch while seeming to be still. Fever, stress, coffee or a heart "
        "rhythm problem can all do this.",
        "在看起来没有活动时，心率超过了手表上设定的上限。发烧、压力、咖啡或心律问题都可能引起。"),
}


def alerts_from_the_watch(data):
    groups = by_type(data["alerts"])
    if not groups:
        return None
    total = len(data["alerts"])
    start = data["today"] - pd.Timedelta(days=RECENT_DAYS)
    is_recent = any(times[-1] >= start for _, times in groups)
    # Lead with the most important type; a recent one goes before an old one.
    lead, times = sorted(groups, key=lambda group: group[1][-1] < start)[0]
    when = day_text(times[-1])
    headline = both("{}: {}, most recently on {}.".format(
                        ALERTS[lead]["en"], "1 alert" if len(times) == 1 else "{} alerts".format(len(times)), when["en"]),
                    "{}：共{}次提醒，最近一次是{}。".format(ALERTS[lead]["zh"], len(times), when["zh"]))
    if is_recent:
        headline = both(headline["en"] + " Worth telling the doctor.", headline["zh"] + "建议告诉医生。")
    english = [MEANING[name]["en"] for name, _ in groups]
    chinese = [MEANING[name]["zh"] for name, _ in groups]
    english.append("An alert isn't a diagnosis, and no alert doesn't rule anything out: the Watch only gives the ones "
                   "switched on, and doesn't check all the time. With chest pain, fainting or trouble breathing, call "
                   "emergency services.")
    chinese.append("提醒不是诊断；没有提醒也不代表没有问题：手表只会发出已打开的提醒，也不是一直在检测。"
                   "如果有胸痛、晕倒或呼吸困难，请立刻拨打急救电话。")
    items = [{"label": ALERTS[name], "value": dates_text(times)} for name, times in groups]
    return finding(have=total, headline=headline, detail=both(" ".join(english), "".join(chinese)),
                   tone="watch" if is_recent else "neutral", chart={"kind": "history", "items": items})


def dates_text(times, most=4):
    """The latest dates, newest first: 'Dec 3, 2026 · Nov 1, 2026 · 2 earlier'."""
    days = [day_text(time) for time in times[::-1][:most]]
    english, chinese = [day["en"] for day in days], [day["zh"] for day in days]
    if len(times) > most:
        english.append("{} earlier".format(len(times) - most))
        chinese.append("更早{}次".format(len(times) - most))
    return both(" · ".join(english), " · ".join(chinese))
