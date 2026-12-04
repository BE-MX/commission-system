"""Browser cases, collected explicitly with the incident suite command."""

import re
import sys
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright


FRONTEND = Path(__file__).resolve().parents[3] / "frontend"


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
        yield browser
        browser.close()


def test_private_sea_filters_scroll_out_of_the_cards_way(chromium):
    # 2026-11-13: The shared sticky toolbar covered cards under the multi-row private-sea filters.
    component = (FRONTEND / "src/views/client_desk/ClientDesk.vue").read_text(encoding="utf-8")
    scoped_style = re.search(r"<style scoped>(.*?)</style>", component, re.S)[1]
    shared_style = (FRONTEND / "src/styles/app.css").read_text(encoding="utf-8")

    for width in (390, 1440):
        page = chromium.new_page(viewport={"width": width, "height": 600})
        try:
            page.set_content('''<main class="client-desk">
                <section class="toolbar panel" style="height:180px">Filters</section>
                <section id="cards" style="height:1600px">Customer cards</section>
                </main>''')
            page.add_style_tag(content=shared_style)
            page.add_style_tag(content=scoped_style)
            page.evaluate("window.scrollTo(0, 480)")

            assert page.locator(".toolbar").bounding_box()["y"] < -180, width
            assert page.evaluate("document.elementFromPoint(100, 40).id") == "cards", width
        finally:
            page.close()


def test_followup_calendar_keeps_all_weekday_glyphs_inside_chart(chromium):
    # 2026-11-13: The calendar's left inset clipped Chinese weekday labels.
    chart_source = (FRONTEND / "src/views/domestic_followup/components/stats/StatsRhythmChart.vue").read_text(encoding="utf-8")
    heat_option = chart_source[chart_source.index("function heatOption()"):chart_source.index("function barOption()")]
    page = chromium.new_page()
    try:
        page.set_content('<div id="chart" style="width:350px;height:260px"></div>')
        page.add_script_tag(path=FRONTEND / "node_modules/echarts/dist/echarts.min.js")
        boxes = page.evaluate("""heatSource => {
          const days = Array.from({length: 21}, (_, i) => ({
            date: `2026-11-${String(i + 1).padStart(2, '0')}`, count: i % 5, workday: true,
          }));
          const options = new Function('props', 'motion', 'token', 'ariaLabel',
            heatSource + '\\nreturn heatOption()')(
              {days, compact: true}, {matches: true}, () => '#666', {value: 'Daily followups'});
          const chart = echarts.init(document.querySelector('#chart'), null, {renderer: 'svg'});
          chart.setOption(options);
          const bounds = chart.getDom().getBoundingClientRect();
          return Array.from(chart.getDom().querySelectorAll('text'))
            .filter(label => /^[日一二三四五六]$/.test(label.textContent.trim()))
            .map(label => ({glyph: label.textContent.trim(), left: label.getBoundingClientRect().left - bounds.left}));
        }""", heat_option)
        assert {box["glyph"] for box in boxes} == set("日一二三四五六")
        assert all(box["left"] >= 0 for box in boxes), boxes
    finally:
        page.close()
