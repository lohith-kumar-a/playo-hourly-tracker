import csv, os, re, sys
from pathlib import Path
from datetime import datetime
from playwright.sync_api import sync_playwright

URL = "https://playo.co/booking?venueId=6872c128-cf58-4acf-bd9f-b29cc13232da"
DATE = os.getenv("TARGET_DATE", "2026-12-04")
TOTAL = int(os.getenv("VENUE_COURTS", "7"))
START, END = int(os.getenv("START_HOUR", "6")), int(os.getenv("END_HOUR", "23"))
OUT = Path("data"); OUT.mkdir(exist_ok=True)
CSV = OUT / f"playo_{DATE}.csv"

def visible_text(locator):
    try:
        return [re.sub(r"\s+", " ", x).strip() for x in locator.all_text_contents()]
    except Exception:
        return []

def choose_time(page, hour):
    label = f"{hour % 12 or 12}:00 {'AM' if hour < 12 else 'PM'}"
    # Inspect common custom-select patterns; choose exact visible option.
    candidates = page.get_by_text(re.compile(r"^Start Time$", re.I))
    if candidates.count():
        candidates.first.click()
    option = page.get_by_text(label, exact=True)
    if option.count():
        option.first.click()
    else:
        fields = page.locator('input[type="time"]')
        if fields.count():
            fields.first.fill(f"{hour:02d}:00")
            fields.first.dispatch_event("change")
        else:
            raise RuntimeError(f"Start-time option not found: {label}")
    return label

def select_date(page):
    date_inputs = page.locator('input[type="date"]')
    if date_inputs.count():
        date_inputs.first.fill(DATE)
        date_inputs.first.dispatch_event("change")
        return
    # Playo renders the date as a Headless UI popover button, not an input.
    date_button = page.locator("button").filter(has_text=re.compile(r"^\\s*\\d{4}-\\d{2}-\\d{2}\\s*$"))
    if date_button.count():
        date_button.first.click()
        page.wait_for_timeout(500)
        OUT.mkdir(exist_ok=True)
        page.screenshot(path=str(OUT / "playo-calendar-open.png"), full_page=True)
        (OUT / "playo-calendar-open.html").write_text(page.content(), encoding="utf-8")
        visible_buttons = []
        for btn in page.locator("button").all():
            try:
                if btn.is_visible():
                    visible_buttons.append({
                        "text": btn.inner_text().strip(),
                        "aria": btn.get_attribute("aria-label"),
                        "title": btn.get_attribute("title"),
                        "disabled": btn.is_disabled()
                    })
            except Exception:
                pass
        import json
        (OUT / "playo-calendar-buttons.json").write_text(json.dumps(visible_buttons, indent=2), encoding="utf-8")
        print("CALENDAR BUTTONS:")
        print(json.dumps(visible_buttons, indent=2))
        print("CALENDAR TEXT:")
        print(page.locator("body").inner_text()[:6000])
        raise RuntimeError("Calendar opened; inspect calendar diagnostics to select the target date safely")
    # Capture the live Playo controls so selectors can be adapted from evidence.
    OUT.mkdir(exist_ok=True)
    page.screenshot(path=str(OUT / "playo-diagnostic.png"), full_page=True)
    (OUT / "playo-diagnostic.html").write_text(page.content(), encoding="utf-8")
    details = []
    for el in page.locator("input, button, [role=button], [role=combobox], select").all():
        try:
            if el.is_visible():
                details.append({
                    "tag": el.evaluate("(e) => e.tagName"),
                    "text": el.inner_text()[:160],
                    "placeholder": el.get_attribute("placeholder"),
                    "aria_label": el.get_attribute("aria-label"),
                    "type": el.get_attribute("type"),
                    "value": el.input_value() if el.evaluate("(e) => e.tagName === 'INPUT'") else None
                })
        except Exception:
            pass
    import json
    (OUT / "playo-controls.json").write_text(json.dumps(details, indent=2), encoding="utf-8")
    print("DATE PICKER DIAGNOSTICS:")
    print(json.dumps(details, indent=2))
    print("VISIBLE PAGE TEXT:")
    print(page.locator("body").inner_text()[:5000])
    raise RuntimeError("Date picker not recognized; diagnostic screenshot, HTML and controls saved under data/")

def read_court_options(page):
    # Open Court dropdown, then inspect actual option/listbox nodes.
    court_label = page.get_by_text("Court", exact=True)
    if court_label.count():
        court_label.first.click()
    placeholder = page.get_by_text(re.compile("Select Court", re.I))
    if placeholder.count():
        placeholder.first.click()
    page.wait_for_timeout(400)
    options = page.locator('[role="option"], [role="listbox"] [role="option"]')
    names = set()
    for item in options.all():
        try:
            if item.is_visible():
                text = re.sub(r"\s+", " ", item.inner_text()).strip()
                if text and re.search(r"court", text, re.I):
                    names.add(text)
        except Exception:
            pass
    # For a non-ARIA custom dropdown, capture court-named elements inside
    # the visible dropdown/menu. Do not count page headings or stale text.
    if not names:
        for selector in ['[role="listbox"]', '[role="menu"]', '[class*="menu"]', '[class*="dropdown"]']:
            menus = page.locator(selector)
            for menu in menus.all():
                try:
                    if menu.is_visible():
                        for line in menu.inner_text().splitlines():
                            line = re.sub(r"\s+", " ", line).strip()
                            if re.search(r"court", line, re.I):
                                names.add(line)
                except Exception:
                    pass
    if not names:
        raise RuntimeError("No court options detected; inspect screenshot/DOM before trusting counts")
    return sorted(names)

def main():
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1100})
        page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        select_date(page)
        page.wait_for_timeout(1200)
        for hour in range(START, END):
            label = f"{hour:02d}:00"
            try:
                label = choose_time(page, hour)
                page.wait_for_timeout(900)
                names = read_court_options(page)
                available = len(names)
                if available > TOTAL:
                    raise RuntimeError(f"Detected {available} options, more than venue total {TOTAL}; count needs review")
                rows.append([stamp, DATE, label, available, TOTAL-available, "; ".join(names), "ok"])
                print(f"{label}: {available} available, {TOTAL-available} estimated booked")
            except Exception as e:
                rows.append([stamp, DATE, label, "", "", "", f"ERROR: {type(e).__name__}: {e}"])
                print(f"{label}: {e}", file=sys.stderr)
        browser.close()
    new = not CSV.exists()
    with CSV.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new: w.writerow(["checked_at","date","slot","available","booked_estimate","court_names","status"])
        w.writerows(rows)

if __name__ == "__main__": main()
