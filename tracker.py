import csv
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from playwright.sync_api import Page, sync_playwright

URL = "https://playo.co/booking?venueId=6872c128-cf58-4acf-bd9f-b29cc13232da"
IST = ZoneInfo("Asia/Kolkata")
TARGET_DATE = os.getenv("TARGET_DATE", "").strip() or datetime.now(IST).date().isoformat()
TOTAL = int(os.getenv("VENUE_COURTS", "7"))
START = int(os.getenv("START_HOUR", "6"))
END = int(os.getenv("END_HOUR", "23"))
OUT = Path("data")
OUT.mkdir(exist_ok=True)
CSV = OUT / f"playo_{TARGET_DATE}.csv"


def diagnostic(page: Page, prefix="playo"):
    OUT.mkdir(exist_ok=True)
    try:
        page.screenshot(path=str(OUT / f"{prefix}.png"), full_page=True)
        (OUT / f"{prefix}.html").write_text(page.content(), encoding="utf-8")
        controls = page.locator("button,input,select,[role=listbox],[role=option]").evaluate_all(
            "els => els.map(e => ({tag:e.tagName,text:(e.innerText||'').trim(),"
            "aria:e.getAttribute('aria-label'),expanded:e.getAttribute('aria-expanded'),"
            "controls:e.getAttribute('aria-controls'),role:e.getAttribute('role')}))"
        )
        (OUT / f"{prefix}-controls.json").write_text(json.dumps(controls, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"Diagnostic capture failed: {exc}", file=sys.stderr)


def date_trigger(page):
    for button in page.locator("button").all():
        if button.is_visible() and re.fullmatch(r"\s*\d{4}-\d{2}-\d{2}\s*", button.inner_text()):
            return button
    raise RuntimeError("Playo date button not found")


def select_date(page, wanted):
    trigger = date_trigger(page)
    trigger.click()
    page.wait_for_timeout(300)
    if trigger.get_attribute("aria-expanded") != "true":
        diagnostic(page, "calendar-open-failed")
        raise RuntimeError("Date popover did not open")

    # Find the visible open Headless UI popover containing the month heading.
    panels = page.locator('[data-headlessui-state="open"]')
    panel = None
    month = wanted.strftime("%B %Y")
    for item in panels.all():
        if item.is_visible():
            text = re.sub(r"\s+", " ", item.inner_text()).strip()
            if re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}", text):
                panel = item
                break
    if panel is None:
        diagnostic(page, "calendar-open")
        raise RuntimeError("Opened date popover, but could not identify its calendar panel")

    # Month navigation is only used when the visible month differs.
    for _ in range(24):
        panel_text = re.sub(r"\s+", " ", panel.inner_text()).strip()
        match = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}", panel_text)
        if not match:
            break
        current = datetime.strptime(match.group(0), "%B %Y").date().replace(day=1)
        target_month = wanted.replace(day=1)
        if current == target_month:
            break
        direction = "next" if target_month > current else "previous"
        buttons = panel.locator(
            f'button[aria-label*="{direction}" i],button[title*="{direction}" i]'
        )
        if not buttons.count():
            diagnostic(page, "calendar-navigation")
            raise RuntimeError(f"Calendar needs {direction} month navigation, but no labelled button exists")
        buttons.first.click()
        page.wait_for_timeout(150)
    else:
        raise RuntimeError("Calendar month navigation exceeded limit")

    # Select by full accessible date first, then by exact day number inside the verified month.
    names = [
        wanted.isoformat(),
        wanted.strftime("%A, %B %-d, %Y"),
        wanted.strftime("%B %-d, %Y"),
        str(wanted.day),
    ]
    selected = None
    for name in names:
        matches = panel.get_by_role("button", name=name, exact=True)
        for button in matches.all():
            if button.is_visible() and not button.is_disabled():
                selected = button
                break
        if selected:
            break
    if selected is None:
        diagnostic(page, "calendar-date-missing")
        raise RuntimeError(f"Day {wanted.day} not found in calendar for {month}")
    selected.click()
    page.wait_for_timeout(400)
    actual = date_trigger(page).inner_text().strip()
    if actual != wanted.isoformat():
        diagnostic(page, "calendar-date-mismatch")
        raise RuntimeError(f"Date mismatch: requested {wanted.isoformat()}, UI shows {actual}")


def field_button(page, heading):
    node = page.locator("h3").filter(has_text=re.compile(rf"^\s*{re.escape(heading)}\s*$"))
    if not node.count():
        raise RuntimeError(f"Form field heading not found: {heading}")
    button = node.first.locator("xpath=following-sibling::div[1]//button")
    if not button.count() or not button.first.is_visible():
        raise RuntimeError(f"Form field button not found: {heading}")
    return button.first


