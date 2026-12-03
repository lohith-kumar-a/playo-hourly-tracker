# GSP Rally One — Playo availability tracker

Tracks the public Playo booking form for GSP Rally One (venue ID `6872c128-cf58-4acf-bd9f-b29cc13232da`).

## Tracking configuration

- Total courts: 7
- Slots: 06:00 through 22:00, one-hour intervals
- Duration: 1 hour
- Time zone: Asia/Kolkata
- Date: current India date by default. Set the Actions repository variable `TARGET_DATE` to a `YYYY-MM-DD` value to track another date.
- Schedule: hourly GitHub Actions cron. GitHub scheduled runs can be delayed and are not guaranteed to start at the exact minute.

## Where results appear

- **Actions → latest run → Summary:** slot-by-slot results table and any errors.
- **`data/playo_YYYY-MM-DD.csv`:** append-only history committed to this repository.
- **Run artifact:** `playo-run-N` contains CSV and diagnostics (screenshots, HTML, control metadata) for 14 days.

The CSV includes check timestamp in IST, target date, slot, available court count, estimated booked count (7 minus available), court names, and status. A parsing failure is stored as an error, never silently converted to zero availability.

## Set a target date

Go to **Settings → Secrets and variables → Actions → Variables → New repository variable**:

- Name: `TARGET_DATE`
- Value: `YYYY-MM-DD`

Delete the variable to default to the current date in India.

## Important validation note

The supplied captured Playo HTML confirms the booking form's Date control is a Headless UI popover button and the Start Time and Court controls are Headless UI listbox buttons. The captured artifact was taken with the calendar closed; it does not expose the open calendar's day-cell markup. The updated tracker uses the open popover's visible month heading and accessible day buttons, verifies the selected date in the form, and saves diagnostics if it cannot safely select the date.

The Start Time and Court fields are located relative to their form headings. Court options are read from the opened listbox, including scrollable options. The UI can change at any time, so compare a successful run with the visible Playo booking page before relying on the counts as historical data.

## GitHub Actions

Actions must be enabled. Workflow permissions must allow repository contents write so each run can commit the CSV and diagnostic files.
