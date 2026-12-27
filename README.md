# HealthDash · health.jascui.com

A private, local-first dashboard that combines **Apple Watch / Apple Health** data with **home blood pressure readings**
(iHealth or typed in by hand), and turns them into plain-English insights. It supports a dashboard per person
(Dad, Mom, ...) and a printable doctor report.

![Dashboard](docs/screenshots/dashboard.png)

*Screenshots use synthetic demo data; nothing in this repo is real health data.*

<details><summary>More screenshots</summary>

| | |
|---|---|
| ![Trends](docs/screenshots/trends.png) | ![Insights](docs/screenshots/insights.png) |
| Trends, 30 days to all time | Insights with likely ranges |
| ![Unlocking](docs/screenshots/unlocking.png) | ![Doctor report](docs/screenshots/report.png) |
| A new person: analyses unlock as data arrives | Doctor report on screen |
| ![Doctor report PDF](docs/screenshots/report-pdf.png) | ![Goals](docs/screenshots/goals.png) |
| Doctor report PDF, page 1 (always the same layout) | Goals: how many days each was hit |
| ![Editing goals](docs/screenshots/goals-edit.png) | ![In Chinese, with an explanation open](docs/screenshots/chinese.png) |
| Changing goals, with a live "would have been hit" preview | In Chinese, with a "?" explanation open |
| ![Doctor report PDF, page 2](docs/screenshots/report-pdf-page2.png) | |
| Doctor report PDF, page 2: month by month and everything checked | |
| ![Data](docs/screenshots/data.png) | ![People](docs/screenshots/people.png) |
| Upload, manual entry with tags, BP log | One dashboard per person |
| ![Unlock](docs/screenshots/unlock.png) | ![Phone](docs/screenshots/phone.png) |
| Published site: passphrase screen | Published site on a phone |

</details>

## How it works

```
Dad's iPhone ──export.zip──► shared iCloud folder ──► your Mac (parse, store, analyze)
                                                         │
                                                         ├─► local dashboard  http://127.0.0.1:8765  (full control)
                                                         └─► encrypted static site ──► health.jascui.com (read-only)
```

* **Everything is computed on your Mac.** Data lives in `~/HealthDash/health.duckdb`, outside this repo.
* **Nothing on your Mac is reachable from the internet.** The local app listens on `127.0.0.1` only. Your Mac only makes
  outgoing connections (iCloud sync, deploying the site, and the weather if you set a city).
