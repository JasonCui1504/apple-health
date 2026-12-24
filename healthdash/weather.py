"""
Outdoor temperature, for the "Weather and blood pressure" insight.

Blood pressure tends to run higher in cold weather. To check that for one person, we need the
temperature on the days they measured. It comes from Open-Meteo (open-meteo.com), a free
weather service that needs no account.

What leaves this Mac: the name of the city typed in Profile (once, to look it up), then that
city's rough position and a range of dates. No names, no readings. Without a city, nothing is sent.
"""

import threading
import time
import traceback
from datetime import date, timedelta

import httpx
import pandas as pd

from healthdash import db

CITY_SEARCH = "https://geocoding-api.open-meteo.com/v1/search"
PAST_WEATHER = "https://archive-api.open-meteo.com/v1/archive"
SECONDS_BETWEEN_CHECKS = 6 * 60 * 60
WAKE_UP = threading.Event()   # set when someone's city changes, so it doesn't wait 6 hours


# So that "Boston, MA" works: the weather service only knows the full names.
SHORT_NAMES = {"usa": "united states", "uk": "united kingdom"}
for pair in ("al alabama,ak alaska,az arizona,ar arkansas,ca california,co colorado,ct connecticut,de delaware,"
             "dc district of columbia,fl florida,ga georgia,hi hawaii,id idaho,il illinois,in indiana,ia iowa,ks kansas,"
             "ky kentucky,la louisiana,me maine,md maryland,ma massachusetts,mi michigan,mn minnesota,ms mississippi,"
             "mo missouri,mt montana,ne nebraska,nv nevada,nh new hampshire,nj new jersey,nm new mexico,ny new york,"
             "nc north carolina,nd north dakota,oh ohio,ok oklahoma,or oregon,pa pennsylvania,ri rhode island,"
             "sc south carolina,sd south dakota,tn tennessee,tx texas,ut utah,vt vermont,va virginia,wa washington,"
             "wv west virginia,wi wisconsin,wy wyoming").split(","):
    SHORT_NAMES[pair.split(" ", 1)[0]] = pair.split(" ", 1)[1]


class WeatherProblem(Exception):
    """An error with a message meant for the person using the app."""


def ask(address, parameters):
    try:
        answer = httpx.get(address, params=parameters, timeout=15)
        answer.raise_for_status()
        return answer.json()
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 429:
            raise WeatherProblem("The weather service (open-meteo.com) has had too many requests from this internet "
                                 "connection today. Try again tomorrow.")
        raise WeatherProblem("The weather service (open-meteo.com) isn't working right now. Try again later.")
    except (httpx.HTTPError, ValueError):
        raise WeatherProblem("Couldn't reach the weather service (open-meteo.com). Try again later.")


def find_city(text):
    """
    "Boston" or "Portland, Maine" -> {"city": "Boston, Massachusetts, United States", "latitude", "longitude"}.
    After a comma, the state or country picks between places with the same name.
    """
    name, _, area = text.partition(",")
    places = ask(CITY_SEARCH, {"name": name.strip(), "count": 20, "language": "en", "format": "json"}).get("results") or []
    wanted = [part.strip().lower() for part in area.split(",") if part.strip()]
    for place in places:
        areas = [str(place.get(key) or "").lower() for key in ["admin1", "admin2", "country", "country_code"]]
        if all(part in areas or SHORT_NAMES.get(part) in areas for part in wanted):
            words = [place["name"], place.get("admin1"), place.get("country")]
            # One decimal is within about 5 miles: plenty for the weather, and not an address.
            return {"city": ", ".join(word for word in words if word),
                    "latitude": round(place["latitude"], 1), "longitude": round(place["longitude"], 1)}
    raise WeatherProblem("Couldn't find the city '{}'. Try the nearest bigger city, with the state or country "
                         "written out: Portland, Maine.".format(text.strip()[:60]))


def load_weather(person_id):
    """One row per day, with the column outdoor_temp (daily average, °C)."""
    table = db.query("SELECT day, temp_c AS outdoor_temp FROM weather WHERE person_id = ? ORDER BY day", [person_id])
    table["day"] = pd.to_datetime(table["day"])
    return table.set_index("day")


def update_weather(person):
    """Get the days we don't have yet, from the first blood pressure reading on. Returns how many were added."""
    if person.get("latitude") is None or person.get("longitude") is None:
        return 0
    first_reading = db.query_value("SELECT min(ts) FROM bp_readings WHERE person_id = ?", [person["id"]])
    if first_reading is None or pd.isna(first_reading):
        return 0
    first = max(pd.Timestamp(first_reading).date(), date(1940, 1, 1))
    have = db.query("SELECT min(day) AS first, max(day) AS last FROM weather WHERE person_id = ?", [person["id"]])
    have_first, have_last = have.iloc[0]["first"], have.iloc[0]["last"]
    if not pd.isna(have_last) and pd.Timestamp(have_first).date() <= first:
        first = pd.Timestamp(have_last).date() + timedelta(days=1)
    last = date.today() - timedelta(days=1)   # today isn't over yet
    if first > last:
        return 0
    answer = ask(PAST_WEATHER, {"latitude": person["latitude"], "longitude": person["longitude"],
                                "start_date": first.isoformat(), "end_date": last.isoformat(),
                                "daily": "temperature_2m_mean", "timezone": "auto"})
    daily = answer.get("daily") or {}
    rows = []
    for day, temperature in zip(daily.get("time") or [], daily.get("temperature_2m_mean") or []):
        if temperature is not None:   # the last few days are often not ready yet
            rows.append({"person_id": person["id"], "day": pd.Timestamp(day), "temp_c": float(temperature)})
    # The city may have been changed while we waited for the answer; then this is the wrong weather.
    now = db.get_person(person["id"])
    if now is None or (now["latitude"], now["longitude"]) != (person["latitude"], person["longitude"]):
        return 0
    return db.insert_new_rows("weather", pd.DataFrame(rows, columns=["person_id", "day", "temp_c"]),
                              ["person_id", "day", "temp_c"], ["person_id", "day"])


def set_city(person_id, place):
    """Remember a new city (or None), and forget the old city's weather."""
    place = place or {"city": None, "latitude": None, "longitude": None}
    db.update_person(person_id, **place)
    db.execute("DELETE FROM weather WHERE person_id = ?", [person_id])
    WAKE_UP.set()


def check_everyone(when_changed=None):
    for person in db.get_people():
        had_some = db.query_value("SELECT count(*) FROM weather WHERE person_id = ?", [person["id"]])
        try:
            added = update_weather(person)
        except WeatherProblem as problem:
            print("Weather:", problem, flush=True)
            continue
        # A few more days hardly change anything; only the first batch is worth republishing for.
        if added and not had_some and when_changed is not None:
            when_changed(person["id"])


def start_weather_helper(when_changed=None):
    def keep_checking():
        while True:
            WAKE_UP.clear()
            try:
                check_everyone(when_changed)
            except Exception:   # keep the helper alive whatever happens
                traceback.print_exc()
            WAKE_UP.wait(SECONDS_BETWEEN_CHECKS)
            time.sleep(1)
    threading.Thread(target=keep_checking, daemon=True).start()
