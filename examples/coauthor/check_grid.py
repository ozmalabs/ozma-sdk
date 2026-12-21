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
            browser.close()
    finally:
        server.shutdown()
        thread.join()