* **Weather lookups are optional.** With a city set in *Profile*, the city and a range of dates go to
  [Open-Meteo](https://open-meteo.com), a free weather service. Names and readings are never sent.
* **The website only holds ciphertext.** Each person's dashboard is encrypted with *their* passphrase
  (AES-256-GCM, PBKDF2 600k) before it leaves the Mac, and decrypted in their browser. Raw data is never uploaded.
  Readings typed into the optional [phone app](#the-phone-app-recording-blood-pressure) travel encrypted too.

## Quick start (Mac)

```bash
make setup        # one time: creates .venv and installs dependencies (Python 3.11+)
make demo-run     # optional: explore with synthetic Dad + Mom data
make run          # the real thing, using ~/HealthDash
```

**Make it an app:** `make app` puts **HealthDash** in your Applications folder (green heartbeat icon). Double-click it,
or press Cmd+Space and type HealthDash, and your side of the dashboard opens in the browser. It starts the dashboard
if it isn't running yet. Drag it to the Dock to keep it one click away. For always-on instead (also needed for the
automatic import folder), run `make launchagent` once; the app still works as the shortcut.

Then in the browser: **Add a person → Data → upload `export.zip`.**

### Getting the data in

| Source | How |
|---|---|
| **Apple Health** | iPhone → Health app → profile picture (top right) → **Export All Health Data** → share the zip. Upload it on the *Data* page, or save it into the person's inbox folder. Re-uploading a newer export is fine: everything already imported is skipped. |
| **iHealth blood pressure** | Easiest: in the iHealth app allow it to write to Apple Health, then readings arrive with the export. Or import iHealth's CSV export on the *Data* page (column names are detected automatically). |
| **By hand** | *Data → Add a blood pressure reading*, with optional tags (coffee, stress, took meds...). Tags feed the "Your notes" analysis. |

**Hands-off option:** create a shared iCloud Drive folder per person (e.g. `Health Inbox/Dad`), share it with
Dad only, and set it as his *Automatic import folder* in *Profile*. When he saves an export there, it's imported
within a minute (while the app is running; `make launchagent` starts it at login).

## What it shows

**At a glance:** blood pressure (30-day average + AHA category), resting heart rate, HRV, sleep, steps and weekly exercise,
each compared with the person's own usual.

**Trends:** blood pressure sittings with running averages and the 130/80 lines, resting HR, HRV, sleep stages and
steps over 30 days, 90 days, 6 months, 1 year, all time or any dates you choose. It opens on all time, and each device
remembers the last choice.

**Insights** (19 to start, plus 9 extras). Each one waits until there's enough data and shows its progress ("12 of 30 sittings") until then:

| Area | Insights |
|---|---|
| Blood pressure | Where it stands · Morning vs evening · Long-term direction · Medication timing · Your tags (coffee, stress...) |
| What moves your BP | Sleep vs BP · Yesterday's steps vs BP · HRV vs BP · Active weeks → next week's BP · Weather vs BP · Pattern scan across every metric (false-discovery corrected) |
| Heart & fitness | Resting HR trend · HRV trend · Recovery watch (vs your own normal) · VO₂ max trend |
| Sleep & activity | Sleep schedule · Exercise vs deep sleep · Activity this month · Weekdays vs weekends |
| Extras, only shown once there's something to show | Standing up · Alerts from the Watch |
| Extras, only shown once something is typed in | Before and after a medication change · 10-year heart risk (PREVENT) · Kidneys and BP · Blood sugar · LDL cholesterol · Lp(a) · Resting HR and blood tests |

Statistics are deliberately conservative: readings within 10 minutes are averaged into one *sitting*, results are
given as differences in real units with a likely range, and labeled *Clear pattern*, *Likely pattern* or *No clear
pattern yet*. It describes patterns, not causes, and isn't medical advice.

**Labs:** the *Labs* page has a box for each number on a blood or urine test report (cholesterol, creatinine, eGFR, urine
albumin, HbA1c, glucose, hemoglobin, TSH, CRP, Lp(a)), in US or metric units. Nothing is required, and each number only
adds the insights it's for. A test once or twice a year is too little to look for patterns in, so these insights say where
a number stands and whether it changed by more than it normally wobbles.

**Standing-up check:** one blood pressure reading sitting, then 1 and 3 minutes after standing up. Do it in the phone app
(it has a timer) or type it in on the *Data* page. A drop of 20 or more in the top number, or 10 in the bottom, or
dizziness, is flagged for the doctor. The standing readings never count in the averages. Starting from sitting can miss a
drop that only shows after lying down.

**Watch alerts:** irregular rhythm, possible sleep apnea, possible high blood pressure, and high or low heart rate alerts
are read from the Apple Health export and listed with their dates. The Watch only records the alerts switched on in its settings.

**Doctor's visit:** the *Visit* page takes the dates of the last and next visit, up to three questions, and how many doses
were missed this week. From that it makes a **one-page summary**: this week's average against the target (set under
*Goals*), what changed since the last visit, medications, anything worrying, and the questions. Everything is optional.

**Medication dates:** add *Started* and *Stopped* dates in *Profile* to compare blood pressure before and after a change.

**Weather:** set a *City* in *Profile* and HealthDash looks up the outdoor temperature for the days with readings.

**Goals:** each dashboard has a Goals section: for each daily goal (steps, exercise, sleep, blood pressure
under 130/80, plus stand hours, active calories and stairs if switched on) it shows how many days it was hit over
7 days, 30 days, 90 days, a year or all time, with a day-by-day strip, monthly bars, average and streaks. Change the
goals and targets on the person's **Goals** page; as you type a target it shows how often it would have been hit.

**Doctor report:** *Doctor report → Full PDF* or *One-page PDF* (both work on the published site too).
The full one starts with the visit summary, and the pages below are the backup. The PDF is built on the Mac
by `healthdash/report.py`, and the same data always gives a byte-for-byte identical file. The layout is fixed:

| Page (after the summary) | Section | What's in it |
|---|---|---|
| 1 | 1. Home blood pressure | The same 8 rows every time, last 30 vs last 90 days: average, morning, evening, highest, lowest, number of sittings, sittings at or above 130/80, AHA category |
| 1 | 2. Blood pressure, last 90 days | Dot chart on a fixed 60–180 mmHg scale, guide lines at 130 and 80 |
| 1 | 3. Heart and fitness | Resting HR, HRV, walking HR, VO₂ max, blood oxygen, breathing rate |
| 1 | 4. Sleep and activity | Sleep, deep sleep, bedtime, steps, exercise per week, weight |
| 2 | 5. Patterns to discuss | Up to 5 findings rated *clear* or *likely* (blood pressure, links, heart) |
| 2 | 6. Blood pressure month by month | The last 6 calendar months: sittings, average, morning, evening, share at or above 130/80 |
| 2 | 7. Everything checked | All 15 blood pressure, lifestyle-link and heart analyses, always in the same order: what each found and how sure it is (or how much more data it needs) |
| 3+ | 8. Blood pressure log | Every reading from the last 30 days, with pulse and notes |
| Last | 9+. Test results, medication dates, standing-up checks, Watch alerts, what these show | Only there if there are any |

Anything missing shows "–" instead of moving things around.

**English and Chinese:** an **English | 中文** switch at the top of every dashboard (and the published site)
switches all the cards, goals, charts and insights between English and Simplified Chinese. The translations were
written by hand. The doctor report and PDF stay in English for the doctor.

**Explanations:** every card, goal, chart and insight has a small **?**. Hovering over it on a computer, or tapping it
on a phone, shows what the number means in plain words (in the chosen language). Edit them in
`healthdash/explanations.py`.

**Editing the code:** the Python is written in a plain style (functions, lists and dictionaries; no classes) with
comments in everyday English. Start with [docs/CODE_GUIDE.md](docs/CODE_GUIDE.md). To add an analysis, see
[docs/ADDING_INSIGHTS.md](docs/ADDING_INSIGHTS.md). Every HealthKit type is stored, including ones not analyzed
yet, so new analyses work on old imports.

## Publishing to health.jascui.com

1. In each person's *Profile*, set a **passphrase** (the suggested 6-word one is good). Give it to them in person
   or by text, never in the same message as the link. People without a passphrase are not published.
2. *Publish → Build.* The encrypted site is written to `~/HealthDash/site` (an `index.html`, static JS/CSS and one
   encrypted blob per person with a random file name).
3. Deploy that folder as its own Vercel project (separate from the personal_website project):
   ```bash
   npm i -g vercel
   cd ~/HealthDash/site && vercel link     # once: create project "health-jascui"
   vercel deploy --prod --yes
   ```
   In Vercel → project → Domains, add `health.jascui.com` (Vercel shows the DNS record to add if needed).
4. Keep it up to date by itself: in *Publish → Settings*, tick *Rebuild and deploy automatically whenever data
   changes*. Once the folder is linked (step 3), the deploy command fills itself in. Any import (upload or inbox
   folder), new or deleted reading, goal or passphrase change then republishes the site within about a minute. A burst of changes
   publishes once. Whenever the website is behind (new readings, a changed
   profile, a failed deploy, or a new version of HealthDash), every page on the Mac shows **● Update needed** next to
   *Publish*. The last result shows at the top of the Publish page and in `~/HealthDash/healthdash.log`.
   HealthDash has to be running for this, so run `make launchagent` once to keep it running whenever you're logged in.
   After `git pull`, run `make restart` so the running copy picks up the new code.

The site sends `noindex`, `no-store` and a strict Content-Security-Policy (`vercel.json`, plus `_headers` for
Cloudflare Pages/Netlify). The site lists no names: whichever dashboard the passphrase opens is the one shown.
*Remember on this device* stores the passphrase in that browser only.

**Several accounts:** once a dashboard is open, the name at the top is a menu: switch between people, *Add another
account* (another passphrase), or sign out of one. *Lock* signs the device out of all of them.

**Linked accounts:** in *Publish → Linked accounts*, tick whose dashboards each person can also open. Their own
passphrase then opens those too, after the next Build and deploy. Links are view-only and go one step: if A can open B's
and B can open C's, A can't open C's. Unticking one takes effect with the next deploy.

**If a passphrase doesn't work on the site:** use *Publish → Test a passphrase*. It says whether the passphrase
is a typo, or right but newer than the site (then Build and deploy again). *Profile → Show* reveals the saved one.

**Strength:** the site is only as strong as the passphrase. Anyone can download the encrypted files and guess
offline, so use the random 6-word suggestion (~51 bits, with 600k PBKDF2 rounds per guess), not something memorable.
For a login in front of it as well, put the site behind Cloudflare Access (needs jascui.com DNS on Cloudflare).

## The phone app (recording blood pressure)

