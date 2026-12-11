# Schedule and retry plan

**Refresh:** WHO publishes DON items irregularly, so run weekly (Monday 06:00 UTC).

Linux cron (UTC server):
```
0 6 * * 1  cd /path/to/outbreak_tracker && python -m src.pipeline >> logs/cron.log 2>&1
```
Windows Task Scheduler: weekly trigger, action `python -m src.pipeline`, start in the project folder.

**Retry plan:** API calls retry 5 times with exponential backoff (2^n s, honouring Retry-After).
If a run still fails, the pipeline exits with code 1 and keeps the previous raw/final files untouched;
cron re-runs the next day (`0 6 * * 2-4` as a fallback). Cached pages are never re-downloaded.
