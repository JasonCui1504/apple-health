"""
The doctor report.

It always has the same first eight sections, in the same order, with the same rows. A row
with no data shows "–" instead of disappearing, so every report looks the same:

    Page 1   1. Home blood pressure          (fixed table: last 30 days vs last 90 days)
             2. Blood pressure, last 90 days (chart with fixed axes, 60–180 mmHg)
             3. Heart and fitness            4. Sleep and activity   (side by side)
    Page 2   5. Patterns to discuss          (at most 5, the clearest findings)
             6. Blood pressure month by month (the last 6 calendar months)
             7. Everything checked           (every blood pressure and heart analysis, always all 15)
    Page 3+  8. Blood pressure log, last 30 days (every reading)
    Last     9. Test results, medication dates, standing-up checks, Watch alerts (only if there are any)

build_report(data, insights) collects the numbers (a plain dictionary).
make_pdf(report) draws the PDF. The on-screen preview draws the same dictionary.

In front of all that comes the one-page visit summary, if the report has one: report["summary"], made
by visit.py. make_pdf(report, only_summary=True) draws just that page.

The PDF has no creation date or random ID inside it, so the same data always produces
exactly the same file.
"""

import io
import json
import re

import pandas as pd
from reportlab.graphics.shapes import Circle, Drawing, Line, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (KeepInFrame, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from healthdash import labs
from healthdash.analysis import bp_category, clock_time, hours_and_minutes, recent, sittings_in_last, taking_on
from healthdash.watch_alerts import ALERTS, by_type

KG_TO_LB = 2.20462
MISSING = "–"
MAX_PATTERNS = 5
PATTERN_CATEGORIES = ["bp", "links", "heart"]   # also the analyses listed in "Everything checked"
MONTHS_SHOWN = 6
TAG_WORDS = {"meds": "took meds", "coffee": "coffee", "alcohol": "alcohol last night", "stress": "stressed",
             "exercise": "just exercised", "poor_sleep": "slept badly", "salty": "salty meal", "unwell": "unwell"}


# =================================================================================
# 1. Collecting the numbers
# =================================================================================
def build_report(data, insights):
    person = data["person"]
    today = data["today"]

    medications = []
    for medication in person.get("medications") or []:
        if not taking_on(medication, today):
            continue   # stopped ones are in section 9
        text = medication.get("name", "")
        extra = []
        if medication.get("time"):
            extra.append("usually " + medication["time"])
        if medication.get("start"):
            extra.append("since " + short_date(pd.Timestamp(medication["start"])) + ", " + medication["start"][:4])
        if extra:
            text = text + " (" + ", ".join(extra) + ")"
        medications.append(text)

    start_30 = today - pd.Timedelta(days=29)
    start_90 = today - pd.Timedelta(days=89)
    return {
        "title": "Home health summary: " + (person.get("name") or "Unnamed"),
        "name": person.get("name") or "Unnamed",
        "details": person_details(person, today),
        "medications": ", ".join(medications) if medications else "None listed",
        "period": "Data through {}. Columns compare the last 30 days ({} – {}) with the last 90 days.".format(
            long_date(today), short_date(start_30), short_date(today)),
        "data_through": long_date(today),
        "sections": [
            {"title": "1. Home blood pressure", "kind": "table", "table": blood_pressure_table(data),
             "note": ("A sitting averages readings taken within 10 minutes of each other. Morning is before noon, "
                      "evening after 5 pm. Categories follow American Heart Association cut-offs "
                      "(high starts at 130/80).")},
            {"title": "2. Blood pressure, last 90 days", "kind": "chart", "chart": chart_points(data, start_90)},
            {"title": "3. Heart and fitness", "kind": "table", "table": heart_table(data), "side_by_side": True},
            {"title": "4. Sleep and activity", "kind": "table", "table": sleep_activity_table(data),
             "side_by_side": True},
            # Page 2 always starts here, so page 1 is always the same four blocks of numbers.
            {"title": "5. Patterns to discuss", "kind": "list", "items": patterns(insights), "new_page": True},
            {"title": "6. Blood pressure month by month", "kind": "table", "table": months_table(data),
             "note": "Morning and evening columns show the average, with the number of sittings in brackets."},
            {"title": "7. Everything checked", "kind": "table", "table": findings_table(insights),
             "note": ("Every analysis is listed every time, in the same order. \"No clear pattern yet\" means the "
                      "data so far shows no reliable difference; it is not proof that there is none. "
                      "These are patterns in one person's data, not causes.")},
            # The log gets its own page(s), so page 2 always holds the same three sections.
            {"title": "8. Blood pressure log, last 30 days", "kind": "table", "table": reading_log(data, start_30),
             "new_page": True, "is_log": True},
        ] + extra_sections(data, insights),
        "footer": "Summarized from an Apple Watch and a home blood pressure monitor. Shows patterns, not a diagnosis.",
    }


def person_details(person, today):
    details = []
    if person.get("birth_year"):
        details.append("Born {} (age {})".format(person["birth_year"], today.year - person["birth_year"]))
    if person.get("sex"):
        details.append(person["sex"].capitalize())
    return " · ".join(details) if details else "Birth year and sex not recorded"


def extra_sections(data, insights):
    """Section 9 and up: test results, medication dates, checks, alerts, and what they show. Often empty."""
    rows = []
    for test, about in labs.LAB_TESTS.items():
        results = labs.results_for(data, test)
        if results:
            last = results[-1]
            before = MISSING
            if len(results) > 1:
                before = "{} ({})".format(results[-2]["text"], short_year_date(results[-2]["day"]))
            converted = labs.standard_text(test, last["value"])
            text = last["text"] if last["text"].endswith(labs.standard_unit(test)) else last["text"] + " = " + converted
            rows.append([about["label"]["en"], text, short_year_date(last["day"]), before])
    sections = []
    if rows:
        sections.append({"title": "Test results", "kind": "table", "table": {
            "columns": ["Test", "Latest", "Date", "Before that"], "rows": rows, "widths": [0.3, 0.3, 0.14, 0.26]},
            "note": "Typed in by hand from the lab's reports."})
    medications = []
    for medication in data["person"].get("medications") or []:
        if medication.get("start") or medication.get("end"):
            dates = [short_year_date(pd.Timestamp(medication[field])) if medication.get(field) else MISSING
                     for field in ["start", "end"]]
            medications.append([medication["name"]] + dates)
    if medications:
        sections.append({"title": "Medication dates", "kind": "table",
                         "table": {"columns": ["Medication", "Started", "Stopped"], "rows": medications}})
    if data["checks"]:
        rows = []
        for check in data["checks"][::-1][:10]:
            drop = MISSING
            if check["drop_top"] is not None:
                drop = "{:.0f} / {:.0f}".format(max(check["drop_top"], 0), max(check["drop_bottom"], 0))
            rows.append([short_year_date(check["ts"]), check["sitting"], check["one"] or MISSING, check["three"] or MISSING,
                         drop, "Yes" if check["dizzy"] else "No"])
        sections.append({"title": "Standing-up checks", "kind": "table", "table": {
            "columns": ["Date", "Sitting", "Standing 1 min", "Standing 3 min", "Biggest drop", "Dizzy"], "rows": rows,
            "widths": [0.2, 0.14, 0.18, 0.18, 0.18, 0.12]},
            "note": "A drop of 20 or more (top) or 10 or more (bottom) is considered big. The latest 10 checks are listed."})
    if data["alerts"]:
        rows = []
        for name, times in by_type(data["alerts"]):
            rows.append([ALERTS[name]["en"], str(len(times)), ", ".join(short_year_date(time) for time in times[::-1][:6])])
        sections.append({"title": "Apple Watch alerts", "kind": "table", "table": {
            "columns": ["Alert", "Times", "Latest dates"], "rows": rows, "widths": [0.32, 0.1, 0.58]},
            "note": "The Watch only records alerts that are switched on. They are not a diagnosis."})
    findings = [insight["title"]["en"] + ": " + insight["headline"]["en"] for insight in insights
                if insight["category"] in ["checks", "records"] and insight["status"] == "ready"]
    if findings and sections:
        sections.append({"title": "What these show", "kind": "list", "items": findings})
    for number, section in enumerate(sections):
        section["title"] = "{}. {}".format(9 + number, section["title"])
        section["new_page"] = number == 0
    return sections


def short_year_date(day):
    return day.strftime("%b %-d, %Y")


def blood_pressure_table(data):
    # Each row is: [what it is, value for the last 30 days, value for the last 90 days]
    last_30 = sittings_in_last(data, 30)
    last_90 = sittings_in_last(data, 90)
    rows = [
        ["Average (top/bottom)", average_bp(last_30), average_bp(last_90)],
        ["Morning average (sittings)", period_average(last_30, "morning"), period_average(last_90, "morning")],
        ["Evening average (sittings)", period_average(last_30, "evening"), period_average(last_90, "evening")],
        ["Highest sitting", extreme_sitting(last_30, highest=True), extreme_sitting(last_90, highest=True)],
        ["Lowest sitting", extreme_sitting(last_30, highest=False), extreme_sitting(last_90, highest=False)],
        ["Sittings (individual readings)", count_sittings(last_30), count_sittings(last_90)],
        ["Sittings at or above 130/80", count_high(last_30), count_high(last_90)],
        ["Category of the average", category_of_average(last_30), category_of_average(last_90)],
    ]
    return {"columns": ["Measure", "Last 30 days", "Last 90 days"], "rows": rows}


def average_bp(sittings):
    if len(sittings) == 0:
        return MISSING
    return "{:.0f}/{:.0f}".format(sittings["systolic"].mean(), sittings["diastolic"].mean())


def period_average(sittings, period):
    if len(sittings) == 0:
        return MISSING
    part = sittings[sittings["period"] == period]   # keep only the morning (or evening) sittings
    if len(part) == 0:
        return MISSING
    return "{:.0f}/{:.0f} ({})".format(part["systolic"].mean(), part["diastolic"].mean(), len(part))


def extreme_sitting(sittings, highest):
    if len(sittings) == 0:
        return MISSING
    ordered = sittings.sort_values(["systolic", "diastolic"], ascending=not highest)
    row = ordered.iloc[0]
    return "{:.0f}/{:.0f} ({})".format(row["systolic"], row["diastolic"], row["ts"].strftime("%b %-d"))


def count_sittings(sittings):
    if len(sittings) == 0:
        return MISSING
    return "{} ({})".format(len(sittings), int(sittings["readings"].sum()))


def count_high(sittings):
    if len(sittings) == 0:
        return MISSING
    high = ((sittings["systolic"] >= 130) | (sittings["diastolic"] >= 80)).sum()
    return "{} of {} ({:.0f}%)".format(int(high), len(sittings), high / len(sittings) * 100)


def category_of_average(sittings):
    if len(sittings) == 0:
        return MISSING
    return bp_category(sittings["systolic"].mean(), sittings["diastolic"].mean())[0]


def average_of(data, column, days, decimals=0, unit="", multiply=1.0):
    values = recent(data, column, days)
    if len(values) == 0:
        return MISSING
    number = values.mean() * multiply
    text = ("{:,." + str(decimals) + "f}").format(number)
    if unit:
        text = text + " " + unit
    return text


def heart_table(data):
    # Each row is: [what it is, average over 30 days, average over 90 days]
    rows = [
        ["Resting heart rate",
         average_of(data, "resting_hr", 30, unit="bpm"), average_of(data, "resting_hr", 90, unit="bpm")],
        ["Heart-rate variability",
         average_of(data, "hrv", 30, unit="ms"), average_of(data, "hrv", 90, unit="ms")],
        ["Walking heart rate",
         average_of(data, "walking_hr", 30, unit="bpm"), average_of(data, "walking_hr", 90, unit="bpm")],
        ["Cardio fitness (VO2 max)",
         average_of(data, "vo2max", 30, decimals=1), average_of(data, "vo2max", 90, decimals=1)],
        ["Blood oxygen, overnight",
         average_of(data, "spo2", 30, unit="%"), average_of(data, "spo2", 90, unit="%")],
        ["Breathing rate, overnight",
         average_of(data, "resp_rate", 30, decimals=1, unit="/min"),
         average_of(data, "resp_rate", 90, decimals=1, unit="/min")],
    ]
    return {"columns": ["Measure", "30 days", "90 days"], "rows": rows}


def sleep_activity_table(data):
    # Each row is: [what it is, value over 30 days, value over 90 days]
    rows = [
        ["Sleep per night", duration(data, "sleep_min", 30), duration(data, "sleep_min", 90)],
        ["Deep sleep per night", duration(data, "deep_min", 30), duration(data, "deep_min", 90)],
        ["Usual bedtime", usual_bedtime(data, 30), usual_bedtime(data, 90)],
        ["Steps per day", average_of(data, "steps", 30), average_of(data, "steps", 90)],
        ["Exercise per week", exercise_per_week(data, 30), exercise_per_week(data, 90)],
        ["Weight",
         average_of(data, "weight_kg", 30, decimals=1, unit="lb", multiply=KG_TO_LB),
         average_of(data, "weight_kg", 90, decimals=1, unit="lb", multiply=KG_TO_LB)],
    ]
    return {"columns": ["Measure", "30 days", "90 days"], "rows": rows}


def duration(data, column, days):
    values = recent(data, column, days)
    if len(values) == 0:
        return MISSING
    return hours_and_minutes(values.mean())


def usual_bedtime(data, days):
    values = recent(data, "bedtime_min", days)
    if len(values) == 0:
        return MISSING
    return clock_time(values.median())


def exercise_per_week(data, days):
    """
    Total exercise minutes divided by the weeks the Watch was actually worn
    (days with a step count), so a short history isn't diluted.
    """
    exercise = recent(data, "exercise_min", days)
    days_worn = len(recent(data, "steps", days))
    if days_worn == 0:
        return MISSING
    return "{:.0f} min".format(exercise.sum() / days_worn * 7)


def patterns(insights):
    items = []
    for insight in insights:
        if insight["status"] != "ready" or insight["category"] not in PATTERN_CATEGORIES:
            continue
        if insight["confidence"] not in ("clear", "likely"):
            continue
        text = insight["title"]["en"] + ": " + insight["headline"]["en"]   # the report is in English
        if insight["confidence"] == "likely":
            text = text + " (likely, not yet certain)"
        items.append(text)
        if len(items) == MAX_PATTERNS:
            break
    if not items:
        items.append("No clear patterns yet. More readings will sharpen this.")
    return items


def months_table(data):
    """Blood pressure for each of the last 6 calendar months, oldest first (6 rows every time)."""
    sittings = data["sittings"]
    this_month = data["today"].replace(day=1)
    rows = []
    for months_back in range(MONTHS_SHOWN - 1, -1, -1):   # 5, 4, 3, 2, 1, 0 months ago
        first_day = this_month - pd.DateOffset(months=months_back)
        next_month = first_day + pd.DateOffset(months=1)
        if len(sittings):
            in_month = sittings[(sittings["day"] >= first_day) & (sittings["day"] < next_month)]
        else:
            in_month = sittings
        label = first_day.strftime("%B %Y")
        if months_back == 0:
            label = label + " (so far)"
        rows.append([label, count_sittings(in_month), average_bp(in_month), period_average(in_month, "morning"),
                     period_average(in_month, "evening"), count_high(in_month)])
    return {"columns": ["Month", "Sittings (readings)", "Average", "Morning", "Evening", "At or above 130/80"],
            "rows": rows, "widths": [0.19, 0.15, 0.12, 0.15, 0.15, 0.24]}


def findings_table(insights):
    """One row for every blood pressure, lifestyle-link and heart analysis (the same 15 rows every time)."""
    rows = []
    for insight in insights:
        if insight["category"] not in PATTERN_CATEGORIES:
            continue
        rows.append([insight["title"]["en"], what_it_shows(insight), how_sure(insight)])
    return {"columns": ["Question", "What the data shows", "How sure"], "rows": rows,
            "widths": [0.25, 0.57, 0.18]}


def what_it_shows(insight):
    if insight["status"] == "ready":
        return insight["headline"]["en"]
    if insight["status"] == "needs_setup":
        if insight["id"] == "weather_vs_bp":
            return "Not checked: no city set for the weather."
        return "Not checked: no medication times recorded."
    # Still collecting data.
    unit = insight["unit"]["en"]
    if unit == "of each":
        unit = "sittings in each group"
    return "Waiting for more data ({} of {} {}).".format(insight["have"], insight["need"], unit)


def how_sure(insight):
    if insight["status"] != "ready":
        return MISSING
    if insight["confidence"] == "clear":
        return "Clear pattern"
    if insight["confidence"] == "likely":
        return "Likely pattern"
    if insight["confidence"] == "unclear":
        return "No clear pattern yet"
    return "Measured"   # a plain measurement (like an average), not a comparison


def reading_log(data, start):
    readings = data["readings"]
    rows = []
    if len(readings):
        recent_readings = readings[readings["ts"] >= start].sort_values("ts", ascending=False)
        for reading in recent_readings.to_dict("records"):
            notes = []
            for tag in json.loads(reading["tags"] or "[]"):
                notes.append(TAG_WORDS.get(tag, tag))
            if reading["note"]:
                notes.append(str(reading["note"]))
            if pd.isna(reading["pulse"]):   # isna = "is missing"
                pulse = MISSING
            else:
                pulse = "{:.0f}".format(reading["pulse"])
            rows.append([reading["ts"].strftime("%a %b %-d"), reading["ts"].strftime("%-I:%M %p"),
                         "{:.0f}/{:.0f}".format(reading["systolic"], reading["diastolic"]),
                         pulse, "; ".join(notes)])
    if not rows:
        rows.append(["No readings in the last 30 days", "", "", "", ""])
    return {"columns": ["Date", "Time", "Reading (mmHg)", "Pulse", "Notes"], "rows": rows}


def chart_points(data, start):
    """One point per sitting: days since the chart's first day, top and bottom number."""
    points = []
    sittings = data["sittings"]
    if len(sittings):
        for row in sittings[sittings["day"] >= start].to_dict("records"):
            points.append({"day": int((row["day"] - start).days), "sys": round(row["systolic"]),
                           "dia": round(row["diastolic"])})
    return {"start": start.strftime("%Y-%m-%d"), "days": 90, "points": points,
            "y_min": 60, "y_max": 180, "lines": [130, 80]}


def long_date(day):
    return day.strftime("%B %-d, %Y")


def short_date(day):
    return day.strftime("%b %-d")


# =================================================================================
# 2. Drawing the PDF
# =================================================================================
GREEN = colors.HexColor("#1d8a4c")
BLUE = colors.HexColor("#257de0")
INK = colors.HexColor("#191919")
GREY = colors.HexColor("#666666")
RULE = colors.HexColor("#e2e2e2")
SHADE = colors.HexColor("#f4f7f5")

TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=INK)
SMALL = ParagraphStyle("small", fontName="Helvetica", fontSize=9, leading=12, textColor=GREY)
HEADING = ParagraphStyle("heading", fontName="Helvetica-Bold", fontSize=11.5, leading=14, textColor=INK,
                         spaceBefore=12, spaceAfter=5)
BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=9, leading=12, textColor=INK, alignment=TA_LEFT)
BIG = ParagraphStyle("big", fontName="Helvetica", fontSize=11, leading=30, textColor=INK, spaceAfter=4)
CELL = ParagraphStyle("cell", fontName="Helvetica", fontSize=8.5, leading=10.5, textColor=INK)

# The normal PDF fonts have no Chinese characters. This one does (it's for names, notes and questions).
CHINESE_FONT = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(CHINESE_FONT))

PAGE_WIDTH, PAGE_HEIGHT = letter
MARGIN = 0.6 * inch
FRAME_PADDING = 6   # reportlab keeps 6 points of space inside the page margins
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN - 2 * FRAME_PADDING


def make_pdf(report, only_summary=False):
    """Draw the report dictionary as a PDF. Returns the PDF file's bytes."""
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=letter, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
        bottomMargin=MARGIN + 18, invariant=1,       # invariant: no timestamps, so output is repeatable
        title=pdf_text(report["title"]), author="HealthDash", subject="Home health summary", creator="HealthDash")

    story = []
    if report.get("summary"):
        story.append(draw_summary(report["summary"]))
        if not only_summary:
            story.append(PageBreak())
    if not only_summary:
        story.extend(draw_report(report))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(GREY)
        canvas.drawString(MARGIN, MARGIN - 4, pdf_text(report["name"] + " · Home health summary · Data through "
                                                       + report["data_through"], escape=False))
        canvas.drawRightString(PAGE_WIDTH - MARGIN, MARGIN - 4, "Page {}".format(doc.page))
        canvas.drawString(MARGIN, MARGIN - 14, pdf_text(report["footer"], escape=False))
        canvas.restoreState()

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def draw_summary(summary):
    """The visit summary. Always exactly one page: if there's a lot in it, it's drawn a little smaller."""
    parts = [Paragraph(pdf_text(summary["title"]), TITLE), Spacer(1, 4),
             Paragraph(pdf_text(summary["details"]), SMALL), Paragraph(pdf_text(summary["period"]), SMALL)]
    for section in summary["sections"]:
        parts.extend(draw_section(section, CONTENT_WIDTH, keep_together=False))
    height = PAGE_HEIGHT - 2 * MARGIN - 18 - 2 * FRAME_PADDING
    return KeepInFrame(CONTENT_WIDTH, height - 2, parts, mode="shrink")


