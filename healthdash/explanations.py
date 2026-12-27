"""
The explanations behind the little "?" buttons on the dashboard.

Hover over a "?" on a computer, or tap it on a phone, and one of these appears.
Each one says, in plain words, what the thing next to it is telling you.

To change an explanation, edit the text here (English first, then Chinese).
The names on the left ("card_bp", "chart_sleep", ...) are how the page finds them;
don't change those unless you also change them in web/static/app.js.
"""

from healthdash.language import both

EXPLANATIONS = {
    # ---- Sections ---------------------------------------------------------------------
    "section_glance": both(
        "The six most useful numbers, each compared with your own usual so you can see what's changed. "
        "The small line on the right of each card is the last 30 days.",
        "最有用的六个数字，每个都和您自己平时的水平相比，方便看出变化。"
        "每张卡片右边的小折线是最近30天的走势。"),
    "section_goals": both(
        "For each daily goal: on how many days was it reached? Days with no data (Watch not worn, "
        "no blood pressure taken) are left out instead of counted as misses.",
        "每个每日目标在多少天里达成了。没有数据的日子（没戴手表、没量血压）不计入，也不算没达成。"),
    "section_trends": both(
        "How things have moved over time. Use the buttons to look at the last 30 days, 90 days, 6 months, "
        "year, everything, or any dates you choose. Your choice is remembered on this device. Hover over (or tap) a chart to see the exact numbers for a day.",
        "各项指标随时间的变化。用按钮切换最近30天、90天、半年、一年、全部，或自己选择日期。这台设备会记住您的选择。"
        "把鼠标放在图上（手机上点一下）可以看到某一天的具体数字。"),
    "section_insights": both(
        "Findings worked out from your own data. Each one waits until there's enough data to say "
        "something honest, and says how sure it is.",
        "根据您自己的数据得出的发现。每一项都要等数据足够才会下结论，并会注明有多大把握。"),

    # ---- "At a glance" cards ----------------------------------------------------------
    "card_bp": both(
        "Your average home blood pressure over the last 30 days. The top number (systolic) is the "
        "pressure while the heart beats; the bottom number (diastolic) is between beats. Under 120/80 "
        "is normal; 130/80 or above counts as high.",
        "最近30天在家测量的血压平均值。上面的数字（收缩压，俗称高压）是心脏跳动时的压力；"
        "下面的数字（舒张压，俗称低压）是两次心跳之间的压力。低于120/80为正常，130/80或以上属于高血压。"),
    "card_rhr": both(
        "Your heart rate when fully at rest, measured by the Watch (mostly while sleeping). Lower usually "
        "means a fitter heart. Most adults are between 60 and 100.",
        "完全休息时的心率，由手表测量（多在睡眠时）。通常越低说明心脏越健康。大多数成年人在每分钟60到100次之间。"),
    "card_hrv": both(
        "Heart-rate variability: the tiny changes in time between heartbeats. Higher usually means the "
        "body is well rested and less stressed. It jumps around day to day, so compare it with your own "
        "usual, not with other people.",
        "心率变异性（HRV）：每次心跳间隔的细微变化。通常越高说明身体休息得好、压力小。"
        "它每天波动很大，所以要和自己平时比，而不是和别人比。"),
    "card_sleep": both(
        "Average time actually asleep per night over the last week (not time in bed). Adults generally "
        "do best with 7 to 9 hours.",
        "最近一周每晚实际睡着的平均时间（不是躺在床上的时间）。成年人一般睡7到9小时最好。"),
    "card_steps": both(
        "Average steps per day over the last week, counted by the iPhone and the Watch (without counting "
        "the same steps twice).",
        "最近一周平均每天的步数，由手机和手表共同记录（同一步不会重复计算）。"),
    "card_exercise": both(
        "Minutes of brisk activity in the last 7 days (the green Exercise ring). Health guidelines suggest "
        "150 minutes a week, for example 30 minutes on 5 days.",
        "最近7天内较快速度活动的分钟数（手表上绿色的“锻炼”圆环）。"
        "健康指南建议每周150分钟，比如每周5天、每天30分钟。"),

    # ---- Goals ------------------------------------------------------------------------
    "goal_steps": both(
        "Days the step count reached the target. Walking more is one of the simplest ways to help blood "
        "pressure and heart health.",
        "步数达到目标的天数。多走路是对血压和心脏健康最简单有效的方法之一。"),
    "goal_exercise": both(
        "Days with at least the target minutes of brisk activity (the green Exercise ring on the Watch).",
        "较快速度活动达到目标分钟数的天数（手表上绿色的“锻炼”圆环）。"),
    "goal_sleep": both(
        "Nights with at least the target hours of actual sleep.",
        "实际睡眠时间达到目标小时数的夜晚。"),
    "goal_stand": both(
        "Days with at least the target number of hours in which you stood and moved for a minute "
        "(the blue Stand ring).",
        "达到目标站立小时数的天数：某个小时内站起来活动至少一分钟就算一个站立小时（手表上蓝色的“站立”圆环）。"),
    "goal_active_kcal": both(
        "Days you burned at least the target calories through movement (the red Move ring).",
        "通过活动消耗的热量达到目标的天数（手表上红色的“活动”圆环）。"),
    "goal_flights": both(
        "Days you climbed at least the target number of flights of stairs (one flight is about 10 feet up).",
        "爬楼层数达到目标的天数（一层约3米高）。"),
    "goal_bp": both(
        "Days the average of that day's blood pressure readings was under the target (both numbers). "
        "Only days with a reading count.",
        "当天血压读数的平均值低于目标（高压和低压都要低于目标）的天数。只计算有测量的日子。"),
    "goal_squares": both(
        "Each square is one day, oldest on the left. Green: goal reached. Dark: not reached. "
        "Dashed outline: no data that day. Hover over or tap a square to see that day's number.",
        "每个小方块代表一天，最左边是最早的一天。绿色：达成目标；深色：未达成；虚线框：当天没有数据。"
        "把鼠标放在方块上（或点一下）可以看到当天的数字。"),
    "goal_streak": both(
        "Streak: how many days in a row the goal has been reached up to now. Best: the longest run so far. "
        "Days with no data are skipped rather than breaking a streak.",
        "连续天数：到现在为止连续达成目标的天数。最长：目前为止最长的一次连续。没有数据的日子会跳过，不会中断连续。"),

    # ---- Trend charts -----------------------------------------------------------------
    "chart_bp": both(
        "Each dot is one sitting (readings taken within 10 minutes of each other, averaged). The solid "
        "lines are a running average, so one odd reading doesn't stand out too much. The dashed guide "
        "lines at 130 and 80 are where 'high' starts.",
        "每个点代表一次测量（10分钟内的几次读数取平均）。实线是滑动平均，这样个别异常读数不会太显眼。"
        "130和80处的虚线是高血压的起点。"),
    "chart_rhr": both(
        "Dots are single days; the line is the 7-day average. A line slowly going down over months "
        "usually means fitness is improving. A sudden jump for a few days can mean illness, poor sleep or stress.",
        "点是每天的数值，线是7天平均。几个月里慢慢下降通常说明体能在变好。"
        "几天内突然升高可能是生病、没睡好或压力大。"),
    "chart_hrv": both(
        "Dots are single days; the line is the 7-day average. Watch the line, not the dots: a line going "
        "up usually means better recovery.",
        "点是每天的数值，线是7天平均。看线，不要看单个点：线往上走通常说明恢复得更好。"),
    "chart_sleep": both(
        "Hours asleep each night, split by stage. Deep sleep helps the body recover; REM sleep is when most "
        "dreaming happens; Core (light) sleep is the rest. The guide line marks 7 hours.",
        "每晚睡眠的小时数，按阶段分开。深度睡眠帮助身体恢复；快速眼动睡眠是做梦最多的阶段；"
        "核心睡眠（浅睡）是其余部分。参考线标出7小时。"),
    "chart_steps": both(
        "Steps each day (or the daily average per week or month for long time ranges).",
        "每天的步数（时间范围较长时显示每周或每月的日平均）。"),

    # ---- Insights ---------------------------------------------------------------------
    "confidence_clear": both(
        "Clear pattern: very unlikely to be chance, and based on plenty of data.",
        "明确规律：基于足够多的数据，几乎不可能是巧合。"),
    "confidence_likely": both(
        "Likely pattern: probably real, but more data will confirm it. Worth watching.",
        "可能有规律：很可能是真的，但需要更多数据来确认，值得关注。"),
    "confidence_unclear": both(
        "No clear pattern yet: the difference is small enough that it could easily be chance.",
        "暂无明确规律：差异太小，很可能只是巧合。"),
    "insight_waiting": both(
        "These analyses need more data before they can say anything reliable. The bar shows how close "
        "each one is. They switch on by themselves as data comes in.",
        "这些分析需要更多数据才能得出可靠的结论。进度条显示还差多少。数据够了会自动出现。"),
}
