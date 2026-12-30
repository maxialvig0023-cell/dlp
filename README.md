# Paris park waits

Unofficial 15-minute wait forecasts for the two Disneyland Paris parks. The page in `docs/` updates the rest of the day from live waits while it is open.

- `design/design.md`: what it does and why
- `pipeline/`: downloads past waits, tests the models, writes `docs/data/`
- `docs/`: the site, plain HTML, CSS and JavaScript

## Rebuild the forecast

```sh
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python pipeline/fetch.py
.venv/bin/python pipeline/build.py      # about a minute
.venv/bin/python -m pytest tests && node --test tests/*.test.mjs
```

Edit school holidays and ride closures in `pipeline/config.json`.

## Credits

Powered by [Queue-Times.com](https://queue-times.com/) and [ThemeParks.wiki](https://themeparks.wiki). Past waits come through [danishdynamite/disneyland-paris-wait-times](https://github.com/danishdynamite/disneyland-paris-wait-times), weather from [Open-Meteo](https://open-meteo.com/). Not connected to Disney.
