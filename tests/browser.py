"""End-to-end smoke test, using a disposable database and no configured services."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright, expect


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    config = Path(tmp) / 'home.json'
    config.write_text(json.dumps({'services': {}}))
    env = dict(os.environ, FROSTBYTE_CONFIG=str(config), FROSTBYTE_DATA_DIR=tmp)
    server = subprocess.Popen([sys.executable, 'server.py', '--port', '0'], env=env,
                              stdout=subprocess.PIPE, text=True)
    try:
        url = server.stdout.readline().strip().split()[-1]
        assert url.startswith('http://127.0.0.1:')
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        errors = []
        page.on('pageerror', lambda err: errors.append(str(err)))
        page.on('console', lambda msg: print(msg.text) if msg.type == 'error' else None)
        page.goto(url)
        expect(page.locator('#greeting')).to_contain_text('Frost')
        for theme in ('spring', 'summer', 'autumn', 'city', 'winter'):
            page.select_option('#theme', theme)
            expect(page.locator('body')).to_have_attribute('data-theme', theme)
            page.wait_for_timeout(160)
            assert page.evaluate("""() => {
                const a=document.querySelector('canvas').getContext('2d').getImageData(0,0,400,148)
                return new Set(new Uint32Array(a.data.buffer)).size>50
            }""")
        # Count actual canvas copies. Force the motion preference for a deterministic test.
        page.emulate_media(reduced_motion='no-preference')
        expect(page.locator('#weather')).to_have_attribute('aria-pressed', 'false')
        page.evaluate("""() => {
            window.blits=0
            const ctx=document.querySelector('canvas').getContext('2d')
            const paint=ctx.drawImage.bind(ctx)
            ctx.drawImage=(...args)=>{window.blits++;return paint(...args)}
        }""")
        page.wait_for_timeout(850)
        assert page.evaluate('window.blits') == 0
        page.click('#weather')
        for _ in range(30):
            if page.evaluate('window.blits') >= 3:
                break
            page.wait_for_timeout(100)
        assert page.evaluate('window.blits') >= 3
        print('Static mode: 0 recurring canvas copies. Optional motion resumed.')
        # Pause polling and rendering together. Simulate a hidden document deterministically.
        page.evaluate("""() => {
            window.hiddenForTest=true
            Object.defineProperty(document,'hidden',{configurable:true,get:()=>window.hiddenForTest})
            document.dispatchEvent(new Event('visibilitychange'))
            window.pausedRequests=0
            window.pausedPaints=0
            const fetch0=window.fetch
            window.fetch=(...args)=>{if(window.hiddenForTest)window.pausedRequests++;return fetch0(...args)}
            const ctx=document.querySelector('canvas').getContext('2d')
            const paint=ctx.drawImage.bind(ctx)
            ctx.drawImage=(...args)=>{if(window.hiddenForTest)window.pausedPaints++;return paint(...args)}
        }""")
        page.wait_for_timeout(5250)
        assert page.evaluate('() => [window.pausedRequests,window.pausedPaints]') == [0, 0]
        with page.expect_response(lambda r: '/api/state?view=pet' in r.url):
            page.evaluate("""() => {
                window.hiddenForTest=false
                delete document.hidden
                document.dispatchEvent(new Event('visibilitychange'))
            }""")
        page.click('#weather')
        expect(page.locator('#weather')).to_have_attribute('aria-pressed', 'false')
        page.click('#poke')
        expect(page.locator('#pokes')).to_contain_text('1 pet')
        page.click('#edit')
        page.fill('[name=name]', 'Nimbus')
        page.fill('[name=watts]', '25')
        page.fill('[name=tariff]', '30')
        page.click('#prefs .primary')
        expect(page.locator('#greeting')).to_contain_text('Nimbus')
        page.reload()
        expect(page.locator('#greeting')).to_contain_text('Nimbus')
        for width in (1440, 375):
            page.set_viewport_size({'width': width, 'height': 840})
            for view in ('pet', 'monitor', 'developer'):
                page.click(f'nav a[href="#{view}"]')
                expect(page.locator('#' + view)).to_be_visible()
                if view == 'monitor':
                    expect(page.locator('#charts svg')).to_have_count(4)
                    expect(page.locator('#cost')).to_contain_text('£1.26')
                    page.click('[data-days="30"]')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, view)
        page.click('#demo')
        expect(page.locator('#worker')).to_contain_text('paused', timeout=7000)
        expect(page.locator('#worker')).to_contain_text('finished', timeout=16000)
        expect(page.locator('#queue .row')).to_have_count(3)
        assert page.request.post(url + '/api/demo').status == 403
        assert page.request.get(url + '/api/report').status == 200
        assert not errors, errors
        browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
