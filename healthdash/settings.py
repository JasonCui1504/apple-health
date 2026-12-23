"""A few app-wide settings, saved in ~/HealthDash/settings.json."""

import json

from healthdash import config

DEFAULTS = {
    "auto_publish": False,   # rebuild (and deploy) the website after every import
    "deploy_command": "",    # e.g. "vercel deploy --prod --yes" (run inside the site folder)
    "site_url": "",          # e.g. "https://health.jascui.com" (where the phone app's readings are collected)
    "phone_app": False,      # put the phone app on the website, and collect readings from it
}


def load():
    values = dict(DEFAULTS)
    path = config.home() / "settings.json"
    if path.exists():
        try:
            saved = json.loads(path.read_text())
        except json.JSONDecodeError:
            saved = {}
        for key in DEFAULTS:
            if key in saved:
                values[key] = saved[key]
    return values


def save(new_values):
    values = load()
    for key in DEFAULTS:
        if key in new_values:
            values[key] = new_values[key]
    (config.home() / "settings.json").write_text(json.dumps(values, indent=2))
