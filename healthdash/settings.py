"""Small app-wide settings stored next to the database (~/HealthDash/settings.json)."""

from __future__ import annotations

import json

from . import config

DEFAULTS = {
    "auto_publish": False,       # rebuild (and deploy) the site after every import
    "deploy_command": "",        # e.g. "vercel deploy --prod --yes" (run inside the site folder)
    "site_url": "",              # e.g. "https://health.jascui.com" (shown in the UI only)
}


def load() -> dict:
    path = config.home() / "settings.json"
    data = dict(DEFAULTS)
    if path.exists():
        try:
            data.update({k: v for k, v in json.loads(path.read_text()).items() if k in DEFAULTS})
        except json.JSONDecodeError:
            pass
    return data


def save(values: dict):
    data = load()
    data.update({k: v for k, v in values.items() if k in DEFAULTS})
    (config.home() / "settings.json").write_text(json.dumps(data, indent=2))