def open_listbox(page, button, field):
    button.click()
    page.wait_for_timeout(200)
    boxes = page.get_by_role("listbox")
    visible = [box for box in boxes.all() if box.is_visible()]
    if not visible:
        diagnostic(page, f"{field.lower()}-listbox")
        raise RuntimeError(f"{field} listbox did not open")
    return visible[-1]


def choose_time(page, hour):
    expected_hour = hour % 12 or 12
    expected_period = "AM" if hour < 12 else "PM"
    trigger = field_button(page, "Start Time")
    box = open_listbox(page, trigger, "Start Time")

    # Playo may render times with or without a leading zero.
    selected = None
    for option in box.get_by_role("option").all():
        text = re.sub(r"\s+", " ", option.inner_text()).strip()
        match = re.fullmatch(r"(\d{1,2}):00\s*(AM|PM)", text, re.I)
        if match and int(match.group(1)) == expected_hour and match.group(2).upper() == expected_period:
            selected = option
            break
    if selected is None:
        page.keyboard.press("Escape")
        raise RuntimeError(f"Time option unavailable for {hour:02d}:00")
    selected.click()
    page.wait_for_timeout(250)
    shown = re.sub(r"\s+", " ", trigger.inner_text()).strip()
    match = re.fullmatch(r"(\d{1,2}):00\s*(AM|PM)", shown, re.I)
    if not match or int(match.group(1)) != expected_hour or match.group(2).upper() != expected_period:
        raise RuntimeError(f"Time selection mismatch for {hour:02d}:00; UI shows {shown}")
    return shown

def available_courts(page):
    trigger = field_button(page, "Court")
    box = open_listbox(page, trigger, "Court")
    names = set()
    try:
        previous = None
        for _ in range(20):
            for option in box.get_by_role("option").all():
                if option.is_visible():
                    value = re.sub(r"\s+", " ", option.inner_text()).strip()
                    if value:
                        names.add(value)
            position = box.evaluate("e => [e.scrollTop,e.scrollHeight,e.clientHeight]")
            if position[0] + position[2] >= position[1] - 2 or position == previous:
                break
            previous = position
            box.evaluate("e => {e.scrollTop=e.scrollHeight}")
            page.wait_for_timeout(100)
        if len(names) > TOTAL:
            raise RuntimeError(f"Found {len(names)} courts, but venue total is {TOTAL}")
        return sorted(names)
    finally:
        page.keyboard.press("Escape")


def main():
    wanted = date.fromisoformat(TARGET_DATE)
    if TOTAL < 1 or not (0 <= START < END <= 24):
        raise ValueError("Invalid court count or time range")
    checked = datetime.now(IST).isoformat(timespec="seconds")
    rows = []
    fatal = None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1100}, locale="en-IN", timezone_id="Asia/Kolkata")
        try:
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            page.get_by_text("GSP RALLY ONE", exact=True).wait_for(state="visible", timeout=30000)
            page.wait_for_timeout(1200)
            select_date(page, wanted)
            for hour in range(START, END):
                slot = f"{hour:02d}:00"
                try:
                    label = choose_time(page, hour)
                    page.wait_for_timeout(300)
                    courts = available_courts(page)
                    rows.append([checked, TARGET_DATE, label, len(courts), TOTAL-len(courts), "; ".join(courts), "ok"])
                    print(f"{label}: {len(courts)} available, {TOTAL-len(courts)} estimated booked")
                except Exception as exc:
                    rows.append([checked, TARGET_DATE, slot, "", "", "", f"ERROR: {type(exc).__name__}: {exc}"])
                    print(f"{slot}: {exc}", file=sys.stderr)
                    diagnostic(page, f"slot-{hour:02d}")
        except Exception as exc:
            fatal = f"{type(exc).__name__}: {exc}"
            rows.append([checked, TARGET_DATE, "ALL", "", "", "", f"FATAL: {fatal}"])
            print(f"FATAL: {fatal}", file=sys.stderr)
            diagnostic(page)
        finally:
            browser.close()

    fresh = not CSV.exists()
    with CSV.open("a", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        if fresh:
            writer.writerow(["checked_at_ist","date","slot","available","booked_estimate","court_names","status"])
        writer.writerows(rows)

    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        good = [r for r in rows if r[-1] == "ok"]
        bad = [r for r in rows if r[-1] != "ok"]
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(f"\n## Playo availability — {TARGET_DATE}\n\n")
            stream.write(f"Checked at IST: {checked}\n\nSuccessful: **{len(good)}** · Errors: **{len(bad)}**\n\n")
            if good:
                stream.write("| Slot | Available | Estimated booked |\n|---|---:|---:|\n")
                for row in good:
                    stream.write(f"| {row[2]} | {row[3]} | {row[4]} |\n")
            for row in bad:
                stream.write(f"\n- **{row[2]}:** {row[6]}\n")

    errors = sum(row[-1] != "ok" for row in rows)
    print(f"Saved {len(rows)} rows to {CSV}; {errors} errors")
    return 1 if fatal or errors == len(rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
