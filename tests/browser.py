"""End-to-end smoke test, using a disposable database and no configured services."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright, expect


def monitor_fixture(route, second_drive):
    response = route.fetch()
    data = response.json()
    data.update(system='Windows', drives={
        'C:': dict(free=128_000_000_000, total=256_000_000_000, disk=0,
                   readBps=1_500_000, writeBps=0, temperatureC=35, failurePredicted=True),
        'D:': second_drive,
    }, services={
        'Backup <img src=x>': dict(ok=False, detail='Heartbeat stale', activity={'ageSeconds': 3660},
                                   incident={'outageSeconds': 150, 'lastOutageSeconds': 30}),
        'Media library': dict(ok=None, detail='Scheduled maintenance', maintenance=True,
                              maintenanceWindow='03:00-03:30', activity={}, incident={'outageSeconds': 45}),
        'Web service': dict(ok=True, detail='HTTP 200', ms=5, activity={}, incident={}),
    })
    route.fulfill(response=response, json=data)


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    config = Path(tmp) / 'home.json'
    config.write_text(json.dumps({'services': {}}))
    env = dict(os.environ, FROSTBYTE_CONFIG=str(config), FROSTBYTE_DATA_DIR=tmp)
    server = subprocess.Popen([sys.executable, 'server.py', '--port', '0'], env=env,
                              stdout=subprocess.PIPE, text=True)
    try:
        url = server.stdout.readline().strip().split()[-1]
        assert url.startswith('http://127.0.0.1:')
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'))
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
        second_drive = dict(free=None, total=None, disk=None, readBps=None, writeBps=None)
        page.route('**/api/state?view=monitor', lambda route: monitor_fixture(route, second_drive))
        for width in (1440, 375):
            page.set_viewport_size({'width': width, 'height': 840})
            for view in ('pet', 'monitor', 'developer'):
                page.click(f'nav a[href="#{view}"]')
                expect(page.locator('#' + view)).to_be_visible()
                if view == 'monitor':
                    expect(page.locator('#charts svg')).to_have_count(4)
                    expect(page.locator('#cost')).to_contain_text('£1.26')
                    primary = page.locator('#drives .row').filter(has_text='C:')
                    expect(primary).to_contain_text('128.0 GB free of 256.0 GB')
                    expect(primary).to_contain_text('50% used')
                    expect(primary).to_contain_text('Physical disk 0 · Read 1.5 MB/s · Write 0 B/s')
                    expect(primary).to_contain_text('35 °C · Failure predicted')
                    secondary = page.locator('#drives .row').filter(has_text='D:')
                    if width == 1440:
                        expect(secondary).to_contain_text('Fixed volume unavailable')
                    else:
                        expect(secondary).to_contain_text('Physical disk 1 · Physical disk I/O unavailable')
                        expect(secondary).to_contain_text('Temperature unavailable · Failure prediction unavailable')
                    heartbeat = page.locator('#checks .row').filter(has_text='Backup <img src=x>')
                    expect(heartbeat).to_contain_text('Heartbeat age 1h 1m')
                    expect(heartbeat).to_contain_text('Observed outage 2m 30s · Last observed outage 0m 30s')
                    expect(heartbeat.locator('img')).to_have_count(0)
                    maintenance = page.locator('#checks .row').filter(has_text='Media library')
                    expect(maintenance).to_contain_text('Observed outage before pause 0m 45s')
                    expect(maintenance).to_contain_text('Daily maintenance 03:00-03:30 server time')
                    expect(maintenance.locator('.tag')).to_have_text('Maintenance')
                    expect(page.locator('#checks').get_by_text('HTTP 200 · 5 ms')).to_be_visible()
                    page.click('[data-days="30"]')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, view)
            second_drive.update(free=250_000_000_000, total=1_000_000_000_000, disk=1,
                                temperatureC=None, failurePredicted=None)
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