def draw_report(report):
    story = [
        Paragraph(pdf_text(report["title"]), TITLE),
        Spacer(1, 4),
        Paragraph(pdf_text(report["details"] + "  ·  Medications: " + report["medications"]), SMALL),
        Paragraph(pdf_text(report["period"]), SMALL),
    ]

    sections = report["sections"]
    index = 0
    while index < len(sections):
        section = sections[index]
        if section.get("new_page"):
            story.append(PageBreak())
        # Two side-by-side sections are drawn as one row.
        if section.get("side_by_side") and index + 1 < len(sections) and sections[index + 1].get("side_by_side"):
            story.append(side_by_side(section, sections[index + 1]))
            index = index + 2
            continue
        story.extend(draw_section(section, CONTENT_WIDTH))
        index = index + 1
    return story


def draw_section(section, width, keep_together=True):
    parts = [Paragraph(pdf_text(section["title"]), HEADING), heading_rule(width)]
    if section.get("big"):   # one number in large type, with a few words after it
        parts.append(Paragraph('<font name="Helvetica-Bold" size="24">' + pdf_text(section["big"]) + "</font>&nbsp;&nbsp;"
                               + pdf_text(section["big_text"]), BIG))
    if section["kind"] == "table":
        parts.append(draw_table(section["table"], width, is_log=section.get("is_log", False)))
    elif section["kind"] == "chart":
        parts.append(draw_chart(section["chart"], width))
    elif section["kind"] == "list":
        for number, item in enumerate(section["items"], start=1):
            mark = "{}.".format(number) if section.get("numbered") else "•"
            parts.append(Paragraph(mark + "&nbsp;&nbsp;" + pdf_text(item), BODY))
            parts.append(Spacer(1, 2))
    if section.get("note"):
        parts.append(Spacer(1, 4))
        parts.append(Paragraph(pdf_text(section["note"]), SMALL))
    if not keep_together or section.get("is_log"):
        return parts  # the log may run over several pages; let it split
    return [KeepTogether(parts)]   # otherwise never split a section across two pages


