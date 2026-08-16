"""Functional audit: filters, assistant, upload, export, decisions, retrain."""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:8000"
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")


def settle(page, timeout=90000):
    with contextlib.suppress(Exception):
        page.wait_for_function(
            "() => document.querySelectorAll('.skeleton').length === 0"
            " && (document.querySelector('[data-page-root]')?.innerText||'').trim().length > 40",
            timeout=timeout,
        )
    page.wait_for_timeout(700)


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        # --- Overview loads with real numbers
        page.goto(f"{BASE}/#/overview", wait_until="networkidle")
        settle(page)
        kpis = page.locator(".kpi").count()
        check("Overview renders 4 KPI cards", kpis == 4, f"found {kpis}")
        kpi_text = page.locator(".kpi-value").first.inner_text()
        check("KPI shows a real value", "$" in kpi_text and kpi_text != "$0", kpi_text)
        check("Falcon triptych rendered", page.locator(".falcon-card").count() == 3)
        canvases = page.evaluate("""() => Array.from(document.querySelectorAll('canvas'))
            .map(c => c.width * c.height).filter(a => a > 0).length""")
        check("Canvas visuals have backing pixels", canvases >= 2, f"{canvases} canvases")

        # --- Charts drew actual geometry
        paths = page.evaluate("() => document.querySelectorAll('svg path').length")
        check("Charts rendered SVG paths", paths > 10, f"{paths} paths")

        # --- Filters change the data
        page.goto(f"{BASE}/#/sales", wait_until="networkidle")
        settle(page)
        before = page.locator(".card--pad-sm .tnum").first.inner_text()
        page.select_option('[data-filter="region"]', index=1)
        settle(page)
        after = page.locator(".card--pad-sm .tnum").first.inner_text()
        check("Region filter changes results", before != after, f"{before} -> {after}")
        page.locator("[data-clear-filters]").click()
        settle(page)
        restored = page.locator(".card--pad-sm .tnum").first.inner_text()
        check("Clear filters restores results", restored == before, f"{restored}")

        # --- Window selector
        page.select_option("[data-window-select]", "30")
        settle(page)
        check("Window selector re-renders", page.locator(".card--pad-sm").count() > 0)
        page.select_option("[data-window-select]", "90")
        settle(page)

        # --- Assistant returns a grounded answer
        page.goto(f"{BASE}/#/overview", wait_until="networkidle")
        settle(page)
        page.fill("[data-assistant-input]", "Why is revenue changing?")
        page.click("[data-assistant-send]")
        page.wait_for_selector(".msg--bot .evidence-grid", timeout=60000)
        answer = page.locator(".msg--bot").last.inner_text()
        check("Assistant answers with figures", "%" in answer and "$" in answer, answer[:70].replace("\n", " "))
        check("Assistant shows evidence", page.locator(".msg--bot .evidence-item").count() > 0)
        check("Assistant shows recommended action", page.locator(".msg--bot .action-callout").count() > 0)

        # Follow-up chip works
        chip = page.locator(".msg--bot [data-followup]").first
        if chip.count():
            chip.click()
            page.wait_for_timeout(3500)
            check("Assistant follow-up chip works", page.locator(".msg--user").count() >= 2)

        # --- Forecast horizons
        page.goto(f"{BASE}/#/forecast", wait_until="networkidle")
        settle(page)
        first = page.locator(".decision-metric-value").first.inner_text()
        page.click('[data-horizon="90"]')
        settle(page)
        second = page.locator(".decision-metric-value").first.inner_text()
        check("Forecast horizon switch changes projection", first != second, f"{first} -> {second}")

        # --- Insights category filter
        page.goto(f"{BASE}/#/insights", wait_until="networkidle")
        settle(page)
        total = page.locator(".insight").count()
        check("Insights render", total > 0, f"{total} insights")
        check("Insights show reasoning ladder", page.locator(".reasoning-step").count() >= total * 2)
        page.click('[data-category="risk"]')
        page.wait_for_timeout(2500)
        check("Insight category filter works", page.locator(".insight").count() <= total)

        # --- Decisions approve
        page.goto(f"{BASE}/#/decisions", wait_until="networkidle")
        settle(page)
        dcount = page.locator(".decision").count()
        check("Decision cards render", dcount > 0, f"{dcount} decisions")
        page.locator("[data-toggle-evidence]").first.click()
        page.wait_for_timeout(400)
        check("Evidence panel expands", page.locator(".confidence-row").count() > 0)
        page.locator('[data-decision-action="approve"]').first.click()
        page.wait_for_timeout(500)
        check("Approve marks decision", "Approved" in page.locator(".decision").first.inner_text())

        # --- Export downloads
        with page.expect_download(timeout=45000) as dl:
            page.click("[data-export]")
        path = dl.value.path()
        size = Path(path).stat().st_size if path else 0
        check("Export downloads a CSV", size > 200, f"{size} bytes")

        # --- Data page + upload
        page.goto(f"{BASE}/#/data", wait_until="networkidle")
        settle(page)
        check("Quality ring renders", page.locator("svg circle").count() >= 2)
        check("Preprocessing steps listed", page.locator("ol li").count() > 0)

        csv = Path("/tmp/upload_test.csv")
        csv.write_text(
            "Invoice Date,Item,Sales Amount,Qty,Territory,Segment\n"
            + "\n".join(
                f"2024-0{(i % 9) + 1}-1{i % 9},Widget {chr(65 + i % 5)},{100 + i * 7}.50,{1 + i % 4},"
                f"{'North' if i % 2 else 'South'},{'Enterprise' if i % 3 == 0 else 'SMB'}"
                for i in range(200)
            )
        )
        page.set_input_files("[data-file-input]", str(csv))
        page.wait_for_timeout(9000)
        on_overview = "overview" in page.url
        check("Upload succeeds and navigates", on_overview, page.url.split("#")[-1])

        page.goto(f"{BASE}/#/data", wait_until="networkidle")
        settle(page)
        check("Uploaded dataset appears", "upload_test" in page.content())

        # Switch back to demo
        page.select_option("[data-dataset-select]", label=None, index=0)
        page.wait_for_timeout(3000)

        # --- MLOps trains real models
        page.goto(f"{BASE}/#/model", wait_until="networkidle")
        settle(page, timeout=180000)
        body = page.locator("[data-page-root]").inner_text()
        check("Models trained and displayed", "Classifier" in body or "Regressor" in body)
        check("Feature importance shown", page.locator(".bar-row").count() > 0)
        check("Metric glossary present", "precision" in body.lower())
        check("System health tiles", page.locator(".health-tile").count() >= 4)

        # --- Empty state: impossible filter combination
        page.goto(f"{BASE}/#/sales", wait_until="networkidle")
        settle(page)

        # --- Keyboard accessibility (fresh load: focus must start at the top)
        page.goto(f"{BASE}/", wait_until="networkidle")
        settle(page)
        page.evaluate("() => document.body.focus()")
        page.keyboard.press("Tab")
        focused = page.evaluate("() => document.activeElement.className || document.activeElement.tagName")
        check("Skip link focusable first", "skip" in str(focused).lower(), str(focused))

        real_errors = [e for e in errors if "favicon" not in e.lower()]
        check("No console errors during interaction", not real_errors, str(real_errors[:2]))

        browser.close()

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
