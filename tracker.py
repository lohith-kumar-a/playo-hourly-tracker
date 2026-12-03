from __future__ import annotations

import csv
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import Locator, Page, sync_playwright

URL = "https://playo.co/booking?venueId=6872c128-cf58-4acf-bd9f-b29cc13232da"
IST = ZoneInfo("Asia/Kolkata")
TARGET_DATE = os.getenv("TARGET_DATE", "").strip() or datetime.now(IST).date().isoformat()
TOTAL_COURTS = int(os.getenv("VENUE_COURTS", "7"))
START_HOUR = int(os.getenv("START_HOUR", "6"))
END_HOUR = int(os.getenv("END_HOUR", "23"))  # exclusive; 22:00 is last slot
OUT = Path("data")
OUT.mkdir(exist_ok=True)
CSV_PATH = OUT / f"playo_{TARGET_DATE}.csv"


def save_diagnostics(page: Page, prefix: str = "playo") -> None:
    OUT.mkdir(exist_ok=True)
    try:
        page.screenshot(path=str(OUT / f"{prefix}-diagnostic.png"), full_page=True)
    except Exception:
        pass
    try:
        (OUT / f"{prefix}-diagnostic.html").write_text(page.content(), encoding="utf-8")
    except Exception:
        pass
    try:
        controls = page.locator("button, input, select, [role=listbox], [role=option]").evaluate_all(
            "els => els.map(e => ({tag:e.tagName,text:(e.innerText||'').trim().slice(0,160),"
            "aria:e.getAttribute('aria-label'),expanded:e.getAttribute('aria-expanded'),"
            "controls:e.getAttribute('aria-controls'),role:e.getAttribute('role'),"
            "placeholder:e.getAttribute('placeholder')}))"
        )
        (OUT / f"{prefix}-controls.json").write_text(json.dumps(controls, indent=2), encoding="utf-8")
    except Exception:
        pass


def date_button(page: Page) -> Locator:
    # Confirmed in the captured Playo HTML: Date is a Headless UI Popover button.
    candidates = page.locator("button").filter(
        has_text=re.compile(r"^\s*\d{4}-\d{2}-\d{2}\s*$")
    )
    for button in candidates.all():
        if button.is_visible():
            return button
    raise RuntimeError("Could not find Playo's visible YYYY-MM-DD date button")


def select_date(page: Page, target: date) -> None:
    trigger = date_button(page)
    trigger.click()
    page.wait_for_timeout(250)

    if trigger.get_attribute("aria-expanded") != "true":
        raise RuntimeError("Playo date popover did not open")
    panel_id = trigger.get_attribute("aria-controls")
    # Attribute selector is intentional: Headless UI IDs contain colons.
    panel = page.locator(f'[id="{panel_id}"]') if panel_id else page.locator('[data-headlessui-state="open"]')
    panel.wait_for(state="visible", timeout=5000)

    target_iso = target.isoformat()
    target_long = target.strftime("%A, %B %-d, %Y")
    target_short = target.strftime("%B %-d, %Y")

    # Navigate only through an explicitly labelled next-month control.
    for _ in range(24):
        panel_text = re.sub(r"\s+", " ", panel.inner_text()).strip()
        if target.strftime("%B %Y").lower() in panel_text.lower():
            break
        next_buttons = panel.locator('button[aria-label*="next" i], button[title*="next" i]')
        if not next_buttons.count():
            save_diagnostics(page, "playo-calendar")
            raise RuntimeError(
                f"Calendar is open but its next-month button is not labelled. "
                f"Visible calendar text: {panel_text[:500]}"
            )
        next_buttons.first.click()
        page.wait_for_timeout(100)
    else:
        raise RuntimeError("Could not navigate Playo calendar to target month")

    chosen = None
    for btn in panel.locator("button").all():
        if not btn.is_visible() or btn.is_disabled():
            continue
        text = re.sub(r"\s+", " ", btn.inner_text()).strip()
        aria = (btn.get_attribute("aria-label") or "").strip()
        title = (btn.get_attribute("title") or "").strip()
        metadata = " ".join([aria, title, btn.get_attribute("data-date") or ""])
        if (
            target_iso in metadata
            or target_long.lower() in metadata.lower()
            or target_short.lower() in metadata.lower()
        ):
            chosen = btn
            break
        if text == str(target.day):
            classes = (btn.get_attribute("class") or "").lower()
            if not any(token in classes for token in ("outside", "adjacent", "disabled")):
                chosen = btn

    if chosen is None:
        save_diagnostics(page, "playo-calendar")
        raise RuntimeError(f"Target date {target_iso} is not selectable in the visible Playo calendar")

    chosen.click()
    page.wait_for_timeout(500)
    selected = re.sub(r"\s+", " ", date_button(page).inner_text()).strip()
    if selected != target_iso:
        raise RuntimeError(f"Playo date mismatch: expected {target_iso}, UI shows {selected}")


def field_button(page: Page, heading: str) -> Locator:
    # Captured HTML confirms each h3 field heading is followed by its button.
    heading_node = page.locator("h3").filter(
        has_text=re.compile(rf"^\s*{re.escape(heading)}\s*$")
    )
    if not heading_node.count():
        raise RuntimeError(f"Could not find the {heading} field heading")
    button = heading_node.first.locator("xpath=following-sibling::div[1]//button")
    if not button.count() or not button.first.is_visible():
        raise RuntimeError(f"Could not find visible {heading} dropdown button")
    return button.first


def open_control_listbox(page: Page, trigger: Locator, label: str) -> Locator:
    trigger.click()
    page.wait_for_timeout(150)
    controls = trigger.get_attribute("aria-controls")
    if not controls:
        raise RuntimeError(f"{label}: opened dropdown did not expose aria-controls")
    listbox = page.locator(f'[id="{controls}"]')
    listbox.wait_for(state="visible", timeout=3000)
    return listbox