def side_by_side(left, right):
    gap = 18
    half = (CONTENT_WIDTH - gap) / 2
    left_parts = draw_section(left, half, keep_together=False)
    right_parts = draw_section(right, half, keep_together=False)
    row = Table([[left_parts, "", right_parts]], colWidths=[half, gap, half])
    row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    return row


def heading_rule(width):
    drawing = Drawing(width, 4)
    drawing.add(Line(0, 2, width, 2, strokeColor=GREEN, strokeWidth=1.5))
    return drawing


def draw_table(table, width, is_log=False):
    header = []
    for column in table["columns"]:
        header.append(Paragraph("<b>" + pdf_text(column) + "</b>", CELL))
    rows = [header]
    for row in table["rows"]:
        cells = []
        for value in row:
            cells.append(Paragraph(pdf_text(str(value)), CELL))
        rows.append(cells)

    if "widths" in table:   # the table says how wide each column is (as parts of the full width)
        column_widths = []
        for part in table["widths"]:
            column_widths.append(width * part)
    elif is_log:
        column_widths = [width * 0.16, width * 0.12, width * 0.16, width * 0.09, width * 0.47]
    elif len(table["columns"]) == 3 and width < CONTENT_WIDTH:
        column_widths = [width * 0.46, width * 0.27, width * 0.27]
    else:
        column_widths = [width * 0.40, width * 0.30, width * 0.30]

    drawn = Table(rows, colWidths=column_widths, repeatRows=1)
    style = [
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, GREY),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for row_number in range(2, len(rows), 2):
        style.append(("BACKGROUND", (0, row_number), (-1, row_number), SHADE))
    drawn.setStyle(TableStyle(style))
    return drawn


