"""Accessibility audit.

Checks the guarantees the product claims: semantic landmarks, labelled
controls, keyboard reachability, visible focus, chart text alternatives,
contrast on primary text, and reduced-motion support.

Run against a live server:  python scripts/audit_a11y.py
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

issues: list[str] = []


def settle(page) -> None:
    with contextlib.suppress(Exception):
        page.wait_for_function(
            "() => document.querySelectorAll('.skeleton').length === 0"
            " && (document.querySelector('[data-page-root]')?.innerText || '').trim().length > 40",
            timeout=90000,
        )
    page.wait_for_timeout(700)


def relative_luminance(rgb: tuple[float, float, float]) -> float:
    def channel(c: float) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: tuple[float, ...], bg: tuple[float, ...]) -> float:
    l1, l2 = relative_luminance(fg[:3]), relative_luminance(bg[:3])
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def audit(page, route: str) -> None:
    page.goto(f"{BASE}/#/{route}", wait_until="networkidle")
    settle(page)
    tag = f"[{route}]"

    # -- Landmarks -----------------------------------------------------
    landmarks = page.evaluate(
        """() => ({
            main: document.querySelectorAll('main').length,
            nav: document.querySelectorAll('nav').length,
            h1: document.querySelectorAll('h1').length,
        })"""
    )
    if landmarks["main"] != 1:
        issues.append(f"{tag} expected exactly one <main>, found {landmarks['main']}")
    if landmarks["nav"] < 1:
        issues.append(f"{tag} no <nav> landmark")
    if landmarks["h1"] != 1:
        issues.append(f"{tag} expected exactly one <h1>, found {landmarks['h1']}")

    # -- Controls have accessible names ---------------------------------
    unnamed = page.evaluate(
        """() => Array.from(document.querySelectorAll('button, a[href], select, input'))
            .filter(el => {
                const r = el.getBoundingClientRect();
                if (r.width === 0 && r.height === 0) return false;
                const name = (el.innerText || '').trim()
                    || el.getAttribute('aria-label')
                    || el.getAttribute('title')
                    || (el.labels && el.labels.length ? el.labels[0].innerText : '')
                    || (el.id ? (document.querySelector(`label[for="${el.id}"]`)?.innerText || '') : '');
                return !name.trim();
            })
            .slice(0, 5)
            .map(el => el.tagName + (el.className ? '.' + el.className.toString().slice(0, 24) : ''))"""
    )
    for u in unnamed:
        issues.append(f"{tag} control without accessible name: {u}")

    # -- Charts expose a text alternative --------------------------------
    charts = page.evaluate(
        """() => Array.from(document.querySelectorAll('svg[role="img"], svg[role="list"]'))
            .filter(svg => !svg.getAttribute('aria-label') && !svg.querySelector('title, desc'))
            .length"""
    )
    if charts:
        issues.append(f"{tag} {charts} chart(s) without aria-label or <desc>")

    canvases = page.evaluate(
        """() => Array.from(document.querySelectorAll('canvas'))
            .filter(c => !c.getAttribute('aria-label') && c.getAttribute('aria-hidden') !== 'true')
            .length"""
    )
    if canvases:
        issues.append(f"{tag} {canvases} canvas element(s) neither labelled nor aria-hidden")

    # -- Images have alt text --------------------------------------------
    no_alt = page.evaluate("() => document.querySelectorAll('img:not([alt])').length")
    if no_alt:
        issues.append(f"{tag} {no_alt} <img> without alt attribute")

    # -- Keyboard: focus must be visible and reach interactive content ----
    page.evaluate("() => document.body.focus()")
    reached: list[str] = []
    for _ in range(12):
        page.keyboard.press("Tab")
        info = page.evaluate(
            """() => {
                const el = document.activeElement;
                if (!el || el === document.body) return null;
                const s = getComputedStyle(el);
                return {
                    tag: el.tagName,
                    outline: s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0,
                    shadow: s.boxShadow !== 'none',
                };
            }"""
        )
        if info:
            reached.append(info["tag"])
            if not (info["outline"] or info["shadow"]):
                issues.append(f"{tag} focused {info['tag']} has no visible focus indicator")
                break
    if len(reached) < 5:
        issues.append(f"{tag} only {len(reached)} elements reachable by keyboard in 12 tabs")

    # -- Contrast of primary body text ------------------------------------
    contrast = page.evaluate(
        """() => {
            const el = document.querySelector('.page-title') || document.querySelector('h1');
            if (!el) return null;
            const fg = getComputedStyle(el).color;
            let node = el, bg = 'rgba(0, 0, 0, 0)';
            while (node) {
                const c = getComputedStyle(node).backgroundColor;
                if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') { bg = c; break; }
                node = node.parentElement;
            }
            const parse = s => (s.match(/[\\d.]+/g) || []).map(Number);
            return { fg: parse(fg), bg: parse(bg) };
        }"""
    )
    if contrast and contrast["fg"] and contrast["bg"]:
        ratio = contrast_ratio(tuple(contrast["fg"]), tuple(contrast["bg"]))
        if ratio < 4.5:
            issues.append(f"{tag} page title contrast {ratio:.2f}:1 is below the 4.5:1 minimum")


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        # Skip link must be the first stop for keyboard users.
        page.goto(f"{BASE}/", wait_until="networkidle")
        settle(page)
        page.evaluate("() => document.body.focus()")
        page.keyboard.press("Tab")
        first = page.evaluate("() => document.activeElement.className || ''")
        if "skip-link" not in str(first):
            issues.append(f"[global] first tab stop is '{first}', expected the skip link")

        for route in ROUTES:
            try:
                audit(page, route)
            except Exception as exc:
                issues.append(f"[{route}] audit failed: {exc}")

        # Reduced motion must genuinely disable animation.
        reduced = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        rp = reduced.new_page()
        rp.goto(f"{BASE}/#/overview", wait_until="networkidle")
        settle(rp)
        animated = rp.evaluate(
            """() => Array.from(document.querySelectorAll('*'))
                .filter(el => {
                    const s = getComputedStyle(el);
                    const dur = parseFloat(s.animationDuration) || 0;
                    return dur > 0.01 && s.animationName !== 'none';
                }).length"""
        )
        if animated:
            issues.append(f"[reduced-motion] {animated} element(s) still animating with prefers-reduced-motion")
        reduced.close()
        browser.close()

    if issues:
        print(f"\n{len(issues)} ACCESSIBILITY ISSUE(S):\n")
        for i in issues:
            print(" -", i)
        return 1
    print("\nAccessibility audit passed across all routes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
