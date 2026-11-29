from pathlib import Path


def test_research_navigation_has_only_two_direct_research_links():
    script = Path("web/navigation.js").read_text(encoding="utf-8")
    block = script.split('<p class="sidebar-group-label">红利研究</p>')[1].split('<div class="sidebar-divider">')[0]
    assert block.count('<a ') == 2
    assert '中证红利与国债' in block and '沪深300与国债' in block
    assert 'href="./dividend-research.html"' in block
    assert 'href="./bond-value.html"' in block
    assert 'dividend-items' not in block
    assert 'dividend.html?' not in script
    assert '股息率监测' not in script


def test_retired_monitor_is_a_redirect_without_legacy_controller():
    html = Path("web/dividend.html").read_text(encoding="utf-8")
    assert 'location.replace' in html
    assert 'http-equiv="refresh"' in html
    assert './dividend-research.html' in html
    assert 'src="dividend.js' not in html
    assert '/api/' not in html


def test_research_pages_have_matching_titles_and_active_sections():
    for file, title, section in [('dividend-research.html', '中证红利与国债', 'research'),
                                 ('bond-value.html', '沪深300与国债', 'bond-value')]:
        html = (Path('web') / file).read_text(encoding='utf-8')
        assert f'<h1>{title}</h1>' in html
        assert f'<title>{title} -' in html
        assert f'data-active-section="{section}"' in html
