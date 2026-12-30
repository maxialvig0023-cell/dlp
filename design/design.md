# Park wait forecast: design

**Purpose.** Plan ride order for a day at the two Disneyland Paris parks, then correct the plan in the park from live waits. Used on a phone.

**What it must do**
- Forecast the posted standby wait of each ride at exact 15-minute times (9:30, 9:45, ...), with a likely range (8 in 10).
- Use ML where it beats a simple average on past days, and publish both scores.
- Treat school holidays separately from ordinary days, and account for each day's opening and closing time.
- On the day itself, fetch live waits in the browser every minute and re-forecast the rest of the day.
- Show past comparable days next to the forecast, each with its source.

**What it is not.** Not an official Disney product, no head counts, no data download, no accounts, no server. No personal or trip details in the site or repo.

**Approaches considered**
1. *Static page, live data fetched by the browser (chosen).* Free, nothing to keep running; ThemeParks.wiki allows browser calls. Cannot alert while closed.
2. Server with a scheduled job (Cloudflare Workers). Alerts possible, but needs another account and has tight free CPU limits.
3. Scheduled rebuilds only (GitHub Actions). Runs are often late, so not real time.

**Data**
| Need | Source |
|---|---|
| Past waits, every 15 min since 20 Aug 2026 | Queue-Times.com, via the danishdynamite/disneyland-paris-wait-times archive |
| Live waits, today so far, opening hours | ThemeParks.wiki API, no key |
| Weather (display only) | Open-Meteo |
| School holidays | French education ministry |
| Closures | `pipeline/config.json`, each with a link |

The archive has no licence: only hourly averages of selected comparison days are published, credited. Raw data stays in `data/`, which git ignores.

**Limits to state on the page.** No January data. Posted waits, not measured ones. Weather did not improve accuracy in testing.
