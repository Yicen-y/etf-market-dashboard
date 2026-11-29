from pathlib import Path


WEB = Path("web")


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_all_pages_load_shared_theme_components_and_navigation():
    for page in ("index.html", "fund-flow.html", "dividend-research.html"):
        html = read(page)
        assert 'href="theme.css' in html
        assert 'href="ui-components.css' in html
        assert 'src="navigation.js' in html
        assert "data-dashboard-navigation" in html


def test_theme_contains_required_design_tokens():
    css = read("theme.css")
    required = {
        "--bg: #f2f6fc",
        "--surface: #ffffff",
        "--text-primary: #10213f",
        "--text-secondary: #5f6e84",
        "--border: #dbe5f1",
        "--primary: #2f6fed",
        "--primary-bg: #eaf1ff",
        "--positive: #c9362b",
        "--negative: #16834a",
        "--page-max-width: 1680px",
        "--sidebar-width: 248px",
        "--radius-card: 16px",
        "--control-height: 44px",
    }
    normalized = css.lower()
    assert required.issubset({line.strip().rstrip(";") for line in normalized.splitlines()})
    assert "font-variant-numeric: tabular-nums" in normalized
    # Secondary copy must remain readable on both shared panel surfaces.
    import re
    tokens = dict(re.findall(r'(--[\w-]+):\s*(#[0-9a-f]{6})', normalized))
    def luminance(color):
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
        return sum(c * weight for c, weight in zip(linear, (.2126, .7152, .0722)))
    for surface in ('--surface', '--surface-soft'):
        light, dark = sorted((luminance(tokens[surface]), luminance(tokens['--text-secondary'])), reverse=True)
        assert (light + .05) / (dark + .05) >= 4.5


def test_navigation_has_all_business_entries_and_accessible_toggles():
    script = read("navigation.js")
    for strategy in (
        "dividend-growth",
        "prism",
        "dividend-hs300",
        "growth-value-300",
        "csi2000-hs300",
        "nonferrous-chemical",
        "banks-exbank-financial",
        "dividend-growth-300",
        "dividend-a-share",
    ):
        assert strategy in script
    assert "中证红利与国债" in script
    assert "沪深300与国债" in script
    assert "沪深300 ETF资金流向" in script
    assert "aria-expanded" in script


def test_dividend_page_has_no_embedded_theme_styles():
    html = read("dividend-research.html")
    assert "<style" not in html
    assert 'href="dividend-research.css' in html


def test_shared_status_contract_distinguishes_business_states():
    css = read("ui-components.css")
    for state in ("normal", "stale", "incomplete", "invalid", "building", "loading", "error"):
        assert f'.ui-status[data-state="{state}"]' in css