def choose_time(page: Page, hour: int) -> str:
    label = f"{hour % 12 or 12:02d}:00 {'AM' if hour < 12 else 'PM'}"
    trigger = field_button(page, "Start Time")
    listbox = open_control_listbox(page, trigger, "Start Time")
    try:
        option = listbox.get_by_role("option", name=label, exact=True)
        if not option.count():
            raise RuntimeError(f"Start-time option not found: {label}")
        option.first.click()
    except Exception:
        page.keyboard.press("Escape")
        raise

    page.wait_for_timeout(250)
    shown = re.sub(r"\s+", " ", trigger.inner_text()).strip()
    if shown != label:
        raise RuntimeError(f"Start-time mismatch: expected {label}, UI shows {shown}")
    return label


def read_available_courts(page: Page) -> list[str]:
    trigger = field_button(page, "Court")
    listbox = open_control_listbox(page, trigger, "Court")
    names: set[str] = set()
    try:
        # Read every option, scrolling the actual listbox if it is clipped.
        previous_position = None
        for _ in range(20):
            for option in listbox.get_by_role("option").all():
                if option.is_visible():
                    name = re.sub(r"\s+", " ", option.inner_text()).strip()
                    if name:
                        names.add(name)

            position = listbox.evaluate(
                "el => ({top:el.scrollTop,height:el.scrollHeight,client:el.clientHeight})"
            )
            if position["top"] + position["client"] >= position["height"] - 2:
                break
            if position == previous_position:
                break
            previous_position = position
            listbox.evaluate("el => { el.scrollTop = el.scrollHeight; }")
            page.wait_for_timeout(100)

        if not names:
            menu_text = re.sub(r"\s+", " ", listbox.inner_text()).strip().lower()
            if menu_text and not any(
                phrase in menu_text
                for phrase in ("no courts", "no slots", "not available", "unavailable")
            ):
                raise RuntimeError(f"Court list opened but its contents were not understood: {menu_text[:300]}")
            # A genuinely empty, opened listbox means no courts are available.
            if listbox.get_by_role("option").count() != 0:
                raise RuntimeError("Court options exist but their names could not be read")

        if len(names) > TOTAL_COURTS:
            raise RuntimeError(
                f"Detected {len(names)} options, more than venue total {TOTAL_COURTS}: {sorted(names)}"
            )
        return sorted(names)
    finally:
        page.keyboard.press("Escape")


def write_rows(rows: list[list[str]]) -> None:
    new_file = not CSV_PATH.exists()
    with CSV_PATH.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if new_file:
            writer.writerow([
                "checked_at_ist", "date", "slot", "available_courts",
                "booked_estimate", "court_names", "status"
            ])
        writer.writerows(rows)


def main() -> int:
    target = date.fromisoformat(TARGET_DATE)
    if TOTAL_COURTS < 1 or not (0 <= START_HOUR < END_HOUR <= 24):
        raise ValueError("Invalid court count or hour range")

    checked_at = datetime.now(IST).isoformat(timespec="seconds")
    rows: list[list[str]] = []
    fatal_error: str | None = None

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(
            viewport={"width": 1440, "height": 1100},
            locale="en-IN",
            timezone_id="Asia/Kolkata",
        )
        try:
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            page.get_by_text("GSP RALLY ONE", exact=True).wait_for(state="visible", timeout=30000)
            page.wait_for_timeout(1500)
            select_date(page, target)

            for hour in range(START_HOUR, END_HOUR):
                slot = f"{hour:02d}:00"
                try:
                    label = choose_time(page, hour)
                    page.wait_for_timeout(350)
                    courts = read_available_courts(page)
                    available = len(courts)
                    rows.append([
                        checked_at, TARGET_DATE, label, str(available),
                        str(TOTAL_COURTS - available), "; ".join(courts), "ok"
                    ])
                    print(
                        f"{label}: {available} available, "
                        f"{TOTAL_COURTS - available} estimated booked"
                    )
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    rows.append([checked_at, TARGET_DATE, slot, "", "", "", f"ERROR: {message}"])
                    print(f"{slot}: {message}", file=sys.stderr)
                    save_diagnostics(page, f"playo-{hour:02d}")
        except Exception as exc:
            fatal_error = f"{type(exc).__name__}: {exc}"
            print(f"FATAL: {fatal_error}", file=sys.stderr)
            save_diagnostics(page)
            rows.append([checked_at, TARGET_DATE, "ALL", "", "", "", f"FATAL: {fatal_error}"])
        finally:
            browser.close()

    write_rows(rows)

    # Show the data directly in the GitHub Actions run's Summary tab.
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if summary_path:
        successful = [row for row in rows if row[-1] == "ok"]
        failed = [row for row in rows if row[-1] != "ok"]
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write(f"\n## Playo availability — {TARGET_DATE}\n\n")
            summary.write(f"Checked at (IST): {checked_at}\n\n")
            summary.write(
                f"Successful slots: **{len(successful)}** · "
                f"Failed slots: **{len(failed)}**\n\n"
            )
            if successful:
                summary.write("| Slot | Available | Estimated booked |\n|---|---:|---:|\n")
                for row in successful:
                    summary.write(f"| {row[2]} | {row[3]} | {row[4]} |\n")
            if failed:
                summary.write("\n### Errors\n")
                for row in failed:
                    summary.write(f"- **{row[2]}:** {row[6]}\n")

    failures = sum(1 for row in rows if row[-1] != "ok")
    print(f"Saved {len(rows)} rows to {CSV_PATH}; {failures} rows need attention")
    return 1 if fatal_error or failures == len(rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
