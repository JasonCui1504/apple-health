# A plain-English tour of the code

This guide is for someone who can read a little Python but isn't a programmer. The
code is written to match: no classes, no clever tricks. It's just **functions**
(named steps that take inputs and give back a result), **lists** `[...]`, and
**dictionaries** `{"name": "Dad", "birth_year": 1961}`.

## The journey of one piece of data

```
 export.zip / .csv / typed-in reading
        │
        ▼
 importer.py ─────────► ingest/apple_export.py      reads the Apple Health file
        │               ingest/blood_pressure.py    reads CSVs and typed-in readings
        ▼
 db.py  (the database: one file, ~/HealthDash/health.duckdb)
        │
        ▼
 metrics.py            boils millions of records down to one row per day
        │
        ▼
 analysis.py           loads a person's days and readings into `data`
        │
        ├──► insights/        each analysis looks at `data` and says what it found
        ├──► report.py        picks the numbers for the doctor report, draws the PDF
        ▼
 payload.py            everything one dashboard shows, in one dictionary
        │
        ├──► web/app.py       the dashboard on your Mac (127.0.0.1:8765)
        └──► publish.py       locks it with a passphrase for health.jascui.com
```

## Each file, in one paragraph

| File | What it does | When you'd touch it |
|---|---|---|
| `db.py` | Opens the database and lists every table (`SCHEMA`). Has small helpers: `query(...)` to read, `execute(...)` to change, and `get_people()`, `add_person(...)` and similar. | Adding a new kind of stored information. |
| `ingest/apple_types.py` | A lookup table: Apple's long names (like `HKQuantityTypeIdentifierRestingHeartRate`) to our short ones (`resting_hr`), plus unit conversions to US units. | Apple adds a new measurement you want to use. |
| `ingest/apple_export.py` | Reads the export, record by record, without loading the whole huge file into memory. Skips anything already imported. | Rarely. |
| `ingest/blood_pressure.py` | Typed-in readings, CSV import, and the list of tags (`TAGS`). `COLUMN_NAMES` lists the column headings it recognizes in CSVs. | A new tag, or a CSV whose headings it doesn't recognize. |
| `importer.py` | One function, `import_file(person_id, path)`, that works for any file. Also runs imports in the background and watches inbox folders. | Rarely. |
| `metrics.py` | Builds the `daily` table. Avoids counting steps twice (iPhone + Watch). Assigns each night's sleep to the morning you wake up. | A new daily number (add it to `ADD_UP` or `AVERAGE`, and to `daily` in `db.py`). |
| `analysis.py` | `load_person_data(person_id)` gives the `data` dictionary every analysis uses. It also holds the statistics helpers (`compare_groups`, `trend_per_month`, `rank_correlation`) and the formatting helpers. | Rarely; reading it helps when you write an insight. |
| `insights/*.py` | The analyses. Each one is a single function. The list in `insights/__init__.py` decides which ones run and in what order. | **Most often.** See [ADDING_INSIGHTS.md](ADDING_INSIGHTS.md). |
| `insights/records.py` | The extras about test results and medication dates. They return `None`, and stay hidden, until something is typed in. | Changing a cut-off or wording. |
| `insights/checks.py` | The standing-up check and the Watch's alerts. Hidden until there are some. | Changing the wording. |
| `standing.py` | Saves standing-up checks and decides what a big drop is. `NOT_STANDING` keeps standing readings out of the averages. The phone app has the same limits in `bigDrop` (a test compares them). | Rarely. |
| `watch_alerts.py` | `ALERTS` lists the Watch alerts we show, most important first. | Apple adds a new kind of alert. |
| `visit.py` | The Visit page's answers, and the one-page summary for the doctor. | Changing what's on the summary. |
| `labs.py` | The numbers on the Labs page. `LAB_TESTS` lists each test with its units and what counts as a typing mistake. | Offering another test. |
| `heart_risk.py` | The published PREVENT formula for 10-year heart risk. | Never, unless a new version is published. |
| `weather.py` | Looks up the outdoor temperature for the person's city, every 6 hours. | Rarely. |
| `goals.py` | Daily goals ("7,000 steps a day") and how often they were hit. `GOAL_TYPES` at the top lists the goals on offer and their suggested targets; `DEFAULT_GOALS` is what a new person starts with. Each person's own targets are changed on their **Goals** page. | Offering a new kind of goal, or changing the suggested targets. |
| `report.py` | The doctor report. The top half decides *what* goes in it (fixed sections, fixed rows). The bottom half draws the PDF. | Changing a row or a section of the report. |
| `payload.py` | Gathers cards, charts, insights and the report into one dictionary for the page. | A new card at the top of the dashboard. |
| `explanations.py` | The text in the little **?** bubbles, in English and Chinese. One entry per "?" (`card_bp`, `goal_steps`, `chart_sleep`...). | Rewording an explanation. |
| `language.py` | `both(english, chinese)`, plus the Chinese words for blood pressure categories, months and times. | Rarely. |
| `publish.py` | Builds the website folder and encrypts each person's data with their passphrase. | Rarely. |
| `phone.py` | Collects the readings typed into the phone app from the website's mailbox, unlocks them and saves them. | Rarely. |
| `web/phone/` | The phone app. `words.js` has every sentence, English then Chinese; `phone.js` draws the screens; `sw.js` shows the reminders. | Rewording something: `words.js`. |
| `web/api/` | Runs on Vercel, not on the Mac: the mailbox (`phone.js`) and sending reminders (`remind.js`). | Rarely. |
| `web/app.py` | One function per page. The `ROUTES` list at the bottom connects web addresses to functions. | A new page or form. |
| `web/static/app.js`, `charts.js`, `style.css` | What the dashboard looks like (JavaScript and CSS). | Look and feel. |
| `cli.py` | The `healthdash ...` commands, including the demo. | Rarely. |
| `synth.py` | Makes realistic *fake* Apple Health exports for the demo and the tests. | Never needed for real use. |

