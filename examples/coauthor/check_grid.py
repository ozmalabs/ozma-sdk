# SPDX-License-Identifier: MIT
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from grid import GridHandler, provision
from playwright.sync_api import expect, sync_playwright

with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), GridHandler) as server:
    server.root = Path(tmp)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.firefox.launch()
            alice, bob = browser.new_page(), browser.new_page()
            for page, name in ((alice, 'Alice'), (bob, 'Bob')):
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                expect(page.locator('#key')).not_to_be_empty()
                page.click('#refresh')
                expect(page.locator('#status')).to_contain_text('enrollment')
                provision(server.root, name, page.inner_text('#device'), page.inner_text('#key'))
                key = page.inner_text('#key')
                page.reload()
                expect(page.locator('#key')).to_have_text(key)
                page.click('#refresh')
                expect(page.locator('#status')).to_have_text('Revision 0')
            alice.get_by_label('Paragraph 1').fill('Updated forecast')
            alice.get_by_label('Row 2 column 2').fill('150')
            alice.click('#submit')
            expect(alice.locator('article')).to_contain_text('150')
            bob.click('#refresh')
            bob.get_by_text('Accept', exact=True).click(timeout=5000)
            expect(bob.locator('#status')).to_have_text('Revision 1')
            alice.click('#refresh')
            expect(alice.get_by_label('Paragraph 1')).to_have_value('Updated forecast')
            expect(alice.get_by_label('Row 2 column 2')).to_have_value('150')
            carol = browser.new_page()
            carol.goto(alice.url)
            expect(carol.locator('#key')).not_to_be_empty()
            provision(server.root, 'Carol', carol.inner_text('#device'), carol.inner_text('#key'))
            for page in (alice, bob, carol):
                page.get_by_text('Delivery project').click()
            alice.click('#plan')
            field = alice.get_by_label('Replacement for plan')
            field.fill(field.input_value().replace('Delivery', 'Launch'))
            alice.get_by_placeholder('Reason for amendment').fill('Rename')
            alice.get_by_text('Amend', exact=True).click()
            expect(alice.locator('#proposals pre')).to_contain_text('Launch')
            bob.click('#plan')
            card = bob.locator('#proposals article').nth(1)
            change = card.locator('textarea')
            change.fill(change.input_value().replace('Launch', 'Release'))
            card.locator('input').fill('Clarify')
            card.get_by_text('Amend', exact=True).click()
            expect(bob.locator('#proposals pre')).to_have_count(2)
            carol.click('#plan')
            carol.locator('#proposals article').filter(has_text='Clarify').get_by_text(
                'Approve', exact=True
            ).click()
            expect(carol.locator('#proposals pre')).to_have_count(1)
            expect(carol.locator('#proposals pre')).to_contain_text('Release')
            expect(carol.locator('#message')).to_have_text('Plan revision 1')
            carol.get_by_text('Approve', exact=True).click()
            expect(carol.locator('#message')).to_have_text('Plan revision 2')
            carol.get_by_text('prepare · ready', exact=True).click()
            expect(carol.locator('#activity')).to_contain_text('Enables: publish')
            expect(carol.locator('#baselines li')).to_have_count(2)
            browser.close()
    finally:
        server.shutdown()
        thread.join()
