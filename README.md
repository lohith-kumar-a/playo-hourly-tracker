# GSP Rally One Playo hourly tracker

Tracks the public Playo booking page for venue 6872c128-cf58-4acf-bd9f-b29cc13232da.

## Defaults
- 7 courts
- Date: 2026-12-04 (change with repository variable TARGET_DATE, YYYY-MM-DD)
- Slots: 06:00 to 22:00, one-hour intervals
- GitHub Actions schedule: hourly at minute 0 UTC (05:30 India time; GitHub may delay scheduled starts)
- CSV written to data/playo_YYYY-MM-DD.csv

## Important validation warning
The supplied screenshot establishes the booking form and Court dropdown behavior, but the automation selectors have NOT yet been validated against Playo's live DOM. The first workflow run is a diagnostic test, not proof of reliable tracking. If options cannot be detected, the script records an ERROR rather than silently reporting zero. Verify a few counts against the visible Playo page before relying on the history.

## Run
Open Actions -> Playo hourly availability -> Run workflow.

For a different date, go to Settings -> Secrets and variables -> Actions -> Variables and add TARGET_DATE.

## Permissions
The workflow needs Actions enabled and repository workflow permissions allowing contents write so it can commit CSV history.