| | | |
|---|---|---|
| ![Recording](docs/screenshots/phone-app-record.png) | ![Main screen](docs/screenshots/phone-app-home.png) | ![Settings](docs/screenshots/phone-app-settings.png) |

A small app for the parents' phones at `health.jascui.com/bp/`, in Chinese or English. It opens on a big number
pad: type the numbers off the cuff (it moves to the next box by itself) and press Save. The date is always shown, and
they can record as many readings a day as they like. The main screen marks each number on a scale
of the American Heart Association categories, with the 7-day average and days in a row. It sends
a daily reminder, and sends a second one in the evening if they forgot. Nobody is reminded on a day they've already
recorded in the app. Without internet, readings wait on the phone and go later.

```
phone ──encrypted reading──► mailbox on Vercel ◄──collects every 2 minutes── your Mac
```

**Set it up once** (also on the *Publish* page):

1. In Vercel, open the project → **Storage** → create an **Upstash for Redis** database (the free plan is enough) and
   connect it to the project. Already used your free database? Share it: copy its `UPSTASH_REDIS_REST_URL` and
   `UPSTASH_REDIS_REST_TOKEN` into the project's **Settings → Environment Variables** (Production) instead. Everything
   this app stores there starts with `healthdash:`, so it stays apart from your other project.
2. *Publish → Settings*: fill in the site address, tick **Phone app**, save, then **Build and deploy**. If the deploy
   complains about `schedules`, run `npm i -g vercel@latest`.
3. On each iPhone (iOS 16.4 or newer), open `https://health.jascui.com/bp/` **in Safari** → Share → **Add to Home
   Screen**. WeChat's built-in browser can't do this.
4. Open it **from the new icon**, type that person's passphrase once, and turn on reminders. *Settings → Send a test
   notification* checks that they arrive.

Readings appear on the dashboard within a couple of minutes while HealthDash is running on the Mac; otherwise they
wait in the mailbox. Tick automatic publishing too if the website's dashboard should show them.

**What the website can see:** the readings are locked on the phone (AES-256-GCM) with a key only the phone and the
Mac have, and are removed once the Mac has saved them. The mailbox does hold, unlocked: the date of the latest reading,
reminder times, time zone, language and the phone's notification address. That's what it takes to send reminders.
Changing a passphrase doesn't disconnect phones that are already set up.

**Timing:** Vercel's free plan checks every 15 minutes, so a reminder can be up to 30 minutes late; while the Mac is
on, it's within about 2 minutes.

## Security notes

* Local server: `127.0.0.1` only, no accounts needed (it's your Mac).
* Imports: the zip is read in place (never extracted to disk); zip-bomb and size limits; XML parsed with entity
  expansion, DTD loading and network access disabled.
* Keep FileVault on; Time Machine backups will include `~/HealthDash`.
* Health data is git-ignored (`*.duckdb`, `*.zip`, `export*.xml`, `site/`, `demo_home/`).

## Project layout

```
healthdash/
  db.py                    the database: tables, and helpers to read/write them
  ingest/apple_export.py   reads export.zip from the Health app (fast, skips duplicates)
  ingest/apple_types.py    Apple's names and units -> our short names, US units
  ingest/blood_pressure.py typed-in readings, CSV import, tags
  importer.py              one entry point for any file; background imports; inbox folders
  labs.py                  numbers from test reports: units, checks, saving
  heart_risk.py            the American Heart Association's 10-year risk formula (PREVENT)
  standing.py              the standing-up check
  watch_alerts.py          the Watch's own health alerts
  visit.py                 the Visit page and the one-page summary for the doctor
  weather.py               looks up the outdoor temperature for the person's city
  metrics.py               the daily summary (no double-counted steps, sleep nights)
  analysis.py              loads one person's data; sittings; statistics helpers
  insights/                the analyses, one file per area; the list is in insights/__init__.py
  goals.py                 daily goals and how often each was hit (GOAL_TYPES = what's on offer)
  report.py                the doctor report: what goes in it, and drawing the PDF
  payload.py               everything one dashboard shows, as one dictionary
  publish.py               builds the encrypted website
  phone.py                 collects the readings typed into the phone app
  web/phone/, web/api/     the phone app, and the mailbox + reminders that run on Vercel
  web/app.py               the local dashboard (one function per page)
  web/templates, static    page layouts, styling, charts
  cli.py                   `healthdash serve / import / publish / demo`
  synth.py                 makes realistic fake data (demo + tests)
tests/                     automatic checks (`make test`)
docs/CODE_GUIDE.md         a plain-English tour of the code
```