def draw_chart(chart, width):
    """Blood pressure dots on a fixed 60–180 mmHg scale over 90 days, with 130 and 80 guide lines."""
    height = 150
    left, right, top, bottom = 30, 30, 8, 18
    plot_width = width - left - right
    plot_height = height - top - bottom
    drawing = Drawing(width, height + 14)
    y_min, y_max = chart["y_min"], chart["y_max"]

    def x_position(day):
        return left + plot_width * day / (chart["days"] - 1)

    def y_position(value):
        value = max(y_min, min(y_max, value))   # keep extreme readings on the chart edge
        return bottom + plot_height * (value - y_min) / (y_max - y_min)

    # Legend
    drawing.add(Circle(left + 4, height + 8, 3, fillColor=GREEN, strokeColor=None))
    drawing.add(String(left + 11, height + 5, "Top number (systolic)", fontName="Helvetica", fontSize=7.5,
                       fillColor=GREY))
    drawing.add(Circle(left + 110, height + 8, 3, fillColor=BLUE, strokeColor=None))
    drawing.add(String(left + 117, height + 5, "Bottom number (diastolic)", fontName="Helvetica", fontSize=7.5,
                       fillColor=GREY))

    # Horizontal grid lines with labels
    for value in range(y_min, y_max + 1, 20):
        y = y_position(value)
        drawing.add(Line(left, y, left + plot_width, y, strokeColor=RULE, strokeWidth=0.5))
        drawing.add(String(left - 4, y - 2.5, str(value), fontName="Helvetica", fontSize=7, fillColor=GREY,
                           textAnchor="end"))
    for value in chart["lines"]:
        y = y_position(value)
        drawing.add(Line(left, y, left + plot_width, y, strokeColor=GREY, strokeWidth=0.7, strokeDashArray=[3, 2]))
        drawing.add(String(left + plot_width + 4, y - 2.5, str(value), fontName="Helvetica", fontSize=7,
                           fillColor=GREY))

    # Month labels along the bottom
    start = pd.Timestamp(chart["start"])
    for day in range(chart["days"]):
        date = start + pd.Timedelta(days=day)
        if date.day == 1 or day == 0:
            drawing.add(String(x_position(day), 4, date.strftime("%b %-d"), fontName="Helvetica", fontSize=7,
                               fillColor=GREY, textAnchor="middle" if day else "start"))

    for point in chart["points"]:
        drawing.add(Circle(x_position(point["day"]), y_position(point["sys"]), 2.2, fillColor=GREEN, strokeColor=None))
        drawing.add(Circle(x_position(point["day"]), y_position(point["dia"]), 2.2, fillColor=BLUE, strokeColor=None))
    if not chart["points"]:
        drawing.add(String(width / 2, height / 2, "No readings in the last 90 days", fontName="Helvetica",
                           fontSize=9, fillColor=GREY, textAnchor="middle"))
    return drawing


def pdf_text(text, escape=True):
    """
    The built-in PDF fonts can't show a few special characters, so swap them for
    plain ones, and escape the characters that have a special meaning in Paragraphs.
    """
    swaps = {"−": "-", "₂": "2", "²": "2", "µ": "u", "≥": ">=", "≤": "<=", "’": "'", "‘": "'", "“": '"', "”": '"', "…": "...", "→": "to"}
    for fancy, plain in swaps.items():
        text = text.replace(fancy, plain)
    if not escape:
        return text
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub("[\u2e80-\u9fff\uff00-\uffef]+", lambda found: '<font name="{}">{}</font>'.format(
        CHINESE_FONT, found.group(0)), text)
