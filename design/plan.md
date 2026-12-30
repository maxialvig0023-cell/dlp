# Park wait forecast: implementation plan

**Goal:** a static site in `docs/` with 15-minute ride forecasts that update from live waits.
**Architecture:** Python trains on past waits and writes JSON to `docs/data/`. Plain JavaScript shows it and runs the live model in the browser.
**Tech stack:** Python 3.12, numpy, pandas, scikit-learn; browser ES modules, no build step; `pytest`, `node --test`.
**Spec:** `design/design.md`

## Global constraints
- Slots are 15 minutes, 08:30 to 21:45 Paris time (54 slots). All times are Europe/Paris whatever the device's zone.
- No personal details, no raw data, no local paths in committed files.
- Credits on the page: "Powered by Queue-Times.com" and "Powered by ThemeParks.wiki", both linked.

## Review focus
1. Phone in another time zone: slots still follow Paris time.
2. Live source down or rate limited: plan stays usable and the page says live is off.
3. Ride breaks down mid-day: show "down now", keep the later forecast.
4. Page first opened mid-afternoon: today's earlier waits still load.
5. Forecast files older than the chosen day: say when it was last built.

## Tasks
1. **Load data** `pipeline/data.py`: `load(csv, hours) -> Data(rides, park, days, W[ride,day,slot], hours)`. Tests: slot mapping, name clean-up, single-rider rows dropped, days with a frozen feed dropped.
2. **Plan model** `pipeline/model.py`: `Averages`, `plan_features()`, `fit_plan()`, `forecast_day()`. Tests: no feature uses data newer than the origin; holiday days excluded from ordinary-day averages.
3. **Live model** `pipeline/model.py`: `live_features()`, `fit_live()`, `export_trees()`. Test: exported trees equal scikit-learn.
4. **Evaluate** `pipeline/evaluate.py`: rolling test on days the model has not seen, simple average against ML; the winner is used.
5. **Browser logic** `docs/forecast.js`: Paris time, API parsing, live features, tree scoring. Tests: same numbers as Python on a saved fixture; the review-focus cases.
6. **Page** `docs/index.html`, `style.css`, `app.js`: day and time picker, ride list, day chart, past days, accuracy, sources. Checked in a real browser at phone size, light and dark.
7. **Publish**: identity and privacy check, push, serve `docs/`, check the live address.
