# HealthDash: everyday commands. Run `make setup` once, then `make run`.
PY ?= python3
VENV := .venv
BIN := $(VENV)/bin

.PHONY: setup run demo demo-run test publish deploy launchagent app restart

setup:            ## create the virtualenv and install everything
	$(PY) -m venv $(VENV)
	$(BIN)/pip install --upgrade pip
	$(BIN)/pip install -e ".[dev]"

run:              ## start the local dashboard (http://127.0.0.1:8765)
	$(BIN)/healthdash serve

demo:             ## build a separate demo data folder with synthetic Dad + Mom
	$(BIN)/healthdash demo

demo-run: demo    ## run the dashboard on the demo data
	$(BIN)/healthdash --home demo_home serve

test:
	$(BIN)/pytest -q

publish:          ## build the encrypted static site into ~/HealthDash/site
	$(BIN)/healthdash publish

deploy: publish   ## publish, then push the site to Vercel (see README)
	cd ~/HealthDash/site && vercel deploy --prod --yes

launchagent:      ## start the dashboard automatically when you log in (macOS)
	./scripts/install_launchagent.sh

restart:          ## stop every running copy of the dashboard and start it again (after updating the code)
	./scripts/restart.sh

app:              ## make HealthDash.app (double-click to open your side; macOS)
	./scripts/make_mac_app.sh
