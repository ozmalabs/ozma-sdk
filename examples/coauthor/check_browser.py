# SPDX-License-Identifier: MIT
"""Optional Playwright smoke test with two independent document users."""

import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from run import SEED, Changes, Document, Handler


def select(page, word):
    page.locator('#document').evaluate(
        """(doc, word) => {
        const start = doc.textContent.indexOf(word);
        getSelection().setBaseAndExtent(doc.firstChild, start, doc.firstChild, start + word.length);
        doc.dispatchEvent(new MouseEvent('mouseup'));
    }""",
        word,
    )


with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
    server.document = Document(Path(tmp) / 'demo.db', SEED)
    server.changes = Changes(server.document, heartbeat=1)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.firefox.launch()
            alice, bob = browser.new_page(), browser.new_page()
            for page, name in ((alice, 'Alice'), (bob, 'Bob')):
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.on('pageerror', lambda error: print(error))
                page.fill('#nameInput', name)
                page.press('#nameInput', 'Enter')
                expect(page.locator('#document')).to_contain_text('Monday')
            expect(alice.locator('#people')).to_contain_text('Bob')
            expect(bob.locator('.caret-label')).to_have_text('Alice')
            select(alice, 'Monday')
            expect(alice.locator('#selectionSummary')).to_have_text('Selected 6 characters')
            expect(bob.locator('.remote')).to_be_visible()
            alice.fill('#replacement', 'Friday')
            alice.click('#editButton')
            expect(bob.locator('del')).to_have_text('Monday')
            expect(bob.locator('ins')).to_have_text('Friday')
            expect(bob.locator('#document')).to_contain_text('Monday')
            bob.get_by_text('Accept', exact=True).click()
            expect(alice.locator('#document')).to_contain_text('Friday')
            select(alice, 'Friday')
            alice.fill('#replacement', 'Saturday')
            alice.click('#editButton')
            bob.get_by_text('Reject', exact=True).click(timeout=5000)
            expect(alice.locator('#changes')).to_contain_text('rejected')
            expect(alice.locator('#document')).to_contain_text('Friday')
            select(alice, 'Friday')
            alice.fill('[data-draft="new"]', 'Can we confirm?')
            alice.locator('#threads button').first.click()
            expect(bob.locator('#threads')).to_contain_text('Can we confirm?')
            bob.get_by_text('Resolve', exact=True).click()
            expect(alice.locator('#threads')).to_contain_text('Resolved')
            alice.click('#direct summary')
            alice.click('#live')
            alice.press('#live', 'Control+End')
            alice.keyboard.type(' Done!')
            expect(bob.locator('#document')).to_contain_text('Done!')
            bob.select_option('[data-review-status]', 'pending')
            expect(bob.locator('#changes article')).to_have_count(0)
            select(alice, 'Friday')
            alice.fill('#replacement', 'Tuesday')
            alice.click('#editButton')
            bob.once('dialog', lambda dialog: dialog.accept())
            bob.get_by_text('Accept all', exact=True).click(timeout=5000)
            expect(alice.locator('#document')).to_contain_text('Tuesday')
            bob.click('#draftPanel summary')
            bob.evaluate('navigator.serviceWorker.ready.then(() => true)')
            bob.fill('#draftPass', 'demo passphrase only')
            bob.click('#unlockDraft')
            bob.click('#offlineStart')
            expect(bob.locator('#offlineStatus')).to_contain_text('saved locally')
            bob.context.set_offline(True)
            bob.fill('#offlineText', bob.input_value('#offlineText').replace('Tuesday', 'Sunday'))
            bob.click('#offlineSend')
            expect(bob.locator('#offlineStatus')).to_contain_text('failed')
            if bob.evaluate('JSON.stringify(localStorage).includes("Sunday")'):
                raise AssertionError('plaintext stored')
            bob.context.set_offline(False)
            bob.click('#leaveButton')
            expect(alice.locator('#people')).not_to_contain_text('Bob')
            expect(bob.locator('#nameInput')).to_be_visible()
            bob.context.set_offline(True)
            bob.reload()
            bob.fill('#nameInput', 'Bob')
            bob.click('#resumeDraft')
            bob.fill('#draftPass', 'incorrect password')
            bob.click('#unlockDraft')
            expect(bob.locator('#offlineStatus')).to_contain_text('failed')
            bob.fill('#draftPass', 'demo passphrase only')
            bob.click('#unlockDraft')
            expect(bob.locator('#offlineStatus')).to_contain_text('restored')
            bob.context.set_offline(False)
            bob.locator('#joinForm button').click()
            bob.click('#draftPanel summary')
            self_draft = bob.input_value('#offlineText')
            if 'Sunday' not in self_draft:
                raise AssertionError('missing draft after rejoin')
            bob.click('#offlineSend')
            expect(bob.locator('#offlineStatus')).to_contain_text('submitted')
            expect(alice.locator('#changes ins').last).to_have_text('Sun')
            alice.get_by_text('Accept', exact=True).click()
            expect(bob.locator('#document')).to_contain_text('Sunday')
            bob.click('#leaveButton')
            expect(alice.locator('#people')).not_to_contain_text('Bob')
            browser.close()
    finally:
        server.shutdown()
        thread.join()
