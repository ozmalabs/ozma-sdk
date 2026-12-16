# SPDX-License-Identifier: MIT
"""Optional real-browser probe. Build typescript first. Only synthetic local content."""
from pathlib import Path
import argparse
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--chromium', help='Path to Chrome for Testing')
args = parser.parse_args()
with sync_playwright() as pw:
    for flags in ([], ['--enable-blink-features=WebMCP,WebMCPv2']):
        browser = pw.chromium.launch(executable_path=args.chromium, args=flags)
        page = browser.new_page()
        page.route('**/*', lambda route: route.fulfill(content_type='text/html', body='<title>Ozma</title>'))
        page.goto('https://controller.invalid/')
        page.add_script_tag(content=(ROOT / 'typescript/dist/webmcp.js').read_text() +
                            '\nwindow.binding = webMcpBinding;', type='module')
        page.wait_for_function('!!window.binding')
        result = page.evaluate('''async fixture => {
          const {application, contracts, trace} = JSON.parse(fixture);
          const host = {toolManager: window.toolManager, modelContext: document.modelContext};
          const life = new AbortController();
          const binding = window.binding(application, contracts[0], 'nodes.inspect',
            (schema, value) => value && Object.keys(value).length === 1 &&
              (schema.required[0] === 'node' ? typeof value.node === 'string' && !!value.node
                                            : typeof value.online === 'boolean'));
          let calls = 0;
          const version = await binding.register(host, life.signal, async req => req.task === 'nodes.inspect', async req => {
            if (req.task !== 'nodes.inspect' || req.arguments.node !== 'desk') throw Error('bad dispatch');
            calls++; return {online: true};
          });
          if (version === 'unavailable') return {version};
          const run = await binding.bind(host, location.origin, window, life.signal);
          const output = await run(trace[3], async () => true);
          life.abort();
          const remaining = (await host.modelContext.getTools()).length;
          if (!output.online || calls !== 1 || remaining !== 0) throw Error('round trip failed');
          return {version, calls, remaining};
        }''', (ROOT / 'conformance/golden/application-interaction.json').read_text())
        print(browser.version, flags, result)
        if flags and result['version'] == 'unavailable':
            raise SystemExit('No WebMCP implementation in this browser')
        browser.close()
