"""Automated UI audit: console errors, overflow, dead buttons, responsive checks.

Run against a live server:  python scripts/audit_ui.py
"""

from __future__ import annotations

import contextlib
import sys

from playwright.sync_api import sync_playwright

BASE = "http://localhost:8000"
ROUTES = [
    "overview",
    "sales",
    "customers",
    "products",
    "forecast",
    "insights",
    "decisions",
    "data",
    "model",
    "settings",
]
# Covers the full device matrix required for release QA.
VIEWPORTS = [
    ("desktop-1920", 1920, 1080),
    ("desktop-1440", 1440, 900),
    ("laptop-1280", 1280, 720),
    ("tablet-1024", 1024, 768),
    ("tablet-768", 768, 1024),
    ("mobile-430", 430, 932),
    ("mobile-390", 390, 844),
    ("mobile-375", 375, 812),
]

issues: list[str] = []


def audit_route(page, route: str, viewport: str, width: int) -> None:
    errors: list[str] = []
    page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

    page.goto(f"{BASE}/#/{route}", wait_until="networkidle")
    # Heavier pages (insights, MLOps) run real computation; wait for the
    # skeletons to clear rather than guessing a fixed delay.
    with contextlib.suppress(Exception):
        page.wait_for_function(
            "() => document.querySelectorAll('.skeleton').length === 0"
            " && (document.querySelector('[data-page-root]')?.innerText || '').trim().length > 40",
            timeout=90000,
        )
    page.wait_for_timeout(900)

    for e in errors:
        if "favicon" in e.lower():
            continue
        issues.append(f"[{viewport}/{route}] CONSOLE {e}")

    # Horizontal overflow
    overflow = page.evaluate("() => { const d=document.documentElement; return d.scrollWidth - d.clientWidth; }")
    if overflow > 2:
        issues.append(f"[{viewport}/{route}] HORIZONTAL OVERFLOW {overflow}px")

    # Elements wider than the viewport
    # Wide elements are only a problem when they actually escape the viewport:
    # a wide table inside .table-wrap (overflow-x:auto) is intended behaviour.
    wide = page.evaluate(
        """(w) => Array.from(document.querySelectorAll('body *'))
            .filter(el => {
                const r = el.getBoundingClientRect();
                if (r.width <= w + 2 || r.height <= 0) return false;
                if (el.closest('.sr-only')) return false;
                let p = el.parentElement;
                while (p) {
                    const ox = getComputedStyle(p).overflowX;
                    if (ox === 'auto' || ox === 'scroll' || ox === 'hidden') return false;
                    p = p.parentElement;
                }
                return r.right > w + 2 || r.left < -2;
            })
            .slice(0, 3)
            .map(el => el.tagName + '.' + (el.className && el.className.toString ? el.className.toString().slice(0,40) : ''))""",
        width,
    )
    for w in wide:
        issues.append(f"[{viewport}/{route}] ELEMENT WIDER THAN VIEWPORT: {w}")

    # Skeletons that never resolved
    skeletons = page.evaluate("() => document.querySelectorAll('.skeleton').length")
    if skeletons:
        issues.append(f"[{viewport}/{route}] {skeletons} SKELETON(S) STILL VISIBLE after load")

    # Empty main content
    text_len = page.evaluate("() => (document.querySelector('[data-page-root]')?.innerText || '').trim().length")
    if text_len < 40:
        issues.append(f"[{viewport}/{route}] PAGE CONTENT NEARLY EMPTY ({text_len} chars)")

    # Dead buttons: no handler, no data-action, not submit/nav
    dead = page.evaluate(
        """() => Array.from(document.querySelectorAll('button'))
            .filter(b => !b.dataset.action && !b.getAttribute('type') && !b.onclick
                && !b.hasAttribute('data-route') && !b.closest('a')
                && !Object.keys(b.dataset).length)
            .map(b => (b.innerText || b.getAttribute('aria-label') || 'unnamed').trim().slice(0, 30))"""
    )
    for d in dead:
        issues.append(f"[{viewport}/{route}] POSSIBLE DEAD BUTTON: '{d}'")

    # Touch targets on small screens: interactive controls must be tappable.
    if width <= 500:
        small = page.evaluate(
            """() => Array.from(document.querySelectorAll('button, a[href], select, input'))
                .filter(el => {
                    const r = el.getBoundingClientRect();
                    if (r.width === 0 || r.height === 0) return false;      // hidden
                    if (el.closest('.sr-only') || el.classList.contains('skip-link')) return false;
                    return r.height < 24 || r.width < 24;
                })
                .slice(0, 4)
                .map(el => `${el.tagName}:${(el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 20)}`)"""
        )
        for t in small:
            issues.append(f"[{viewport}/{route}] TOUCH TARGET TOO SMALL: {t}")

    # Buttons with no accessible name
    unnamed = page.evaluate(
        """() => Array.from(document.querySelectorAll('button'))
            .filter(b => !(b.innerText||'').trim() && !b.getAttribute('aria-label') && !b.getAttribute('title')).length"""
    )
    if unnamed:
        issues.append(f"[{viewport}/{route}] {unnamed} BUTTON(S) WITHOUT ACCESSIBLE NAME")


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for viewport, w, h in VIEWPORTS:
            context = browser.new_context(viewport={"width": w, "height": h})
            page = context.new_page()
            for route in ROUTES:
                try:
                    audit_route(page, route, viewport, w)
                except Exception as exc:
                    issues.append(f"[{viewport}/{route}] AUDIT FAILED: {exc}")
            context.close()
        browser.close()

    if issues:
        print(f"\n{len(issues)} ISSUE(S) FOUND:\n")
        for i in issues:
            print(" -", i)
        return 1
    print("\nNo issues found across all routes and viewports.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