## How data gets in

1. **Apple Health export:** iPhone → Health app → your picture → *Export All Health Data*. This makes
   `export.zip`. Upload it on the **Data** page, or save it into the person's inbox folder (for example a
   shared iCloud Drive folder; set it on the **Profile** page). The Mac picks it up within a minute.
   Re-uploading is harmless because duplicates are skipped. Each new export simply adds the days that
   are new.
2. **iHealth blood pressure:** if the iHealth app syncs to Apple Health, readings arrive with the export
   (step 1). Otherwise, export a CSV from iHealth and upload it on the Data page.
3. **Phone app:** Mom or Dad types a reading on their phone. It's locked there, waits in the website's
   mailbox, and `phone.py` collects it within 2 minutes. See the README to set it up.
4. **By hand:** Data page → *Add a reading*: date and time, top and bottom numbers, pulse (optional),
   and tags like "coffee" or "stressed".

Everything stays on the Mac in `~/HealthDash`. The website only ever gets an encrypted copy.

## Making a change safely

1. Open the folder in any editor. VS Code is free and colors the code, which makes it easier to read.
2. Change something small.
3. In Terminal, in the project folder, run:
   ```
   make test       # about 15 seconds; checks nothing broke
   make demo-run   # opens the dashboard with fake data so you can look
   ```
4. If a test fails, the last lines of its output say which one and why. Undo your change, or ask
   Claude to look at it.

Things that are easy and safe to change:

* **Wording:** every sentence on screen is in plain text inside the Python or JavaScript. Search for it.
  Most text is written twice, like `both("Steady at about 60 bpm.", "基本稳定，大约 60 次/分。")`.
  Change both halves, so English and Chinese say the same thing. (The test `tests/test_language.py`
  fails if one half is left empty.)
* **The "?" explanations:** all in `explanations.py`, one entry each, English then Chinese.
* **Thresholds:** for example `SITTING_GAP_MINUTES = 10` in `analysis.py`, `TREND_DAYS_NEEDED` in
  `insights/heart.py`, or `"need": 20` in the insight list.
* **Report rows:** in `report.py`, each table is a plain list of rows. Change a label or add a row.
  If you add a row, update the test that checks there are exactly 8 rows.
* **Goals:** each person's targets are changed on their **Goals** page (no code needed). To offer a
  new kind of goal, copy one of the entries in `GOAL_TYPES` in `goals.py` and point it at a different
  column of the daily table.
* **Tags:** add one to `TAGS` in `ingest/blood_pressure.py` (and to `TAG_WORDS` in `report.py` for
  the PDF).

## English and Chinese

The dashboard has an **English | 中文** switch. It remembers the choice on that phone or computer.

* Text that comes from Python is written with `both(english, chinese)`, which just makes the
  dictionary `{"en": english, "zh": chinese}`. The page picks the half it needs.
* Buttons and headings that live in `app.js` use `t("Goals", "目标")`, the same idea in JavaScript.
* The translations were written by hand, not by an online translator. Ask a native speaker to read
  anything that's important to get exactly right.
* The **doctor report and PDF stay in English**, because they're for the doctor. In Chinese mode the
  report page says so at the top.
* The pages only you use on the Mac (Data, Profile, Goals, Publish) are in English.

## Reading the Python: the few patterns used

```python
def bp_category(systolic, diastolic):         # a function with two inputs
    if systolic >= 140 or diastolic >= 90:    # a decision
        return "Stage 2 high", "serious"      # the answer (here, two values)
    ...

for person in db.get_people():                # do something for each item in a list
    print(person["name"])                     # look up "name" in a dictionary

recent(data, "steps", 7)                      # last 7 days of steps (from analysis.py)
```

The tables of numbers are **pandas** tables (like a spreadsheet): `daily["steps"]` is the steps
column, `.mean()` is its average, `len(...)` counts rows. SQL (the text inside `db.query("...")`)
is the database's own language. You can usually leave it alone.

Two places can't avoid slightly fancier syntax, and both are explained where they appear:
`web/app.py` uses `Form("")`, which means "this value comes from a form field". The one
`class ImportProblem(Exception)` in `ingest/apple_export.py` is just a named kind of error with a
message for the person using the app.
