"""
test_frontend_contracts_and_ui.py - Frontend <-> Backend Contract, Security & Node.js Runtime UI Suite.
Tests:
Layer A (Static Contract & Security Guards):
1. Strict (HTTP method, path) alignment against live FastAPI app.routes (not just path regexes).
2. JSON payload keys sent by frontend/app.js match Pydantic request models in backend/main.py.
3. Zero unsafe inline JS attribute quoting (e.g. onclick="fn('${escHtml(...)}')") & dynamic API origin.
4. Valid JS syntax verified via `node --check frontend/app.js` (when Node is installed).

Layer B (Real Node.js VM Runtime DOM & State Behavior Tests):
5. parseApiError handles FastAPI 422 array details & non-JSON 502 HTML responses (never '[object Object]').
6. renderGlossaryTable safely renders single-quote terms ("Murphy's law") using data-source attributes.
7. processFile('ab') rejects .cbz/.zip & reports extensionless filenames cleanly.
8. uploadFile('ab') does NOT enable #tr-direct-polish-btn.
9. removeFile() closes active EventSource & clears pollInterval timers.
10. sendToAudiobook() resets stale audiobook progress, updates icon, and shows selected file via classList.
11. refreshHistory() handles HTTP 500 JSON error without throwing TypeError: jobs.map is not a function.
12. connectSSE() tolerates malformed JSON event payloads without throwing.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import json
import os
import sys
sys.path.insert(0, ".")
import re
import shutil
import subprocess
import unittest
from pathlib import Path


def _frontend_js_source() -> str:
    """All frontend scripts (app.js first, then the feature modules loaded after it)."""
    files = [Path("frontend/app.js")] + sorted(p for p in Path("frontend").glob("*.js") if p.name != "app.js")
    return "\n".join(f.read_text(encoding="utf-8") for f in files)

from fastapi.routing import APIRoute
from backend.main import app


class TestFrontendContractsAndUI(unittest.TestCase):

    def test_1_strict_http_method_and_route_alignment(self):
        print("-> 1. Testing strict (HTTP method, path) alignment between app.js and FastAPI app.routes...")
        js_src = _frontend_js_source()

        # Collect real (methods_set, compiled_regex) from FastAPI app.routes
        fastapi_routes = []
        for route in app.routes:
            if isinstance(route, APIRoute) and route.path.startswith("/api"):
                short_path = route.path[len("/api"):]
                pat = "^" + re.sub(r"\{[^}]+\}", r"[^/?]+", short_path) + "$"
                fastapi_routes.append((set(route.methods or set()), re.compile(pat), route.path))

        # Extract every fetch(`${API}/...`, { method: '...' }) call
        fetch_pattern = re.compile(
            r'fetch\(\s*`\$\{API\}(/[^`]+)`\s*(?:,\s*\{([^}]*)\})?',
            re.DOTALL,
        )
        matches = fetch_pattern.findall(js_src)
        self.assertGreaterEqual(len(matches), 20, "Expected at least 20 fetch() API calls in frontend/app.js")

        for raw_path, opts in matches:
            m_match = re.search(r"method\s*:\s*['\"]([A-Z]+)['\"]", opts or "")
            method = m_match.group(1) if m_match else "GET"
            norm_path = re.sub(r"\$\{[^}]+\}", "PLACEHOLDER", raw_path).split("?")[0]

            matched = any(
                (method in r_methods and r_pat.match(norm_path))
                for r_methods, r_pat, _ in fastapi_routes
            )
            self.assertTrue(
                matched,
                f"Frontend calls {method} ${{API}}{raw_path} which has NO matching FastAPI route/method!",
            )
        print(f"   Strict (method, route) alignment: OK ({len(matches)} fetch calls verified)")

    def test_2_frontend_json_payloads_match_pydantic_models(self):
        print("-> 2. Testing frontend JSON payload keys match FastAPI Pydantic models...")
        js_src = _frontend_js_source()
        from backend.main import (
            TranslateRequest,
            AudiobookRequest,
            PolishRequest,
            UpdateTextRequest,
            GlossaryTermRequest,
            GenreDetectionRequest,
            QueueAddRequest,
            QueueStartRequest,
            QueueAutoStartRequest,
            SettingsRequest,
        )

        # Map endpoint path substring -> Pydantic model
        endpoint_models = {
            "/translate": TranslateRequest,
            "/audiobook": AudiobookRequest,
            "/polish": PolishRequest,
            "/glossary": GlossaryTermRequest,
            "/detect-genre": GenreDetectionRequest,
            "/queue/add": QueueAddRequest,
            "/queue/start": QueueStartRequest,
            "/queue/auto-start": QueueAutoStartRequest,
            "/settings": SettingsRequest,
        }

        # Verify PolishRequest explicitly accepts job_id=None (Direct Editor contract)
        inst = PolishRequest(job_id=None, text="hello", style="formal")
        self.assertIsNone(inst.job_id)

        # Verify UpdateTextRequest accepts translated_text
        ut = UpdateTextRequest(translated_text="edited")
        self.assertEqual(ut.translated_text, "edited")

        # For each JSON.stringify({ ... }) body inside a fetch() to a known endpoint, verify keys exist in Pydantic model
        for ep, model in endpoint_models.items():
            model_fields = set(model.model_fields.keys())
            pat = re.compile(
                rf'fetch\(\s*`\$\{{API\}}{re.escape(ep)}`\s*,\s*\{{[\s\S]{{0,300}}?JSON\.stringify\(\{{([\s\S]{{0,700}}?)\}}\)',
            )
            found = pat.findall(js_src)
            self.assertGreaterEqual(len(found), 1, f"Expected JSON.stringify fetch call to {ep} in app.js")
            for obj_body in found:
                keys = re.findall(r"(?:^|[,\n])\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*:", obj_body)
                unknown = [k for k in keys if k not in model_fields]
                self.assertEqual(
                    unknown,
                    [],
                    f"Frontend sends unknown keys {unknown} to {ep} (model fields: {sorted(model_fields)})",
                )
        print("   Frontend JSON payload <-> Pydantic schema alignment: OK")

    def test_3_frontend_security_and_static_hygiene(self):
        print("-> 3. Testing frontend security hygiene (no inline single-quote XSS, dynamic API origin)...")
        js_src = _frontend_js_source()

        # Must not interpolate escHtml(...) inside single-quoted JS string inside onclick="..."
        unsafe_onclick = re.findall(r'onclick="[^"]*\'[^\']*\$\{escHtml\([^)]+\)\}[^\']*\'[^"]*"', js_src)
        self.assertEqual(
            unsafe_onclick,
            [],
            f"Unsafe inline JS onclick quoting detected (breaks on single quotes / XSS risk): {unsafe_onclick}",
        )

        # Must use dynamic origin instead of bare hardcoded localhost
        self.assertNotIn("const API = 'http://localhost:8000/api';", js_src)
        self.assertIn("window.location.origin", js_src)

        # Verify JS syntax with node --check if Node is available
        node_bin = shutil.which("node")
        if node_bin:
            for js_file in sorted(Path("frontend").glob("*.js")):
                res = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"JavaScript syntax error in {js_file}:\n{res.stderr}")
        print("   Frontend security & JS syntax check: OK")

    def test_4_node_runtime_dom_and_state_behavior(self):
        print("-> 4. Testing frontend/app.js runtime DOM & state logic inside Node.js VM...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")

        harness = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

// Minimal DOM mock for testing app.js functions deterministically
const elements = new Map();
function makeEl(id) {
  const classes = new Set();
  return {
    id,
    value: '',
    textContent: '',
    innerHTML: '',
    checked: false,
    disabled: false,
    href: '',
    title: '',
    options: [],
    dataset: {},
    style: { display: '' },
    className: '',
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c),
    },
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    removeAttribute(k) { delete this.attrs[k]; },
    closest: () => null,
    addEventListener: () => {},
    focus: () => {},
    pause: () => {},
    play: () => Promise.resolve(),
    querySelector: () => null,
    querySelectorAll: () => [],
  };
}
function getEl(id) {
  if (!elements.has(id)) elements.set(id, makeEl(id));
  return elements.get(id);
}

const toasts = [];
let sseClosed = 0;
let intervalsCleared = 0;
let nextFetchImpl = async () => ({ ok: true, status: 200, json: async () => ({}) });

class MockEventSource {
  constructor(url) { this.url = url; this.closed = false; }
  close() { this.closed = true; sseClosed += 1; }
}
class MockFormData {
  constructor() { this.entries = []; }
  append(k, v) { this.entries.push([k, v]); }
}

const ctx = vm.createContext({
  console,
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 42,
  clearInterval: () => { intervalsCleared += 1; },
  EventSource: MockEventSource,
  FormData: MockFormData,
  confirm: () => true,
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  fetch: (...args) => nextFetchImpl(...args),
  window: {
    location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' },
    addEventListener: () => {},
  },
  document: {
    documentElement: makeEl('html'),
    getElementById: (id) => getEl(id),
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
    createElement: (tag) => makeEl(tag),
    body: { appendChild: () => {} },
  },
});

const src = fs.readFileSync('frontend/app.js', 'utf8');
vm.runInContext(src + '\nglobalThis.__exports = { API, state, glossaryState };', ctx);
const { API: resolvedAPI, state: appState, glossaryState: appGlossaryState } = ctx.__exports;
// Override toast to capture UI messages
ctx.toast = (msg, type) => toasts.push({ msg, type });

(async () => {
  // 1. Dynamic API origin resolves from window.location.origin
  assert.strictEqual(resolvedAPI, 'http://127.0.0.1:8000/api');

  // 2. parseApiError formats FastAPI 422 array detail & non-JSON 502 cleanly
  const msg422 = await ctx.parseApiError({
    status: 422,
    json: async () => ({ detail: [{ msg: 'Field required' }, { msg: 'Invalid format' }] }),
  }, 'Fallback');
  assert.strictEqual(msg422, 'Field required; Invalid format');
  assert(!msg422.includes('[object Object]'));

  const msg502 = await ctx.parseApiError({
    status: 502,
    json: async () => { throw new SyntaxError('Unexpected token <'); },
  }, 'Upload failed');
  assert.strictEqual(msg502, 'Upload failed (HTTP 502)');

  // 3. renderGlossaryTable safely renders single-quote source term using data-source
  appGlossaryState.items = [{ source: "Murphy's law", target: "Νόμος του Μέρφι", category: "general" }];
  appGlossaryState.counts = { all: 1, technical: 0, literary: 0, general: 1 };
  ctx.renderGlossaryTable();
  const tbodyHtml = getEl('glossary-tbody').innerHTML;
  assert(tbodyHtml.includes('data-source="Murphy&#39;s law"'), `Missing safe data-source attribute: ${tbodyHtml}`);
  assert(tbodyHtml.includes('onclick="deleteGlossaryRule(this.dataset.source)"'));

  // 4. processFile('ab') rejects .cbz and handles extensionless filenames cleanly
  toasts.length = 0;
  await ctx.processFile({ name: 'manga.cbz', size: 1024 }, 'ab');
  assert(toasts.some(t => t.type === 'error' && t.msg.includes('.cbz')));
  toasts.length = 0;
  await ctx.processFile({ name: 'README', size: 1024 }, 'tr');
  assert(toasts.some(t => t.type === 'error' && t.msg.includes('(no extension)')));

  // 5. uploadFile('ab') must NOT enable #tr-direct-polish-btn
  getEl('tr-direct-polish-btn').disabled = true;
  nextFetchImpl = async (url) => {
    if (url.endsWith('/upload')) {
      return { ok: true, status: 200, json: async () => ({ job_id: 'ab-job-1', file_type: 'pdf', estimated_pages: 5, detected_language: 'greek', is_comic: false }) };
    }
    return { ok: true, status: 200, json: async () => ([]) };
  };
  await ctx.uploadFile('ab', { name: 'novel.pdf', size: 1048576 });
  assert.strictEqual(getEl('tr-direct-polish-btn').disabled, true, 'Audiobook upload falsely enabled Translate Direct Polish button!');

  // 6. removeFile('tr') closes active SSE & clears pollInterval
  appState.tr.sse = new MockEventSource('http://127.0.0.1:8000/api/progress/x');
  appState.tr.pollInterval = 42;
  const beforeClose = sseClosed;
  const beforeClear = intervalsCleared;
  ctx.removeFile('tr');
  assert.strictEqual(sseClosed, beforeClose + 1, 'removeFile did not close active SSE!');
  assert.strictEqual(intervalsCleared, beforeClear + 1, 'removeFile did not clear pollInterval!');
  assert.strictEqual(appState.tr.sse, null);
  assert.strictEqual(appState.tr.pollInterval, null);

  // 7. sendToAudiobook() resets stale progress, copies icon, and uses classList.add('visible')
  appState.tr.jobId = 'tr-job-99';
  getEl('tr-file-icon').textContent = '📗';
  getEl('tr-file-name').textContent = 'book.epub';
  getEl('ab-result-card').classList.add('visible');
  ctx.sendToAudiobook();
  assert.strictEqual(getEl('ab-file-icon').textContent, '📗');
  assert.strictEqual(getEl('ab-selected-file').classList.contains('visible'), true);
  assert.strictEqual(getEl('ab-result-card').classList.contains('visible'), false, 'Stale audiobook result card was not cleared!');

  // 8. refreshHistory() survives HTTP 500 JSON error without throwing jobs.map TypeError
  nextFetchImpl = async () => ({ ok: false, status: 500, json: async () => ({ detail: 'Internal error' }) });
  await ctx.refreshHistory();

  // 9. connectSSE() ignores malformed JSON payload without crashing
  ctx.connectSSE('tr', 'job-sse-bad');
  appState.tr.sse.onmessage({ data: '{broken-json' });
  ctx.stopJobTracking('tr');

  // 10. Batch "Download All (ZIP)" stays disabled until ALL translations are completed,
  //     while any individually finished item remains immediately downloadable.
  ctx.renderBatchQueue({
    items: [
      { job_id: 'j1', file_name: 'a.pdf', output_format: 'pdf', layout_mode: 'standard', status: 'done', progress: 100, has_output: true },
      { job_id: 'j2', file_name: 'b.pdf', output_format: 'pdf', layout_mode: 'standard', status: 'running', progress: 40, has_output: false },
    ],
    is_running: true,
    paused: false,
    auto_start: false,
    is_mixed: false,
    done_count: 1,
    queued_count: 0,
    total_count: 2,
    max_items: 20,
  });
  const dlAll = getEl('btn-queue-download-all');
  assert.strictEqual(dlAll.getAttribute('aria-disabled'), 'true', 'Download All must be disabled while batch is still running!');
  assert.strictEqual(dlAll.href, '#', 'Download All href must be # while incomplete!');
  assert.strictEqual(dlAll.getAttribute('download'), undefined, 'Download attribute must be removed while incomplete!');
  assert.strictEqual(dlAll.style.pointerEvents, 'none');
  // Finished item j1 MUST remain downloadable even while j2 is still running/queued
  assert(getEl('tr-queue-list').innerHTML.includes('/download/j1'), 'Finished item must remain downloadable while other items are still in queue!');
  assert(!getEl('tr-queue-list').innerHTML.includes('/download/j2'), 'Unfinished item must NOT have a download link!');

  // Single-file downloadOutput('tr') blocks only when THAT translation is still running
  appState.tr.jobId = 'j1';
  appState.tr.status = 'running';
  ctx.window.location.href = '';
  toasts.length = 0;
  await ctx.downloadOutput('tr');
  assert.strictEqual(ctx.window.location.href, '', 'downloadOutput must NOT navigate while that translation is running!');
  assert(toasts.some(t => t.type === 'info' && t.msg.includes('completed')));

  appState.tr.status = 'done';
  await ctx.downloadOutput('tr');
  assert(ctx.window.location.href.includes('/download/j1'), 'Finished single translation must be downloadable even if batch has queued items!');

  // Once ALL items are done (2/2, not running, 0 queued), Download All (ZIP) MUST be enabled
  ctx.renderBatchQueue({
    items: [
      { job_id: 'j1', file_name: 'a.pdf', output_format: 'pdf', layout_mode: 'standard', status: 'done', progress: 100, has_output: true },
      { job_id: 'j2', file_name: 'b.pdf', output_format: 'pdf', layout_mode: 'standard', status: 'done', progress: 100, has_output: true },
    ],
    is_running: false,
    paused: false,
    auto_start: false,
    is_mixed: false,
    done_count: 2,
    queued_count: 0,
    total_count: 2,
    max_items: 20,
  });
  assert.strictEqual(dlAll.getAttribute('aria-disabled'), 'false', 'Download All must be enabled once all translations are completed!');
  assert(dlAll.href.endsWith('/queue/download-all'));
  assert.strictEqual(dlAll.getAttribute('download'), 'BookApp_Batch_Translated.zip');
  assert.strictEqual(dlAll.style.pointerEvents, '');
  assert(getEl('tr-queue-list').innerHTML.includes('/download/j1'));
  assert(getEl('tr-queue-list').innerHTML.includes('/download/j2'));

  // Clearing queue hides & disables Download All cleanly
  ctx.renderBatchQueue({
    items: [],
    is_running: false,
    paused: false,
    auto_start: false,
    is_mixed: false,
    done_count: 0,
    queued_count: 0,
    total_count: 0,
    max_items: 20,
  });
  assert.strictEqual(dlAll.style.display, 'none');
  assert.strictEqual(dlAll.getAttribute('aria-disabled'), 'true');

  // 11. Global Basic vs Advanced UI Modes behavior
  const store = {};
  ctx.localStorage.setItem = (k, v) => { store[k] = String(v); };
  ctx.localStorage.getItem = (k) => store[k] || null;

  ctx.setAppMode('basic');
  assert.strictEqual(store['bookapp_ui_mode'], 'basic');
  assert.strictEqual(getEl('tr-ai-polish').checked, true, 'Basic mode must enable Translation AI Polish by default');
  assert.strictEqual(getEl('ab-ai-polish').checked, true, 'Basic mode must enable Audiobook AI Polish by default');
  assert.strictEqual(getEl('btn-mode-basic').classList.contains('active'), true);
  assert.strictEqual(getEl('btn-mode-advanced').classList.contains('active'), false);
  assert(getEl('tr-start-btn').textContent.includes('(1-Click)'));
  assert(getEl('ab-start-btn').textContent.includes('(1-Click)'));

  ctx.setAppMode('advanced');
  assert.strictEqual(store['bookapp_ui_mode'], 'advanced');
  assert.strictEqual(getEl('btn-mode-basic').classList.contains('active'), false);
  assert.strictEqual(getEl('btn-mode-advanced').classList.contains('active'), true);
  assert.strictEqual(getEl('tr-start-btn').textContent, '🌐 Start Translation');
  assert.strictEqual(getEl('ab-start-btn').textContent, '🎧 Generate Audiobook');

  // 12. Live Multi-Key Pool Badge rendering (updateNavGeminiBadge)
  ctx.updateNavGeminiBadge({ total_keys: 4, available_keys: 4, all_exhausted: false });
  assert.strictEqual(getEl('nav-gemini-quota-badge').textContent, '🟢 4/4 Keys');

  ctx.updateNavGeminiBadge({ total_keys: 4, available_keys: 2, all_exhausted: false });
  assert.strictEqual(getEl('nav-gemini-quota-badge').textContent, '🟡 2/4 Keys');

  ctx.updateNavGeminiBadge({ total_keys: 4, available_keys: 0, all_exhausted: true });
  assert.strictEqual(getEl('nav-gemini-quota-badge').textContent, '⏳ Cooldown');

  ctx.updateNavGeminiBadge({ total_keys: 0, available_keys: 0, all_exhausted: false });
  assert.strictEqual(getEl('nav-gemini-quota-badge').textContent, '🆓 Free Mode');

  // 13. Download M4B calls downloadOutput('ab', 'm4b') and blocks if running
  appState.ab.jobId = 'ab-job-42';
  appState.ab.status = 'running';
  ctx.window.location.href = '';
  toasts.length = 0;
  await ctx.downloadOutput('ab');
  assert.strictEqual(ctx.window.location.href, '', 'downloadOutput must block while audiobook is running');
  assert(toasts.some(t => t.type === 'info' && t.msg.includes('audiobook generation is completed')));

  appState.ab.status = 'done';
  ctx.window.location.href = '';
  ctx.downloadOutputM4b();
  assert.strictEqual(ctx.window.location.href, 'http://127.0.0.1:8000/api/download/ab-job-42?format=m4b');

  // 14. 1-Click Copy Translated Text to clipboard
  appState.tr.jobId = 'tr-job-1';
  getEl('tr-copy-btn').innerHTML = '📋 Αντιγραφή Κειμένου';
  nextFetchImpl = async (url) => {
    if (url.includes('/text')) {
      return { ok: true, status: 200, json: async () => ({ translated_text: 'Αυτό είναι το μεταφρασμένο κείμενο.', original_text: 'This is the original text.' }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  };
  await ctx.copyTranslatedText();
  assert.strictEqual(getEl('tr-copy-btn').innerHTML, '✅ Αντιγράφηκε!');

  // 15. Audiobook Duration Estimation in uploadFile('ab')
  nextFetchImpl = async (url) => {
    if (url.endsWith('/upload')) {
      return { ok: true, status: 200, json: async () => ({ job_id: 'ab-dur-1', file_type: 'pdf', estimated_pages: 45, detected_language: 'greek', is_comic: false }) };
    }
    return { ok: true, status: 200, json: async () => ([]) };
  };
  await ctx.uploadFile('ab', { name: 'novel_long.pdf', size: 2097152 });
  assert(getEl('ab-file-meta').textContent.includes('⏱️ ~1 ώρα 30 λ ακρόαση'), `Duration estimate missing in meta: ${getEl('ab-file-meta').textContent}`);

  // 16. playCompletionNotification runs safely in Node VM without throwing
  ctx.playCompletionNotification('Test Title', 'Test Body');

  console.log('NODE_UI_HARNESS_OK');
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Node UI harness failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        self.assertIn("NODE_UI_HARNESS_OK", res.stdout)
        print("   Node.js runtime DOM & state tests (16 assertions): OK")

    def test_5_voice_preview_can_be_stopped(self):
        """The voice test has a stop button: visible while a sample plays, stops it at once, hides when it ends."""
        print("-> 5. Testing the voice preview stop button...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        self.assertIn('id="ab-preview-stop-btn"', html)
        self.assertIn('onclick="stopVoicePreview()"', html)
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
const getEl = (id) => { if (!els.has(id)) els.set(id, { id, value: '', style: { display: '' } }); return els.get(id); };
const created = [];
class FakeAudio {
  constructor(src) { this.src = src; this.paused = true; this.listeners = {}; this.loads = 0; created.push(this); }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  play() { this.paused = false; return Promise.resolve(); }
  pause() { this.paused = true; }
  removeAttribute(name) { if (name === 'src') this.src = ''; }
  load() { this.loads += 1; }
  fire(ev) { (this.listeners[ev] || []).forEach((fn) => fn()); }
}
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  Audio: FakeAudio, EventSource: class { close() {} }, FormData: class { append() {} },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: getEl('html'), getElementById: getEl, querySelector: () => null,
    querySelectorAll: () => [], addEventListener() {}, createElement: getEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = () => {};
const btn = getEl('ab-preview-stop-btn');
btn.style.display = 'none';
ctx.playVoicePreview('el-GR-NestorasNeural', null, 'Καλημέρα σας.');
const first = created[created.length - 1];
assert.strictEqual(first.paused, false);
assert.strictEqual(btn.style.display, '', 'stop button shown while playing');
ctx.stopVoicePreview();
assert.strictEqual(first.paused, true, 'sound stops at once');
assert.strictEqual(first.src, '', 'download of the sample aborted');
assert.strictEqual(btn.style.display, 'none', 'stop button hidden again');
ctx.playVoicePreview('el-GR-AthinaNeural', null, 'Δεύτερο δείγμα.');
const second = created[created.length - 1];
first.fire('ended');                              // a stale event of the stopped sample changes nothing
assert.strictEqual(btn.style.display, '');
second.fire('ended');                             // the sample played to its end
assert.strictEqual(btn.style.display, 'none');
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Voice preview stop button: OK")

    def test_6_mixed_queue_lock_reason_is_visible(self):
        """A mixed (books + comics) queue keeps Auto-Start locked and says why under the switch, not only on hover."""
        print("-> 6. Testing the visible reason for the locked Auto-Start...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        self.assertIn('id="queue-auto-start-note"', html)
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', dataset: {},
    style: { display: '' }, setAttribute() {}, getAttribute() {}, removeAttribute() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const label = makeEl('label');
getEl('queue-auto-start-toggle').closest = () => label;
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = () => {};
const item = (name, comic) => ({ job_id: name, file_name: name, file_type: comic ? 'cbz' : 'pdf', status: 'queued',
  is_comic: comic, layout_mode: comic ? 'comic' : 'standard', output_format: 'pdf', progress: 0, current_step: '' });
const base = { is_running: false, paused: false, paused_for_quota: false, done_count: 0, max_items: 20 };
const note = getEl('queue-auto-start-note');
const toggle = getEl('queue-auto-start-toggle');
note.style.display = 'none';
ctx.renderBatchQueue(Object.assign({}, base, { items: [item('Blindsight.pdf', false), item('Nebraska.cbz', true)],
  is_mixed: true, auto_start: false, queued_count: 2, total_count: 2 }));
assert.strictEqual(note.style.display, '', 'reason shown for a mixed queue');
assert.strictEqual(toggle.disabled, true, 'Auto-Start stays locked');
assert.strictEqual(toggle.checked, false);
ctx.renderBatchQueue(Object.assign({}, base, { items: [item('Blindsight.pdf', false), item('Echopraxia.pdf', false)],
  is_mixed: false, auto_start: true, queued_count: 2, total_count: 2 }));
assert.strictEqual(note.style.display, 'none', 'no note for a books-only queue');
assert.strictEqual(toggle.disabled, false);
assert.strictEqual(toggle.checked, true);
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Locked Auto-Start reason visible: OK")

    def test_7_lone_queued_file_returns_to_upload_card(self):
        """Removing one of two queued, unstarted files puts the other back in the Upload Card with its style
        recommendation ("Εφαρμογή Προτεινόμενου"); a queue whose last file is already done stays a queue."""
        print("-> 7. Testing a lone queued file returning to the Upload Card...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', dataset: {},
    style: { display: '' }, setAttribute() {}, getAttribute() {}, removeAttribute() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const item = (name, status) => ({ job_id: name, file_name: name, file_type: 'pdf', status, is_comic: false,
  is_scanned: false, layout_mode: 'standard', output_format: 'pdf', source_lang: 'english', target_lang: 'greek',
  ai_polish: true, reading_direction: 'ltr', quota_behavior: 'wait', progress: 0, current_step: '' });
const base = { is_running: false, paused: false, paused_for_quota: false, done_count: 0, max_items: 20,
  is_mixed: false, auto_start: false };
let remaining = 'queued';
const calls = [];
const reply = (data) => ({ ok: true, status: 200, json: async () => data });
async function fakeFetch(url, opts = {}) {
  const method = opts.method || 'GET';
  calls.push(`${method} ${url}`);
  if (method === 'DELETE' && url.endsWith('/queue/Blindsight.pdf'))
    return reply(Object.assign({}, base, { items: [item('Echopraxia.pdf', remaining)], queued_count: 1, total_count: 1 }));
  if (method === 'DELETE' && url.endsWith('/queue/Echopraxia.pdf'))
    return reply(Object.assign({}, base, { items: [], queued_count: 0, total_count: 0 }));
  if (url.includes('/status/Echopraxia.pdf')) return reply({ total_pages: 120, file_name: 'Echopraxia.pdf' });
  if (url.includes('/preview/Echopraxia.pdf')) return reply({ preview_text: 'It began with a storm at sea.', subjects: [] });
  if (url.includes('/detect-genre')) return reply({ genre: 'literature', confidence: 0.9, reason: 'Narrative prose.' });
  return reply({});
}
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: fakeFetch,
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = () => {};
vm.runInContext("currentAppMode = 'advanced'", ctx);
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };

(async () => {
  ctx.renderBatchQueue(Object.assign({}, base, { items: [item('Blindsight.pdf', 'queued'), item('Echopraxia.pdf', 'queued')],
    queued_count: 2, total_count: 2 }));
  await ctx.removeQueueItem('Blindsight.pdf');
  await settle();
  assert.strictEqual(vm.runInContext('state.tr.jobId', ctx), 'Echopraxia.pdf', 'the last file is the single document');
  const leftQueue = () => calls.some((c) => c.startsWith('DELETE ') && c.endsWith('/queue/Echopraxia.pdf'));
  assert.ok(leftQueue(), 'it leaves the queue');
  assert.strictEqual(getEl('tr-queue-card').style.display, 'none');
  assert.strictEqual(getEl('tr-upload-zone').style.display, 'none');
  assert.strictEqual(getEl('tr-file-name').textContent, 'Echopraxia.pdf');
  assert.ok(getEl('tr-file-meta').textContent.includes('~120 pages'));
  assert.strictEqual(getEl('tr-start-btn').disabled, false);
  const hint = getEl('tr-genre-hint');
  assert.strictEqual(hint.style.display, 'flex', 'style recommendation shown');
  assert.ok(hint.innerHTML.includes('Εφαρμογή Προτεινόμενου'), hint.innerHTML);

  // the last file already translated: the queue stays as it is
  vm.runInContext('state.tr.jobId = null', ctx);
  calls.length = 0;
  remaining = 'done';
  await ctx.removeQueueItem('Blindsight.pdf');
  await settle();
  assert.strictEqual(vm.runInContext('state.tr.jobId', ctx), null);
  assert.ok(!leftQueue(), 'a finished file stays in the queue');
  process.stdout.write('OK');
})().catch((e) => { process.stdout.write(String(e && e.stack || e)); });
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Lone queued file back in the Upload Card: OK")

    def test_8_upload_progress_and_batch_failures(self):
        """An upload shows its percent and a bar, then 'processing' until the server answers; a file removed while
        uploading is cancelled without an error; a batch upload names the files that failed and why."""
        print("-> 8. Testing upload progress and the batch upload summary...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        for el in ('id="tr-upload-bar"', 'id="tr-upload-bar-fill"', 'id="ab-upload-bar"', 'id="tr-batch-upload"'):
            self.assertIn(el, html)
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', dataset: {},
    style: { display: '' }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    removeAttribute() {}, classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c),
    toggle() {} }, closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const xhrs = [];
class FakeXHR {
  constructor() { this.upload = {}; this.status = 0; this.responseText = ''; this.aborted = false; xhrs.push(this); }
  open(method, url) { this.url = url; }
  getResponseHeader() { return 'application/json'; }
  send(body) { this.body = body; }
  abort() { this.aborted = true; if (this.onabort) this.onabort(); }
  progress(loaded, total) { this.upload.onprogress({ loaded, total, lengthComputable: true }); }
  respond(status, obj) { this.status = status; this.responseText = JSON.stringify(obj); this.onload(); }
}
const toasts = [];
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, XMLHttpRequest: FakeXHR, Response, DOMException,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({ items: [], total_count: 0 }) }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = (msg, kind) => toasts.push([kind, msg]);
const settle = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setImmediate(r)); };
const MB = 1024 * 1024;
const ok = (name) => ({ job_id: name, file_name: name, file_type: 'pdf', estimated_pages: 12, is_comic: false,
  is_scanned: false, detected_language: 'english' });

(async () => {
  // one file: percent and bar, then processing, then Ready with the bar gone
  const meta = getEl('tr-file-meta'), bar = getEl('tr-upload-bar'), fill = getEl('tr-upload-bar-fill');
  const done = ctx.processFile({ name: 'Book.pdf', size: 10 * MB }, 'tr');
  await settle();
  assert.strictEqual(bar.style.display, '', 'bar shown at once');
  xhrs[0].progress(5 * MB, 10 * MB);
  assert.ok(meta.textContent.includes('Ανέβασμα 50%'), meta.textContent);
  assert.strictEqual(fill.style.width, '50%');
  xhrs[0].upload.onload();
  assert.ok(meta.textContent.includes('επεξεργασία'), meta.textContent);
  xhrs[0].respond(200, ok('J1'));
  await done; await settle();
  assert.ok(meta.textContent.includes('Ready'), meta.textContent);
  assert.strictEqual(bar.style.display, 'none', 'bar hidden once uploaded');
  assert.strictEqual(vm.runInContext('state.tr.jobId', ctx), 'J1');

  // removed while uploading: the upload stops, no error
  ctx.removeFile('tr');
  const second = ctx.processFile({ name: 'Other.pdf', size: 4 * MB }, 'tr');
  await settle();
  ctx.removeFile('tr');
  await second; await settle();
  assert.strictEqual(xhrs[1].aborted, true, 'upload cancelled');
  assert.ok(!toasts.some(([kind]) => kind === 'error'), JSON.stringify(toasts));
  assert.strictEqual(bar.style.display, 'none');

  // several files: overall progress, then a summary naming the one that failed
  const box = getEl('tr-batch-upload'), text = getEl('tr-batch-upload-text');
  const batch = ctx.enqueueMultipleFiles([{ name: 'A.pdf', size: 2 * MB }, { name: 'B.pdf', size: 2 * MB }]);
  await settle();
  xhrs[2].progress(1 * MB, 2 * MB);
  assert.strictEqual(box.style.display, '');
  assert.ok(text.textContent.includes('1/2') && text.textContent.includes('σύνολο 25%'), text.textContent);
  xhrs[2].respond(200, ok('JA'));
  await settle();
  xhrs[3].respond(500, { detail: "Δεν ήταν δυνατή η αποθήκευση του αρχείου 'B.pdf' στον server (No space left)." });
  await batch; await settle();
  assert.strictEqual(box.style.display, '', 'summary stays visible');
  assert.ok(text.innerHTML.includes('Ανέβηκαν 1 από 2') && text.innerHTML.includes('B.pdf')
    && text.innerHTML.includes('No space left'), text.innerHTML);
  process.stdout.write('OK');
})().catch((e) => { process.stdout.write(String(e && e.stack || e)); });
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Upload progress and batch summary: OK")

    def test_9_app_icon_for_every_browser_and_home_screen(self):
        """Safari and iOS do not use an SVG tab icon: the pages link PNG/ICO icons and a 180 px apple-touch-icon
        (an iPhone home-screen shortcut otherwise shows the first letter), all reachable before signing in."""
        print("-> 9. Testing the app icon files and links...")
        from PIL import Image
        from backend import auth
        front = Path("frontend")
        for page in ("index.html", "login.html"):
            html = (front / page).read_text(encoding="utf-8")
            for tag in ('rel="icon" href="/favicon.ico"' if page == "login.html" else 'rel="icon" href="favicon.ico"',
                        'type="image/svg+xml"', 'rel="apple-touch-icon"', 'rel="manifest"',
                        'name="apple-mobile-web-app-title" content="BookApp"'):
                self.assertIn(tag, html, f"{page}: {tag}")
            self.assertNotIn("<text y='.9em'", html, f"{page}: the emoji-only SVG icon is gone")
        apple = Image.open(front / "apple-touch-icon.png")
        self.assertEqual((apple.size, apple.mode), ((180, 180), "RGB"), "square and opaque, iOS rounds it itself")
        self.assertEqual(Image.open(front / "favicon.ico").info["sizes"], {(16, 16), (32, 32), (48, 48)})
        manifest = json.loads((front / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["short_name"], "BookApp")
        for icon in manifest["icons"]:
            self.assertTrue((front / icon["src"]).is_file(), icon["src"])
            if icon["type"] == "image/png":
                w, h = Image.open(front / icon["src"]).size
                self.assertEqual(f"{w}x{h}", icon["sizes"])
        for path in ("/favicon.ico", "/icon.svg", "/icon-32.png", "/apple-touch-icon.png", "/manifest.json"):
            self.assertTrue(auth.is_open_path(path), path)
        self.assertFalse(auth.is_open_path("/app.js"), "only the icons are open, not the app")
        print("   App icon files and links: OK")

    def test_10_interface_language_switch(self):
        """Every interface text of the pages exists in Greek and English (i18n.js), both pages carry the ΕΛ | EN switch,
        texts with numbers switch with their numbers, and book text / file names are never translated."""
        print("-> 10. Testing the Greek / English interface switch...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        from html.parser import HTMLParser
        from backend import auth

        class Texts(HTMLParser):
            VOID = {"br", "img", "input", "meta", "link", "hr", "source"}

            def __init__(self):
                super().__init__()
                self.stack, self.texts = [], []

            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                skip = tag in ("script", "style", "code") or a.get("translate") == "no"
                if tag not in self.VOID:
                    self.stack.append(skip or bool(self.stack and self.stack[-1]))
                if not (self.stack and self.stack[-1]) and not skip:
                    self.texts += [a[k] for k in ("title", "placeholder", "aria-label", "alt") if a.get(k)]

            def handle_endtag(self, tag):
                if tag not in self.VOID and self.stack:
                    self.stack.pop()

            def handle_data(self, data):
                if not (self.stack and self.stack[-1]):
                    self.texts.append(" ".join(data.split()))

        front = Path("frontend")
        texts = []
        for page in ("index.html", "login.html"):
            html = (front / page).read_text(encoding="utf-8")
            self.assertIn('data-ui-lang="el"', html, page)
            self.assertIn('data-ui-lang="en"', html, page)
            head = html.split("</head>")[0]
            self.assertIn("i18n.js", head, f"{page}: i18n.js loads in <head>, before the page text")
            parser = Texts()
            parser.feed(html)
            # Greek words or English phrases: names, formats and code examples are the same in both languages
            texts += [t for t in parser.texts if re.search(r"[Ͱ-Ͽ]{2,}|[A-Za-z]{3,} [A-Za-z]{3,}", t)]
        index = (front / "index.html").read_text(encoding="utf-8")
        for ident in ("tr-file-name", "reader-single-content", "glossary-tbody", "ins-result-body"):
            self.assertIn(f'id="{ident}" translate="no"', index, f"{ident} holds book content: never translated")
        self.assertTrue(auth.is_open_path("/i18n.js"), "the sign-in page loads it before signing in")

        same = {"DocTranslate & AudioBook", "AI Book Companion", "AI Book Companion — DocTranslate & AudioBook",
                "Smart Batch Queue:", "Graphic Novel / Comic", "AI Polish (Gemini)",
                "✨ AI Polish (Gemini)", "1-Click Insights", "⚡ Edge-TTS Neural", "George Kotsimpos", "Book Insights",
                "CBZ / CBR COMIC", "✨ Gemini Flash",
                "sudo journalctl -u bookapp | grep \"setup code\"", "docker logs bookapp"}
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const ctx = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
  localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
  document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
  window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', ctx);
const { I18N } = ctx;
const [texts, same] = JSON.parse(fs.readFileSync(0, 'utf8'));
const missing = texts.filter((t) => !same.includes(t) && !I18N._identify(t));
assert.deepStrictEqual(missing, [], 'interface texts without a Greek / English pair in i18n.js');
const t = (s, l) => I18N.text(s, l);
assert.strictEqual(t('🌐 Start Translation', 'el'), '🌐 Έναρξη μετάφρασης');
assert.strictEqual(t('🌐 Έναρξη μετάφρασης', 'en'), '🌐 Start Translation');
assert.strictEqual(t('Advanced Mode (Πλήρης Έλεγχος)', 'en'), 'Advanced Mode (Full Control)', 'mixed wording becomes one language');
assert.strictEqual(t('▶️ Start Batch Translation (12 files)', 'el'), '▶️ Έναρξη μαζικής μετάφρασης (12 αρχεία)');
assert.strictEqual(t('4.0 MB · ~340 pages · PDF · Ready', 'el'), '4.0 MB · ~340 σελίδες · PDF · Έτοιμο');
assert.strictEqual(t('15 λεπτά – 1 ώρα 5 λεπτά', 'en'), '15 minutes – 1 hour 5 minutes');
assert.strictEqual(t('Ready in 5 minutes', 'el'), 'Ready in 5 minutes', 'unknown text is left alone');
// messages written by the server: progress steps, joined end-of-job notes, errors
assert.strictEqual(t('Single-Pass AI Translation & Polish: batch 12/152 (36/336 pages)...', 'el'),
  'Μετάφραση & επιμέλεια με AI: παρτίδα 12/152 (36/336 σελίδες)...');
assert.strictEqual(t('🏆 Αναθεώρηση με το πρωτότυπο (πολύ αργή διαδικασία): τμήμα 3/50 · απομένουν ~1 ώρα 12 λεπτά…', 'en'),
  '🏆 Revision against the original (very slow): part 3/50 · ~1 hour 12 minutes left…');
assert.strictEqual(t('⚠️ 1 page(s) still contain text in the original language (pages 7 of the original), also after asking Gemini again: perhaps quotations kept on purpose (an epigraph, verse discussed for its metre); please check them. ' +
  '2 word(s) contain letters of another alphabet (ποгда, Ίσות): please check them.', 'el'),
  '⚠️ 1 σελίδες έχουν ακόμη κείμενο στη γλώσσα του πρωτοτύπου (σελίδες 7 του πρωτοτύπου), και μετά από δεύτερη προσπάθεια με το Gemini: ίσως αποσπάσματα που κρατήθηκαν σκόπιμα (ένα μότο, στίχοι που εξετάζονται για το μέτρο τους)· ελέγξτε τες. ' +
  '2 λέξεις έχουν γράμματα άλλου αλφαβήτου (ποгда, Ίσות): ελέγξτε τες.', 'joined notes are switched one by one');
assert.ok(t('⚠️ Audiobook ready! 3 part(s) in a script this voice cannot read were skipped; 2 part(s) read by Nestoras, ' +
  'because Athina returned no audio.', 'el').includes('παραλείφθηκαν· 2 τμήματα'), "';' is a question mark in Greek: '·'");
assert.strictEqual(t('Λάθος όνομα χρήστη ή κωδικός.', 'en'), 'Wrong username or password.');
// the pieces of the time left in the progress card
assert.strictEqual(t('⏳ Απομένουν: ', 'en').trim(), '⏳ Time left:');
assert.strictEqual(t('1 ώρα 53 λεπτά', 'en'), '1 hour 53 minutes');
assert.strictEqual(t('λιγότερο από 1 λεπτό', 'en'), 'less than 1 minute');
assert.strictEqual(t('5.0 σελ/λ', 'en'), '5.0 pages/min');
assert.strictEqual(t('12 τμήματα/λ', 'en'), '12 parts/min');
assert.strictEqual(t('+ το 2ο πέρασμα AI μετά', 'en'), '+ the 2nd AI pass afterwards');
assert.strictEqual(t('⚠️ Something unknown. Another unknown sentence.', 'el'), '⚠️ Something unknown. Another unknown sentence.');
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], input=json.dumps([texts, sorted(same)]), capture_output=True,
                             text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print(f"   Interface language switch ({len(texts)} texts with both languages): OK")

    def test_11_quick_download_updates_the_main_button(self):
        """After a finished translation, a quick-download button (DOCX next to 'Download PDF') makes DOCX the chosen
        format: the main button then says DOCX and downloads DOCX."""
        print("-> 11. Testing the main download button after a quick download...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        self.assertNotIn("</span> File", Path("frontend/index.html").read_text(encoding="utf-8"),
                         "the caption is 'Download PDF', which also reads right in Greek ('Λήψη PDF')")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', href: '', dataset: {},
    style: { display: '' }, setAttribute() {}, getAttribute() {}, removeAttribute() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const win = { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} };
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, Notification: undefined, Audio: class { play() { return Promise.resolve(); } },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  window: win,
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = () => {};
ctx.playCompletionNotification = () => {};
vm.runInContext("state.tr.jobId = 'J1'; state.tr.status = 'done';", ctx);
getEl('tr-layout-mode').value = 'standard';
getEl('tr-output-format').value = 'pdf';
ctx.showResult('tr', { output_format: 'pdf', layout_mode: 'standard' });
const label = getEl('tr-format-label');
assert.strictEqual(label.textContent, 'PDF');
ctx.downloadOutput('tr', 'docx');
assert.ok(win.location.href.includes('format=docx'), 'the quick button downloads DOCX');
assert.strictEqual(label.textContent, 'DOCX', 'the main button now says DOCX');
assert.ok(getEl('tr-download-btn').href.includes('format=docx'));
assert.ok(getEl('tr-result-meta').textContent.includes('DOCX'));
assert.ok(getEl('fmt-docx').classList.contains('active'), 'the settings show DOCX as chosen');
win.location.href = '';
ctx.downloadOutput('tr');
assert.ok(win.location.href.includes('format=docx'), 'the main button downloads DOCX');
// a graphic novel keeps its caption form
getEl('tr-layout-mode').value = 'comic';
ctx.showResult('tr', { output_format: 'pdf', layout_mode: 'comic' });
ctx.downloadOutput('tr', 'epub');
assert.strictEqual(label.textContent, 'Graphic Novel (EPUB)');
// live finding: a book narrated again with another voice played the earlier voice (the same address, the browser's
// copy); each audiobook of the book now has an address of its own
ctx.loadAudioChapters = () => {}; ctx.loadReadAlong = () => {};
vm.runInContext("state.ab.jobId = 'J1';", ctx);
ctx.showResult('ab', { file_name: 'Raven.pdf', voice_name: 'Aria (Female)', updated_at: 1700000000.25 });
const first = getEl('ab-audio-element').src;
assert.ok(first.endsWith('/download/J1?format=mp3&v=1700000000250'), first);
ctx.showResult('ab', { file_name: 'Raven.pdf', voice_name: 'Jenny (Female)', updated_at: 1700000900.5 });
assert.notStrictEqual(getEl('ab-audio-element').src, first, 'the second audiobook is not the first one');
assert.ok(getEl('ab-download-btn').href.endsWith('format=mp3&v=1700000900500'));
assert.ok(getEl('ab-download-m4b-btn').href.endsWith('format=m4b&v=1700000900500'));
assert.strictEqual(getEl('ab-player-voice').textContent, 'Jenny (Female) · MP3 High Fidelity');
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Main download button follows a quick download: OK")

    def test_12_gemini_keys_window_eight_slots_and_waiting_status(self):
        """The keys window has 8 slots (5-8 fold out), and says what waits for Gemini: models at their limit on how
        many keys and until when, and the viewer's waiting jobs; nothing when all is well."""
        print("-> 12. Testing the Gemini keys window: 8 slots and the waiting status...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        for n in range(1, 9):
            self.assertIn(f'id="pool-slot-status-{n}"', html)
        self.assertIn('id="gemini-api-key-8"', html)
        self.assertIn('id="gemini-more-slots"', html)
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', open: false,
    dataset: {}, style: { display: '' }, setAttribute() {}, getAttribute() {}, removeAttribute() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
assert.strictEqual(vm.runInContext('GEMINI_SLOT_IDS.length', ctx), 8);
assert.strictEqual(vm.runInContext('GEMINI_SLOT_IDS[7]', ctx), 'gemini-api-key-8');
const now = Date.now() / 1000;
const pool = { total_keys: 6, available_keys: 6, all_exhausted: false,
  slots: Array.from({ length: 6 }, (_, i) => ({ slot: i + 1, is_active: i === 0, is_exhausted: false,
    cooling_models: i < 2 ? ['gemini-3.5-flash'] : [] })),
  cooling_models: [{ model: 'gemini-3.5-flash', keys: 2, reset_timestamp: now + 3 * 3600, remaining_sec: 3 * 3600 }] };
ctx.renderGeminiPoolStatus(pool);
assert.ok(getEl('pool-slot-status-1').textContent.includes('1 μοντέλα στο όριο'), getEl('pool-slot-status-1').textContent);
assert.strictEqual(getEl('pool-slot-status-3').textContent, '🟢 Ενεργό (Active)', 'keys take turns: none on standby');
assert.strictEqual(getEl('pool-slot-status-7').textContent, '⚪ Κενό', 'slots 7-8 are empty but drawn');
const box = getEl('ai-polish-quota-warning-banner');
const body = getEl('ai-polish-quota-warning-text');
const title = getEl('ai-polish-quota-warning-title');
// only a model at its limit: the app goes on with the others
ctx.renderGeminiWaitStatus({ exhausted: false, pool, waiting_jobs: [] });
assert.strictEqual(box.style.display, 'block');
assert.ok(title.textContent.startsWith('ℹ️'), title.textContent);
assert.ok(body.innerHTML.includes('gemini-3.5-flash: όριο ημέρας σε 2 από 6 κλειδιά'), body.innerHTML);
// a job waits for it
ctx.renderGeminiWaitStatus({ exhausted: false, pool, waiting_jobs: [{ file_name: 'Blindsight.pdf' }] });
assert.ok(title.textContent.startsWith('⏳'), title.textContent);
assert.ok(body.innerHTML.includes('Περιμένουν την ανανέωση: «Blindsight.pdf»'), body.innerHTML);
assert.ok(body.innerHTML.includes('άλλον λογαριασμό Google'));
// every key spent
ctx.renderGeminiWaitStatus({ exhausted: true, reset_timestamp: now + 600, remaining_seconds: 600,
  pool: { total_keys: 2, cooling_models: [] }, waiting_jobs: [] });
assert.ok(body.innerHTML.includes('Εξαντλήθηκε το ημερήσιο όριο σε όλα τα κλειδιά') && body.innerHTML.includes('10 λεπτά'), body.innerHTML);
// all well: no box
ctx.renderGeminiWaitStatus({ exhausted: false, pool: { total_keys: 2, cooling_models: [] }, waiting_jobs: [] });
assert.strictEqual(box.style.display, 'none');
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Gemini keys window (8 slots, waiting status): OK")

    def test_13_time_left_follows_the_recent_pace(self):
        """The time left comes from the pace over the last minutes, counted from what the page first sees: a reload
        in the middle of a long job does not divide hours of work by a few seconds, a fast start from cached batches
        and a wait for Gemini limits fade out, the unit is right, and long times are in hours."""
        print("-> 13. Testing the time-left estimate...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', dataset: {},
    style: { display: '' }, setAttribute() {}, getAttribute() {}, removeAttribute() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
vm.runInContext('Date.now = () => globalThis.__now;', ctx);
const T0 = 1.8e12;
const at = (sec) => { ctx.__now = T0 + sec * 1000; };
const tr = (done, extra = {}) => ctx.updateProgress('tr', Object.assign({ status: 'running', progress: 50,
  current_step: 'Single-Pass AI Translation', total_chunks: 80, done_chunks: Math.floor(done / 5),
  total_pages: 400, done_pages: done }, extra));
const eta = getEl('tr-progress-eta');
const shown = () => eta.style.display !== 'none';

// a reload in the middle: 200 of 400 pages were done hours ago, the page sees them at once
at(0); tr(200);
assert.ok(!shown(), 'no guess from the first look');
at(60); tr(205);
assert.ok(!shown(), 'one step is not a pace yet');
at(120); tr(210);
assert.ok(shown(), eta.innerHTML);
assert.ok(eta.innerHTML.includes('~<span>38 λεπτά</span>'), eta.innerHTML);   // 190 left at 5 pages/min
assert.ok(eta.innerHTML.includes('5.0 σελ/λ'), eta.innerHTML);
assert.ok(!eta.innerHTML.includes('2ο πέρασμα'), 'no second pass without Maximum quality');

// hours, and the second pass of Maximum quality is mentioned
vm.runInContext('state.tr.etaSamples = [];', ctx);
at(1000); tr(100, { max_quality: true });
at(1060); tr(101, { max_quality: true });
at(1120); tr(102, { max_quality: true });   // 1 page/min, 298 left
assert.ok(eta.innerHTML.includes('~<span>4 ώρες 58 λεπτά</span>'), eta.innerHTML);
assert.ok(eta.innerHTML.includes('+ το 2ο πέρασμα AI μετά'), eta.innerHTML);

// a fast start from cached batches fades out: after five minutes only the real pace counts
vm.runInContext('state.tr.etaSamples = [];', ctx);
at(5000); tr(0);
at(5005); tr(150);                           // restored from the checkpoint in a burst
for (let k = 1; k <= 12; k++) { at(5005 + k * 60); tr(150 + 2 * k); }   // then 2 pages a minute
assert.ok(eta.innerHTML.includes('2.0 σελ/λ'), eta.innerHTML);
assert.ok(eta.innerHTML.includes('~<span>1 ώρα 53 λεπτά</span>'), eta.innerHTML);  // 226 left at 2 a minute

// a long wait for Gemini limits: hidden while nothing moves, then measured afresh
at(5005 + 12 * 60 + 400); tr(174);
assert.ok(!shown(), 'nothing moved for minutes: no time left');
at(9000); tr(176);
assert.ok(!shown(), 'after the wait the pace starts again');
at(9060); tr(178); at(9120); tr(180);
assert.ok(shown() && eta.innerHTML.includes('2.0 σελ/λ'), eta.innerHTML);

// not running (queued, waiting, stopped): hidden, and the next run measures afresh
tr(180, { status: 'waiting_quota' });
assert.ok(!shown());
assert.strictEqual(vm.runInContext('state.tr.etaSamples.length', ctx), 0);

// almost done
vm.runInContext('state.tr.etaSamples = [];', ctx);
at(20000); tr(390); at(20030); tr(394); at(20060); tr(398);
assert.ok(eta.innerHTML.includes('<span>λιγότερο από 1 λεπτό</span>'), eta.innerHTML);

// an audiobook counts parts, per minute
const ab = (done) => ctx.updateProgress('ab', { status: 'running', progress: 10, current_step: '', total_chunks: 300,
  done_chunks: done, total_pages: 0, done_pages: 0 });
at(30000); ab(10); at(30030); ab(13); at(30060); ab(16);
const abEta = getEl('ab-progress-eta');
assert.ok(abEta.innerHTML.includes('6.0 τμήματα/λ'), abEta.innerHTML);
assert.ok(abEta.innerHTML.includes('~<span>47 λεπτά</span>'), abEta.innerHTML);   // 284 left at 6 a minute
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Time left from the recent pace: OK")

    def test_14_help_window_in_both_languages(self):
        """The ❓ help window holds a short guide and the FAQ twice, in Greek and in English, with the same
        questions; only the block of the interface language shows, and neither is switched word by word."""
        print("-> 14. Testing the help window (guide & FAQ)...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        self.assertIn('id="btn-help" onclick="openHelpModal()"', html)
        self.assertIn('id="help-modal"', html)
        modal = html.split('id="help-modal"', 1)[1].split("MODAL: DISTRACTION-FREE READER", 1)[0]
        el = modal.split('<section class="help-lang" lang="el" translate="no">', 1)[1].split("</section>", 1)[0]
        en = modal.split('<section class="help-lang" lang="en" translate="no">', 1)[1].split("</section>", 1)[0]
        self.assertGreaterEqual(el.count("<details>"), 10, "a useful number of questions")
        self.assertEqual(el.count("<details>"), en.count("<details>"), "the same questions in both languages")
        self.assertEqual(el.count("<h4>"), en.count("<h4>"), "the same guide sections in both languages")
        prose = re.sub(r"<code>.*?</code>", " ", el)  # a command to type is not prose (docker compose exec ...)
        self.assertIsNone(re.search(r"[A-Za-z]{4,} [a-z]{4,} [a-z]{4,}", re.sub(r"<[^>]+>", " ", prose).replace("Graphic Novel", "")),
                          "the Greek block is in Greek")
        self.assertIsNone(re.search(r"[Ͱ-Ͽ]{3,}", re.sub(r"<[^>]+>", " ", en).replace("ΕΛ", "")), "the English block is in English")
        self.assertIn('html[lang="en"] .help-lang[lang="el"]', css)
        self.assertIn('html:not([lang="en"]) .help-lang[lang="en"]', css)
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  return { id, value: '', textContent: '', innerHTML: '', style: { display: 'none' }, dataset: {}, scrollTop: 0,
    setAttribute() {}, getAttribute() {}, removeAttribute() {}, classList: { add() {}, remove() {}, contains: () => false, toggle() {} },
    closest: () => null, addEventListener() {}, querySelector() { return body; }, querySelectorAll: () => [] };
}
const body = makeEl('help-body');
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
body.scrollTop = 300;
ctx.openHelpModal();
assert.strictEqual(getEl('help-modal').style.display, 'flex');
assert.strictEqual(body.scrollTop, 0, 'opens at the top');
ctx.closeHelpModal();
assert.strictEqual(getEl('help-modal').style.display, 'none');
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Help window in Greek and English: OK")

    def test_15_theme_follows_daylight(self):
        """Light by day and dark at night by default (sunrise and sunset at Athens); the button switches by hand
        until the next sunrise or sunset, and then the automatic theme comes back."""
        print("-> 15. Testing the automatic light / dark theme...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        from backend import auth
        self.assertTrue(auth.is_open_path("/theme.js"), "the sign-in page loads it before signing in")
        for page in ("index.html", "login.html"):
            html = Path("frontend", page).read_text(encoding="utf-8")
            self.assertIn("theme.js", html.split("</head>")[0], f"{page}: theme.js in <head>, so no flash of the other theme")
            self.assertNotIn("localStorage.getItem('bookapp_theme')", html, f"{page}: no lasting theme choice any more")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const store = new Map([['bookapp_theme', 'dark']]);  // a choice saved by the former button
const attrs = {};
const ctx = vm.createContext({ console, setInterval: () => 1, Intl,
  localStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k) },
  document: { hidden: false, addEventListener() {},
    documentElement: { setAttribute: (k, v) => { attrs[k] = v; }, getAttribute: (k) => attrs[k] ?? null } } });
vm.runInContext(fs.readFileSync('frontend/theme.js', 'utf8') + ';globalThis.T = BookAppTheme;', ctx);
const T = ctx.T;
assert.ok(!store.has('bookapp_theme'), 'the former lasting choice is dropped');
T._setPlace(37.98, 23.73);  // Athens
const close = (ms, iso, label) => assert.ok(Math.abs(ms - Date.parse(iso)) < 6 * 60000, `${label}: ${new Date(ms).toISOString()} vs ${iso}`);
let sun = T._sunTimes(Date.parse('2026-06-21T10:00:00Z'), 37.98, 23.73);
close(sun.rise, '2026-06-21T03:02:00Z', 'summer sunrise 06:02');
close(sun.set, '2026-06-21T17:51:00Z', 'summer sunset 20:51');
sun = T._sunTimes(Date.parse('2026-12-21T10:00:00Z'), 37.98, 23.73);
close(sun.rise, '2026-12-21T05:38:00Z', 'winter sunrise 07:38');
close(sun.set, '2026-12-21T15:10:00Z', 'winter sunset 17:10');
assert.ok(T._sunTimes(Date.parse('2026-12-21T10:00:00Z'), 78, 15).always === 'night', 'polar night');

const day = Date.parse('2026-12-21T11:00:00Z');      // 13:00 in Athens
const night = Date.parse('2026-12-21T19:00:00Z');    // 21:00
const nextMorning = Date.parse('2026-12-22T07:00:00Z');
assert.strictEqual(T.current(day), 'light');
assert.strictEqual(T.current(night), 'dark');
assert.strictEqual(T.apply(day), 'light');
assert.strictEqual(attrs['data-theme'], 'light');
// switched by hand at midday: dark until sunset, then the automatic (dark) theme, then light next morning
assert.strictEqual(T.toggle(day), 'dark');
assert.ok(T.isManual(day));
close(JSON.parse(store.get('bookapp_theme_choice')).until, '2026-12-21T15:10:00Z', 'the choice lasts until sunset');
assert.strictEqual(T.current(day + 3600000), 'dark', 'the choice holds');
assert.strictEqual(T.current(night), 'dark');
assert.ok(!T.isManual(night), 'after sunset the theme is automatic again');
assert.strictEqual(T.current(nextMorning), 'light');
// switched by hand at night: light until sunrise
assert.strictEqual(T.toggle(night), 'light');
assert.strictEqual(T.current(night + 3600000), 'light');
assert.strictEqual(T.current(nextMorning), 'light');
assert.strictEqual(T.current(Date.parse('2026-12-22T19:00:00Z')), 'dark', 'next evening: dark again');
// switching back to the automatic theme leaves no choice behind
T.toggle(night + 3600000);
assert.ok(!store.has('bookapp_theme_choice'));
process.stdout.write('OK');
"""
        env = dict(os.environ, TZ="Europe/Athens")
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30, env=env)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Light by day, dark at night, manual switch until the next change: OK")

    def test_16_scanned_book_choice_sample_and_estimate(self):
        """A scanned PDF offers Book / Comic; a sample sends its pages and resumes as the same sample; the estimate
        line says how many Gemini requests and what the keys allow, in both interface languages."""
        print("-> 16. Testing the scanned-book choice, the sample run and the request estimate...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        index = Path("frontend/index.html").read_text(encoding="utf-8")
        for el_id in ("tr-scan-choice", "scan-kind-book", "scan-kind-comic", "tr-sample-row", "tr-sample-from",
                      "tr-sample-to", "tr-sample-btn", "tr-estimate", "tr-sample-done"):
            self.assertIn(f'id="{el_id}"', index)
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', href: '', dataset: {},
    style: { display: '' }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    removeAttribute() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c),
      toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)) },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const calls = [];
const win = { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} };
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, Notification: undefined, Audio: class { play() { return Promise.resolve(); } },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, sessionStorage: { getItem: () => null, setItem() {} },
  URLSearchParams,
  fetch: async (url, opts) => { calls.push({ url, opts }); return { ok: true, status: 200, json: async () => ({}) }; },
  window: win,
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = () => {};
ctx.connectSSE = () => {};
ctx.closeEditor = () => {};
vm.runInContext("state.tr.jobId = 'J1'; state.tr.status = 'idle'; state.tr.estimatedPages = 120;", ctx);
getEl('tr-layout-mode').value = 'standard';
getEl('tr-output-format').value = 'pdf';
getEl('tr-file-name').textContent = 'Old Scan.pdf';

(async () => {
  // Book / Comic
  ctx.showScanChoice('comic');
  assert.strictEqual(getEl('tr-scan-choice').style.display, '');
  assert.strictEqual(getEl('tr-layout-mode').value, 'comic', 'Comic locks the Graphic Novel layout');
  assert.ok(getEl('scan-kind-comic').classList.contains('active'));
  ctx.chooseScanKind('book');
  assert.strictEqual(vm.runInContext('state.tr.scanKind', ctx), 'book');
  assert.strictEqual(getEl('tr-layout-mode').value, 'standard', 'Book unlocks the book layouts');
  assert.strictEqual(getEl('scan-kind-book').attrs['aria-checked'], 'true');
  assert.strictEqual(getEl('scan-kind-comic').attrs['aria-checked'], 'false');
  assert.strictEqual(getEl('tr-scan-hint-comic').style.display, 'none');

  // the sample row: pages 1-10 by default, kept within the document
  ctx.updateSampleRow(true);
  assert.strictEqual(getEl('tr-sample-row').style.display, '');
  assert.strictEqual(getEl('tr-sample-unit').textContent, 'σελίδες');
  assert.strictEqual(getEl('tr-sample-to').value, '10');
  getEl('tr-sample-from').value = '3'; getEl('tr-sample-to').value = '500';
  assert.deepStrictEqual(Array.from(ctx.readSampleRange()), [3, 120]);
  getEl('tr-sample-to').value = '12';

  const lastBody = () => JSON.parse(calls.filter((c) => /\/translate$/.test(c.url)).pop().opts.body);
  ctx.startSampleTranslation();
  await new Promise((r) => setImmediate(r));
  let body = lastBody();
  assert.strictEqual(body.page_from, 3); assert.strictEqual(body.page_to, 12);
  assert.strictEqual(body.read_scanned_text, true, 'the Book choice reads the text first');
  assert.strictEqual(getEl('tr-sample-row').style.display, 'none', 'hidden while it runs');
  // a stopped sample resumes as the same sample
  vm.runInContext("state.tr.status = 'error';", ctx);
  await ctx.resumeTranslation('tr');
  body = lastBody();
  assert.strictEqual(body.page_from, 3, 'resume keeps the sample');
  // the whole book after the sample
  vm.runInContext("state.tr.status = 'done';", ctx);
  ctx.startFullAfterSample();
  await new Promise((r) => setImmediate(r));
  body = lastBody();
  assert.strictEqual(body.page_from, null); assert.strictEqual(body.page_to, null);
  vm.runInContext("state.tr.status = 'done';", ctx);
  await ctx.resumeTranslation('tr');
  assert.strictEqual(lastBody().page_from, null, 'after a whole-book start, resume is the whole book');

  // the finished sample says so, with a button for the whole book
  ctx.playCompletionNotification = () => {};
  ctx.showResult('tr', { output_format: 'pdf', layout_mode: 'standard', sample_range: [3, 13] });
  assert.strictEqual(getEl('tr-sample-done').style.display, '');
  assert.ok(getEl('tr-sample-done-text').textContent.includes('3–13'));
  ctx.showResult('tr', { output_format: 'pdf', layout_mode: 'standard', sample_range: null });
  assert.strictEqual(getEl('tr-sample-done').style.display, 'none');

  // the estimate query carries the settings
  getEl('tr-ai-polish').checked = true;
  const q = new URLSearchParams(ctx.estimateQuery([1, 10]));
  assert.strictEqual(q.get('ai_polish'), 'true'); assert.strictEqual(q.get('read_scanned_text'), 'true');
  assert.strictEqual(q.get('page_from'), '1'); assert.strictEqual(q.get('page_to'), '10');

  // the estimate line
  const base = { has_key: true, keys: 3, best_per_day: 60, best_days: 2, read_scanned_text: true };
  let html = ctx.formatEstimate({ ...base, requests: { read: 120, translate: 50, revise: 0 }, total: 170 },
    { sample: [1, 10], total: 18 });
  assert.ok(html.includes('📊 Εκτίμηση: ~170 αιτήματα Gemini'));
  assert.ok(html.includes('~120 ανάγνωση σελίδων') && html.includes('~50 μετάφραση'));
  assert.ok(html.includes('χωράνε σήμερα'), html);
  assert.ok(html.includes('Δείγμα 1–10: ~18 αιτήματα.'));
  html = ctx.formatEstimate({ ...base, requests: { read: 0, translate: 90, revise: 0 }, total: 90 });
  assert.ok(html.includes('ελαφρύτερο μοντέλο'), html);
  html = ctx.formatEstimate({ ...base, requests: { read: 0, translate: 50, revise: 50 }, total: 100 });
  assert.ok(html.includes('~2 μέρες') && html.includes('~50 2ο πέρασμα'), html);
  assert.ok(ctx.formatEstimate({ ...base, read_scanned_text: false, requests: {}, total: 0 }).includes('δωρεάν μηχανή'));
  assert.ok(ctx.formatEstimate({ ...base, has_key: false, requests: { read: 5 }, total: 5 }).includes('Χρειάζεται κλειδί Gemini'));

  // every piece of it switches to English
  const i18n = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
    localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
    document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
    window: {}, NodeFilter: {} });
  vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18n);
  const t = (s) => i18n.I18N.text(s, 'en');
  const pieces = [];
  for (const e of [
    { ...base, requests: { read: 120, translate: 50, revise: 0 }, total: 170 },
    { ...base, requests: { read: 0, translate: 90, revise: 0 }, total: 90 },
    { ...base, requests: { read: 0, translate: 50, revise: 50 }, total: 100 },
    { ...base, read_scanned_text: false, requests: {}, total: 0 },
    { ...base, has_key: false, requests: { read: 5 }, total: 5 },
  ]) {
    const h = ctx.formatEstimate(e, { sample: [1, 10], total: 1 });
    for (const m of h.matchAll(/<span>([^<]*)<\/span>/g)) pieces.push(m[1]);
  }
  pieces.push('🧪 Αυτό είναι δείγμα (3–13). Αν σας αρέσει, μεταφράστε όλο το βιβλίο.',
    '📖 Ανάγνωση σκαναρισμένων σελίδων (Gemini Vision): σελίδα 12 από 300...');
  const untranslated = pieces.filter((p) => t(p) === p);
  assert.deepStrictEqual(untranslated, [], 'estimate / sample texts without an English pair');
  // the server's own wording (English) in a Greek interface
  const el = (s) => i18n.I18N.text(s, 'el');
  assert.strictEqual(el('Exported PDF · 🧪 Sample: pages 1–12'), 'Εξήχθη PDF · 🧪 Δείγμα: σελίδες 1–12');
  assert.ok(!el('3 scanned page(s) could not be read (4, 9, 12): timed out. Start again to read them: the pages already read are kept.').includes('Start again'));
  assert.ok(!el('A scanned book needs a Gemini API key: Gemini Vision reads the text of its page images. Add a key with 🔑, or choose Comic to translate on the page images.').includes('needs'));
  assert.strictEqual(t('Τα κλειδιά σας (3) δίνουν ~60 την ημέρα στο καλύτερο μοντέλο: χωράνε σήμερα.'),
    'Your keys (3) give ~60 a day on the best model: it fits today.');
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Scanned-book choice, sample run and request estimate: OK")

    def test_17_read_along_bilingual_and_devices(self):
        """The player lights the sentence being read and jumps to a clicked one; the bilingual download follows the
        chosen format; the Devices window shows the e-reader link's state and makes a new link."""
        print("-> 17. Testing reading along, the bilingual download and the Devices window...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        index = Path("frontend/index.html").read_text(encoding="utf-8")
        for el_id in ("ab-readalong-btn", "ab-readalong", "ab-readalong-text", "ab-readalong-follow", "tr-bilingual-btn",
                      "btn-devices", "devices-modal", "opds-link", "opds-new-btn"):
            self.assertIn(f'id="{el_id}"', index)
        self.assertIn('id="ab-readalong-text" translate="no"', index, "the book's own text is never switched")
        self.assertNotIn("ntfy", index, "phone notifications were removed")
        app_js = Path("frontend/app.js").read_text(encoding="utf-8")
        smart = app_js[app_js.index("async function executeSmartResume"):]
        self.assertIn("startTranslation({ keepSavedFormat: true, resume: true })", smart[:1200],
                      "the Smart Resume banner resumes a stopped sample as that sample")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: true, disabled: false, title: '', href: '', dataset: {},
    style: { display: '' }, attrs: {}, offsetTop: 0, offsetHeight: 20, clientHeight: 300, scrollTop: 0,
    setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; }, removeAttribute() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c),
      toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)) },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const calls = [];
const win = { location: { origin: 'http://192.168.1.5:8000', hostname: '192.168.1.5', protocol: 'http:', href: '' },
  addEventListener() {}, confirm: () => true };
const responses = {};
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, Notification: undefined,
  Audio: class { play() { return Promise.resolve(); } },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, URLSearchParams,
  fetch: async (url, opts) => { calls.push({ url, opts });
    const r = Object.entries(responses).sort((a, b) => b[0].length - a[0].length).find(([k]) => url.includes(k));
    return { ok: true, status: 200, json: async () => (r ? r[1] : {}) }; },
  window: win, navigator: {},
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = () => {};
(async () => {
  // reading along
  responses['/read-along'] = { segments: [
    { s: 0, e: 1000, t: 'First <one>.', p: 1 }, { s: 1000, e: 2500, t: 'Second.', p: 0 }, { s: 2500, e: 4000, t: 'Τρίτη.', p: 1 }] };
  vm.runInContext("state.ab.jobId = 'A1';", ctx);
  await ctx.loadReadAlong('A1');
  assert.strictEqual(getEl('ab-readalong-btn').style.display, '', 'the button shows when there are times');
  const idx = (ms) => ctx.readAlongIndex(ms);
  assert.deepStrictEqual([idx(-5), idx(0), idx(999), idx(1000), idx(2499), idx(9000)], [-1, 0, 0, 1, 1, 2]);
  const box = getEl('ab-readalong-text');
  const spans = {};
  box.querySelector = (sel) => { const m = /data-i="(-?\d+)"/.exec(sel); if (!m) return null;
    return spans[m[1]] || (spans[m[1]] = makeEl('span' + m[1])); };
  getEl('ab-readalong').style.display = 'none';
  ctx.toggleReadAlong();
  assert.strictEqual(getEl('ab-readalong').style.display, '');
  assert.strictEqual(getEl('ab-readalong-btn').attrs['aria-expanded'], 'true');
  assert.ok(box.innerHTML.includes('First &lt;one&gt;.'), 'book text is escaped');
  assert.strictEqual((box.innerHTML.match(/<p>/g) || []).length, 2, 'paragraphs kept');
  ctx.readAlongAt(1200);
  assert.ok(spans['1'].classList.contains('ra-current'));
  ctx.readAlongAt(3000);
  assert.ok(!spans['1'].classList.contains('ra-current') && spans['2'].classList.contains('ra-current'));
  // no times for an audiobook: no button
  responses['/read-along'] = { segments: [] };
  await ctx.loadReadAlong('A1');
  assert.strictEqual(getEl('ab-readalong-btn').style.display, 'none');

  // bilingual download in the chosen format (PDF when the chosen one has no bilingual form)
  vm.runInContext("state.tr.jobId = 'T1'; state.tr.status = 'done';", ctx);
  getEl('tr-output-format').value = 'docx';
  ctx.downloadBilingual();
  assert.ok(win.location.href.endsWith('/download/T1/bilingual?format=docx'), win.location.href);
  getEl('tr-output-format').value = 'txt';
  ctx.downloadBilingual();
  assert.ok(win.location.href.endsWith('/bilingual?format=pdf'));
  ctx.playCompletionNotification = () => {};
  getEl('tr-layout-mode').value = 'comic';
  ctx.showResult('tr', { output_format: 'pdf', layout_mode: 'comic' });
  assert.strictEqual(getEl('tr-bilingual-btn').style.display, 'none', 'no bilingual comic');
  ctx.showResult('tr', { output_format: 'pdf', layout_mode: 'standard' });
  assert.strictEqual(getEl('tr-bilingual-btn').style.display, '');

  // the Devices window
  responses['/connections'] = { opds: { exists: true, created: 1764000000 } };
  await ctx.openDevicesModal();
  assert.strictEqual(getEl('devices-modal').style.display, 'flex');
  assert.ok(getEl('opds-status').textContent.startsWith('Υπάρχει σύνδεσμος από'));
  assert.strictEqual(getEl('opds-remove-btn').style.display, '');
  assert.strictEqual(getEl('opds-localhost-note').style.display, 'none', 'a LAN address works on the e-reader');
  responses['/connections/opds'] = { path: '/opds/SECRET123/' };
  await ctx.newOpdsLink();
  assert.strictEqual(getEl('opds-link').value, 'http://192.168.1.5:8000/opds/SECRET123/');
  assert.strictEqual(getEl('opds-link-box').style.display, '');
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Reading along, bilingual download and Devices window: OK")

    def test_18_more_book_insights(self):
        """The 'More about the book' card: its buttons follow the document's readiness, each kind is asked with the
        chosen language (the story so far with its page), questions are sent and their answers listed, and a
        characters result offers its Greek names to the Glossary."""
        print("-> 18. Testing the 'More about the book' insights...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        index = Path("frontend/index.html").read_text(encoding="utf-8")
        for el_id in ("ins-more-card", "ins-more-lang", "ins-more-characters", "ins-more-chapter_summaries",
                      "ins-chapter-select", "ins-more-chapter",
                      "ins-more-blurb", "ins-more-quotes", "ins-more-study_guide", "ins-more-timeline", "ins-more-recap",
                      "ins-recap-until", "ins-ask-input", "ins-ask-btn", "ins-answers", "ins-glossary-btn"):
            self.assertIn(f'id="{el_id}"', index)
        self.assertIn('id="ins-answers" class="ins-answers"', index)
        # Basic Mode: the summary, the synopsis and the question box; the other kinds, with their choices, Advanced
        self.assertIn('class="card animate-in mode-advanced-only" id="ins-more-card"', index)
        ask_card = index.split('id="ins-ask-card"', 1)[1].split('<!-- Progress -->', 1)[0]
        self.assertNotIn("mode-", index.split('id="ins-ask-card"', 1)[0].rsplit("<div", 1)[1], "asked in both modes")
        for el_id in ("ins-ask-input", "ins-ask-btn", "ins-answers"):
            self.assertIn(f'id="{el_id}"', ask_card)
        more_card = index.split('id="ins-more-card"', 1)[1].split('id="ins-ask-card"', 1)[0]
        self.assertNotIn("ins-ask-input", more_card)
        basic_card = index.split('id="ins-basic-card"', 1)[1].split("<!-- Advanced Mode -->", 1)[0]
        self.assertIn("onclick=\"setAppMode('advanced')\"", basic_card, "Basic says where the rest is")
        self.assertIn('id="ins-more-chapter" onclick="toggleChapterInsight()" aria-pressed="false"', index)
        self.assertIn('onclick="closeInsightResult()"', index, "every result can be closed")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
const scrolled = [];
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', href: '', dataset: {},
    scrollIntoView() { scrolled.push(id); },
    style: { display: '' }, attrs: {}, min: '', max: '', setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    removeAttribute() {}, appendChild() {}, click() {}, remove() {}, children: [],
    replaceChildren(...nodes) { this.children = []; this.textContent = ''; this.append(...nodes); },
    append(...nodes) { this.children.push(...nodes); this.textContent += nodes.map((n) => n.data ?? n.textContent).join(''); },
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const calls = [];
const responses = {};
const ctx = vm.createContext({ console, setTimeout: (fn) => { Promise.resolve().then(fn); return 1; }, clearTimeout() {},
  setInterval: () => 1, clearInterval() {}, EventSource: class { close() {} }, FormData: class { append() {} },
  Notification: undefined, Audio: class { play() { return Promise.resolve(); } }, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, navigator: {},
  fetch: async (url, opts) => { calls.push({ url, opts });
    const r = Object.entries(responses).sort((a, b) => b[0].length - a[0].length).find(([k]) => url.includes(k));
    return { ok: true, status: 200, json: async () => (r ? r[1] : {}) }; },
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, createTextNode: (data) => ({ data }),
    body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
vm.runInContext(fs.readFileSync('frontend/insights.js', 'utf8'), ctx);
ctx.toast = () => {};
vm.runInContext("currentAppMode = 'advanced'", ctx);  // the "More about the book" card and its language list
(async () => {
  // readiness
  vm.runInContext("insState.jobId = 'B1'; insState.analysis = { has_api_key: true, can_summary: true, can_synopsis: true, chapters: [] };", ctx);
  ctx.updateInsightsButtons();
  for (const t of ['characters', 'chapter_summaries', 'blurb', 'quotes', 'study_guide', 'timeline', 'recap']) {
    assert.strictEqual(getEl(`ins-more-${t}`).disabled, false, t);
  }
  assert.strictEqual(getEl('ins-more-chapter').disabled, true, 'no chapters found yet: nothing to choose');

  // one chapter: the list as "Chapter by chapter" finds it, and the chosen one is asked
  const chapters = [{ n: 1, title: 'Prologue', first: 6, last: 10, piece: null },
    { n: 2, title: 'Theseus', first: 11, last: 36, piece: [1, 4] }, { n: 3, title: null, first: 37, last: 37, piece: null }];
  vm.runInContext(`insState.analysis = { has_api_key: true, can_summary: true, can_synopsis: true, chapters: ${JSON.stringify(chapters)} };`, ctx);
  ctx.setupChapterSelect(vm.runInContext('insState.analysis', ctx));
  ctx.updateInsightsButtons();
  assert.strictEqual(getEl('ins-more-chapter').disabled, false);
  const opts = getEl('ins-chapter-select').innerHTML;
  assert.ok(opts.includes('<option value="2">2. Theseus (1/4) (11–36)</option>'), opts);
  assert.ok(opts.includes('<option value="3">3. #3 (37)</option>'), opts);
  responses['/insights/generate'] = { task_id: 'C1' };
  responses['/insights/tasks/C1'] = { status: 'done', progress: 100,
    result: { insight_type: 'chapter', chapter: 2, language: 'greek', label: 'Κεφάλαιο 2: Θησέας (1/4)', title: 'Book', text: '## 2. Θησέας (1/4)\nΚείμενο.', word_count: 1 } };
  getEl('ins-chapter-select').value = '2';
  await ctx.runExtraInsight('chapter');
  const chosen = JSON.parse(calls.filter((c) => c.url.endsWith('/insights/generate')).pop().opts.body);
  assert.deepStrictEqual([chosen.insight_type, chosen.chapter], ['chapter', 2]);
  // the result sits below the card: the page goes to it (on a phone the button seemed to do nothing)
  assert.strictEqual(getEl('ins-result-card').style.display, '');
  assert.ok(scrolled.includes('ins-progress-card') && scrolled.includes('ins-result-card'), scrolled.join());
  // "In detail" is a switch: pressed again, the account is hidden with no request; once more, shown again
  assert.strictEqual(getEl('ins-more-chapter').attrs['aria-pressed'], 'true', 'shown: the switch is on');
  const generateCalls = () => calls.filter((c) => c.url.endsWith('/insights/generate')).length;
  const beforeToggle = generateCalls();
  await ctx.toggleChapterInsight();
  assert.strictEqual(generateCalls(), beforeToggle, 'hiding asks for nothing');
  assert.strictEqual(getEl('ins-result-card').style.display, 'none');
  assert.strictEqual(getEl('ins-more-chapter').attrs['aria-pressed'], 'false');
  await ctx.toggleChapterInsight();
  assert.strictEqual(getEl('ins-result-card').style.display, '', 'pressed once more: shown again');
  assert.strictEqual(getEl('ins-more-chapter').attrs['aria-pressed'], 'true');
  getEl('ins-chapter-select').value = '3';
  ctx.updateChapterButton();
  assert.strictEqual(getEl('ins-more-chapter').attrs['aria-pressed'], 'false', 'another chapter chosen: off');
  await ctx.toggleChapterInsight();
  assert.strictEqual(JSON.parse(calls.filter((c) => c.url.endsWith('/insights/generate')).pop().opts.body).chapter, 3,
    'another chapter is asked for, not hidden');
  getEl('ins-chapter-select').value = '2';
  getEl('ins-more-lang').value = 'english';
  ctx.updateChapterButton();
  assert.strictEqual(getEl('ins-more-chapter').attrs['aria-pressed'], 'false', 'another language chosen: off');
  getEl('ins-more-lang').value = '';
  ctx.closeInsightResult();
  assert.strictEqual(getEl('ins-result-card').style.display, 'none', 'the ✕ closes any result');
  getEl('ins-chapter-select').value = '';
  const generated = () => calls.filter((c) => c.url.endsWith('/insights/generate')).length;
  const sent = generated();
  scrolled.length = 0;
  await ctx.runExtraInsight('chapter');
  assert.strictEqual(generated(), sent, 'no request without a chapter');
  assert.ok(scrolled.includes('ins-error'), 'the page goes to the message too');
  // a rejected text says which check it failed: each reason its own sentence, so the English screen knows it
  responses['/insights/generate'] = { task_id: 'R1' };
  responses['/insights/tasks/R1'] = { status: 'error', progress: 90, error: { code: 'ai_output_rejected',
    message: 'Το AI παρήγαγε κείμενο που δεν πέρασε τον έλεγχο ποιότητας.',
    reasons: ['Αριθμοί που δεν υπάρχουν στο βιβλίο: 200, 400.', 'Το κείμενο βγήκε πολύ σύντομο.'] } };
  await ctx.runExtraInsight('blurb');
  const errBox = getEl('ins-error');
  const nodes = (n) => [n, ...(n.children || []).flatMap(nodes)];
  const said = nodes(errBox).filter((n) => !(n.children || []).length).map((n) => n.data ?? n.textContent)
    .filter((t) => t && t.trim());
  assert.deepStrictEqual(said, ['❌ ', 'Το AI παρήγαγε κείμενο που δεν πέρασε τον έλεγχο ποιότητας.', 'Αιτία:',
    'Αριθμοί που δεν υπάρχουν στο βιβλίο: 200, 400.', 'Το κείμενο βγήκε πολύ σύντομο.'], JSON.stringify(said));
  assert.strictEqual(errBox.style.display, '');
  vm.runInContext("insState.analysis = { has_api_key: true, can_summary: true, can_synopsis: true };", ctx);
  assert.strictEqual(getEl('ins-ask-btn').disabled, false);
  vm.runInContext("insState.analysis = { has_api_key: false, can_summary: true };", ctx);
  ctx.updateInsightsButtons();
  assert.strictEqual(getEl('ins-more-quotes').disabled, true, 'no key, no request');

  // the story so far: its unit and range
  ctx.setupRecapInput({ unit: 'chapter', first_page: 2, last_page: 40 });
  assert.strictEqual(getEl('ins-recap-unit').textContent, 'κεφάλαιο');
  assert.deepStrictEqual([getEl('ins-recap-until').min, getEl('ins-recap-until').max, getEl('ins-recap-until').value], ['2', '40', '2']);

  // a kind is asked with the chosen language; the story so far with its page
  responses['/insights/generate'] = { task_id: 'T1' };
  responses['/insights/tasks/T1'] = { status: 'done', progress: 100,
    result: { insight_type: 'characters', language: 'greek', source_language: 'english', label: 'Πρόσωπα & όροι',
      title: 'Book', text: '## Πρόσωπα\n- **Ελένη**', word_count: 2, data: { people: [{ name: 'Elena' }], terms: [] } } };
  getEl('ins-more-lang').value = 'greek';
  await ctx.runExtraInsight('characters');
  const body = JSON.parse(calls.filter((c) => c.url.endsWith('/insights/generate')).pop().opts.body);
  assert.deepStrictEqual([body.insight_type, body.language, body.until], ['characters', 'greek', undefined]);
  assert.strictEqual(getEl('ins-result-card').style.display, '');
  assert.strictEqual(getEl('ins-glossary-btn').style.display, '', 'Greek names of an English book go to the Glossary');
  getEl('ins-recap-until').value = '12';
  await ctx.runExtraInsight('recap');
  assert.strictEqual(JSON.parse(calls.filter((c) => c.url.endsWith('/insights/generate')).pop().opts.body).until, 12);
  getEl('ins-recap-until').value = '';
  const before = calls.length;
  await ctx.runExtraInsight('recap');
  assert.strictEqual(calls.length, before, 'no request without a page');
  assert.ok(getEl('ins-error').textContent.includes('σελίδα'));

  // the Glossary button: only for a Greek characters list of a non-Greek book
  ctx.renderInsightResult({ insight_type: 'blurb', language: 'greek', text: 'Κείμενο.', word_count: 1 });
  assert.strictEqual(getEl('ins-glossary-btn').style.display, 'none');
  responses['/insights/glossary'] = { added: 3 };
  ctx.renderInsightResult({ insight_type: 'characters', language: 'greek', source_language: 'english', text: 'x', word_count: 1,
    data: { people: [{ name: 'Elena' }] } });
  await ctx.addInsightNamesToGlossary();
  assert.deepStrictEqual(JSON.parse(calls.filter((c) => c.url.endsWith('/insights/glossary')).pop().opts.body),
    { job_id: 'B1', language: 'greek' });

  // questions
  responses['/insights/ask'] = { task_id: 'Q1' };
  responses['/insights/tasks/Q1'] = { status: 'done', progress: 100, result: {} };
  responses['/insights/B1/questions'] = { questions: [{ question: 'Who <keeps> it?', answer: 'Η **Ελένη** (σ. 1).' }] };
  getEl('ins-ask-input').value = 'Who keeps it?';
  vm.runInContext("insState.analysis = { has_api_key: true, can_summary: true };", ctx);
  await ctx.askBook();
  const asked = JSON.parse(calls.filter((c) => c.url.endsWith('/insights/ask')).pop().opts.body);
  assert.deepStrictEqual([asked.question, asked.language], ['Who keeps it?', 'greek']);
  assert.strictEqual(getEl('ins-ask-input').value, '', 'the box empties after a question');
  assert.ok(getEl('ins-answers').innerHTML.includes('Who &lt;keeps&gt; it?'), 'questions are escaped');
  assert.ok(getEl('ins-answers').innerHTML.includes('<strong>Ελένη</strong>'));
  // Basic Mode has no language list (its card is Advanced only): the answer is in the book's or question's language
  vm.runInContext("currentAppMode = 'basic'", ctx);
  getEl('ins-ask-input').value = 'Who keeps it?';
  await ctx.askBook();
  assert.strictEqual(JSON.parse(calls.filter((c) => c.url.endsWith('/insights/ask')).pop().opts.body).language, 'auto',
    'Basic Mode: the hidden list is not used');
  vm.runInContext("currentAppMode = 'advanced'", ctx);
  getEl('ins-ask-input').value = '?';
  const n = calls.length;
  await ctx.askBook();
  assert.strictEqual(calls.length, n, 'no request for an empty question');

  // deleting: one question by its text, or all of them after a confirmation
  responses['/insights/B1/questions'] = { questions: [{ question: 'Q one & two', answer: 'A.' }, { question: 'Q2', answer: 'B.' }] };
  await ctx.loadInsightQuestions('B1');
  const listed = getEl('ins-answers').innerHTML;
  assert.ok(listed.includes('deleteInsightQuestion(0)') && listed.includes('deleteInsightQuestion(1)'), listed);
  assert.ok(listed.includes('deleteAllInsightQuestions()'), 'two answers or more: "delete all" too');
  assert.ok(listed.includes('class="ins-q" translate="no"') && listed.includes('class="ins-a" translate="no"'),
    "the book's words stay as they are; the buttons follow the interface language");
  responses['/insights/B1/questions?'] = { deleted: 1, questions: [{ question: 'Q2', answer: 'B.' }] };
  await ctx.deleteInsightQuestion(0);
  const one = calls[calls.length - 1];
  assert.strictEqual(one.opts.method, 'DELETE');
  assert.ok(one.url.endsWith('/insights/B1/questions?question=Q%20one%20%26%20two'), one.url);
  assert.ok(getEl('ins-answers').innerHTML.includes('Q2') && !getEl('ins-answers').innerHTML.includes('Q one'));
  assert.ok(!getEl('ins-answers').innerHTML.includes('deleteAllInsightQuestions'), 'one answer left: only its own button');
  const asks = [];
  ctx.window.confirm = (msg) => { asks.push(msg); return false; };
  const k = calls.length;
  await ctx.deleteAllInsightQuestions();
  assert.strictEqual(calls.length, k, 'nothing deleted when the confirmation is declined');
  ctx.window.confirm = () => true;
  responses['/insights/B1/questions?'] = { deleted: 1, questions: [] };
  await ctx.deleteAllInsightQuestions();
  assert.ok(calls[calls.length - 1].url.endsWith('/insights/B1/questions?all=true'));
  assert.strictEqual(getEl('ins-answers').innerHTML, '', 'no answers left');
  assert.strictEqual(asks.length, 1);
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   More about the book (insights): OK")

    def test_19_files_in_the_iphone_home_screen_app(self):
        """A download (a Book Insights export, a translation, a History link) never replaces the app with the file on
        an iPhone or iPad: the app fetches it and opens the Share sheet. Elsewhere files download as before."""
        print("-> 19. Testing downloads in the iPhone Home Screen app...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        app_js = Path("frontend/app.js").read_text(encoding="utf-8")
        self.assertNotIn("window.location.href = targetUrl", app_js, "downloads go through saveFile")
        self.assertIn("saveFile(", Path("frontend/insights.js").read_text(encoding="utf-8"))
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
const appended = [];
function makeEl(id) {
  return { id, value: '', textContent: '', innerHTML: '', disabled: false, href: '', download: '', dataset: {}, style: { display: '' },
    clicked: 0, setAttribute() {}, getAttribute() {}, removeAttribute() {}, appendChild() {}, click() { this.clicked += 1; },
    remove() { this.removed = true; }, classList: { add() {}, remove() {}, contains: () => false, toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const calls = [];
const listeners = [];
const ctx = vm.createContext({ console, setTimeout: (fn) => { Promise.resolve().then(fn); return 1; }, clearTimeout() {},
  setInterval: () => 1, clearInterval() {}, EventSource: class { close() {} }, FormData: class { append() {} },
  Audio: class {}, URLSearchParams, localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  File: class { constructor(parts, name, opts) { this.name = name; this.type = opts.type; this.size = parts[0].size; } },
  navigator: { userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' },
  fetch: async (url, opts) => { calls.push({ url, opts });
    if (url.endsWith('/insights/export')) return { ok: true, status: 200,
      json: async () => ({ file_name: 'Book_blurb_greek.pdf', url: '/api/insights/J1/files/Book_blurb_greek.pdf' }) };
    return { ok: true, status: 200, headers: { get: (h) => (/disposition/i.test(h) ? 'attachment; filename="Book_blurb_greek.pdf"' : null) },
      json: async () => ({}), blob: async () => ({ size: 42, type: 'application/pdf' }) }; },
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl,
    querySelector: () => null, hidden: false, querySelectorAll: () => [], addEventListener: (t, fn) => listeners.push([t, fn]),
    createElement: makeEl, body: { appendChild: (el) => appended.push(el) } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
vm.runInContext(fs.readFileSync('frontend/insights.js', 'utf8'), ctx);
ctx.toast = () => {};
const flush = () => new Promise((r) => setImmediate(r));
const clickLink = (href, attrs = {}) => {
  const link = { href: `http://127.0.0.1:8000${href}`, getAttribute: (k) => (k === 'href' ? href : attrs[k] || null),
    hasAttribute: (k) => k in attrs };
  let prevented = false;
  for (const [t, fn] of listeners) if (t === 'click') fn({ target: { closest: () => link }, preventDefault: () => { prevented = true; } });
  return prevented;
};
(async () => {
  vm.runInContext("insState.jobId = 'J1'; insState.record = { insight_type: 'blurb', language: 'greek' };", ctx);
  // a computer: the file downloads, nothing is fetched by the app
  await ctx.exportInsight('pdf');
  const a = appended.pop();
  assert.ok(a && a.href.endsWith('/api/insights/J1/files/Book_blurb_greek.pdf') && a.clicked === 1);
  assert.strictEqual(a.download, 'Book_blurb_greek.pdf');
  vm.runInContext("state.tr.jobId = 'T9'; state.tr.status = 'done';", ctx);
  await ctx.downloadOutput('tr', 'pdf');
  assert.ok(ctx.window.location.href.includes('/download/T9?format=pdf'), ctx.window.location.href);
  assert.strictEqual(clickLink('/api/download/T9?format=pdf'), false, 'links are left alone');
  assert.strictEqual(calls.filter((c) => c.url.includes('/files/') || c.url.includes('/download/')).length, 0);

  // the iPhone Home Screen app: the Share sheet, and the app keeps its page
  const shared = [];
  let refuse = null;
  ctx.navigator = { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X)', standalone: true,
    canShare: () => true, share: async (d) => { if (refuse) { const e = new Error(refuse); e.name = refuse; refuse = null; throw e; } shared.push(d); } };
  ctx.window.location.href = 'http://127.0.0.1:8000/';
  await ctx.exportInsight('pdf'); await flush();
  assert.strictEqual(shared.length, 1);
  assert.strictEqual(shared[0].files[0].name, 'Book_blurb_greek.pdf');
  assert.strictEqual(shared[0].files[0].type, 'application/pdf');
  assert.strictEqual(ctx.window.location.href, 'http://127.0.0.1:8000/', 'the app stays on its page');
  const fetched = calls.filter((c) => c.url.endsWith('/api/insights/J1/files/Book_blurb_greek.pdf'));
  assert.ok(fetched.length === 1 && fetched[0].opts.credentials === 'same-origin', 'fetched by the app, with its sign-in');
  // the tap expired while the file was made: one more tap shares it
  refuse = 'NotAllowedError';
  await ctx.downloadOutput('tr', 'docx'); await flush();
  assert.strictEqual(getEl('file-ready-bar').style.display, 'flex', 'the file-ready bar');
  assert.strictEqual(getEl('file-ready-name').textContent, 'Book_blurb_greek.pdf');
  await ctx.shareReadyFile();
  assert.strictEqual(shared.length, 2);
  assert.strictEqual(getEl('file-ready-bar').style.display, 'none');
  // closed by the user: nothing more
  refuse = 'AbortError';
  ctx.downloadBilingual(); await flush();
  assert.strictEqual(getEl('file-ready-bar').style.display, 'none');
  // plain links (History, the MP3) are caught; buttons with their own onclick and other links are not
  assert.strictEqual(clickLink('/api/download/T9?format=epub&layout=standard'), true);
  await flush();
  assert.strictEqual(calls.filter((c) => c.url.includes('/api/download/T9?format=epub')).length, 1);
  assert.strictEqual(clickLink('/api/insights/J1/files/a.mp3', { download: '' }), true);
  assert.strictEqual(clickLink('/api/download/T9?format=pdf', { onclick: "downloadOutput('tr')" }), false);
  assert.strictEqual(clickLink('/reader.html'), false);
  // every iPhone and iPad (live finding: whether a page runs as the Home Screen app is not reliably told)
  ctx.navigator = { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X)', canShare: () => true, share: async () => {} };
  assert.strictEqual(ctx.filesTrapTheApp(), true, 'Safari, or a Home Screen app not telling it is one');
  ctx.navigator = { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', platform: 'MacIntel', maxTouchPoints: 5 };
  assert.strictEqual(ctx.filesTrapTheApp(), true, 'an iPad that says it is a Mac');
  ctx.navigator = { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', platform: 'MacIntel', maxTouchPoints: 0 };
  assert.strictEqual(ctx.filesTrapTheApp(), false, 'a Mac');
  ctx.navigator = { userAgent: 'Mozilla/5.0 (Linux; Android 15; Pixel 9)', platform: 'Linux armv8l', maxTouchPoints: 5 };
  assert.strictEqual(ctx.filesTrapTheApp(), false, 'Android downloads as before');
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Downloads in the iPhone Home Screen app: OK")

    def test_20_the_reader_closes_on_a_phone(self):
        """Live finding (iPhone): the reader was 90vh tall, taller than the visible screen there, and its ✕ came last
        after the wrapped controls: the top row was out of sight and the reader could not be closed. On a phone it
        fills the visible screen, ✕ on the first line next to the title; nowhere taller than the visible screen."""
        print("-> 20. Testing that the reader can be closed on a phone...")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        header = html.split('<div class="reader-header">', 1)[1].split('<div class="reader-body', 1)[0]
        controls = header.split('<div class="reader-controls">', 1)[1].split("<!-- Its own place", 1)[0]
        self.assertNotIn("closeReaderModal()", controls, "✕ is not one of the controls that wrap")
        self.assertRegex(header, r'class="btn-sm btn-icon reader-close" onclick="closeReaderModal\(\)"')
        self.assertIn("height: 90dvh !important;", css, "the visible screen, not iOS's taller vh")
        phone = css.split("/* Phones: the reader fills the visible screen", 1)[1].split("\n}\n", 1)[0]
        for rule in ("#reader-modal { padding: 0;", "height: 100dvh !important;", "env(safe-area-inset-top",
                     ".reader-close { order: 1; min-width: 44px; min-height: 44px;", "order: 2;", "overflow-x: auto;"):
            self.assertIn(rule, phone, rule)
        self.assertIn(".reader-close { order: 3; flex: none; }", css, "on a computer it stays at the end")
        print("   The reader closes on a phone: OK")

    def test_21_history_opens_in_the_tab_in_view(self):
        """Live finding: a translated book narrated later is an "audiobook" job, and a History click on the
        Translation tab opened it in the Audiobook tab. A History click loads into the tab in view; there a job shows
        as done only with something of that tab (its translation, its audiobook). Smart Resume keeps the job's mode."""
        print("-> 21. Testing that History opens a book in the tab in view...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
let activeTab = 'tab-translate';
function makeEl(id) {
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, dataset: {}, style: { display: '' },
    setAttribute() {}, getAttribute() {}, removeAttribute() {}, appendChild() {}, click() {}, remove() {},
    classList: { add() {}, remove() {}, contains: (c) => c === 'active' && id === activeTab, toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
let status = {};
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, Audio: class {}, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, navigator: {},
  fetch: async (url) => ({ ok: true, status: 200, json: async () => (url.includes('/status/') ? status : {}) }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
const calls = [];
for (const name of ['switchTab', 'stopJobTracking', 'setLangs', 'setGraphicNovelLock', 'selectLayout', 'showScanChoice',
  'updateSampleRow', 'selectFormat', 'onQuotaBehaviorChange', 'onMaxQualityToggle', 'resetProgress',
  'setActionButtonsEnabled', 'showResult', 'setStatusBadge', 'checkCoverImage', 'scheduleTranslationEstimate', 'toast',
  'restoreAudiobookOptions', 'restrictAudiobookLanguage', 'updateVoices', 'connectSSE', 'updateProgress']) {
  ctx[name] = (...args) => { calls.push([name, ...args]); };
}
const narrated = (extra) => ({ job_id: 'J1', file_name: 'Blindsight.pdf', file_type: 'pdf', status: 'done', mode: 'audiobook',
  has_output: true, output_format: 'mp3', layout_mode: 'literature', source_lang: 'english', target_lang: 'greek', ...extra });
(async () => {
  // a translation narrated later, clicked on the Translation tab: opens there, done, its format not MP3
  status = narrated({ has_translation: true });
  await ctx.openHistoryJob('J1', 'audiobook', 'Blindsight.pdf');
  assert.deepStrictEqual(calls.filter((c) => c[0] === 'switchTab').pop(), ['switchTab', 'translate']);
  assert.strictEqual(vm.runInContext('state.tr.jobId', ctx), 'J1');
  assert.strictEqual(vm.runInContext('state.tr.status', ctx), 'done');
  assert.ok(calls.some((c) => c[0] === 'showResult' && c[1] === 'tr'));
  assert.notStrictEqual(getEl('tr-output-format').value, 'mp3', 'an audiobook is not the translation format');
  // a book only narrated, clicked on the Translation tab: ready to translate, not done
  calls.length = 0;
  status = narrated({ has_translation: false });
  await ctx.openHistoryJob('J1', 'audiobook', 'Blindsight.pdf');
  assert.deepStrictEqual(calls.filter((c) => c[0] === 'switchTab').pop(), ['switchTab', 'translate']);
  assert.ok(!calls.some((c) => c[0] === 'showResult'), 'nothing translated to show');
  assert.strictEqual(vm.runInContext('state.tr.status', ctx), 'idle');
  // on the Audiobook tab the same job opens there, with its audiobook
  calls.length = 0;
  activeTab = 'tab-audiobook';
  await ctx.openHistoryJob('J1', 'audiobook', 'Blindsight.pdf');
  assert.deepStrictEqual(calls.filter((c) => c[0] === 'switchTab').pop(), ['switchTab', 'audiobook']);
  assert.ok(calls.some((c) => c[0] === 'showResult' && c[1] === 'ab'));
  // Smart Resume (no tab): the job's mode decides, as before
  calls.length = 0;
  activeTab = 'tab-translate';
  status = narrated({ status: 'error', has_translation: true });
  await ctx.loadHistoryJob('J1', 'audiobook');
  assert.deepStrictEqual(calls.filter((c) => c[0] === 'switchTab').pop(), ['switchTab', 'audiobook']);
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   History opens a book in the tab in view: OK")

    def test_22_the_top_buttons_in_one_row(self):
        """User's report: with accounts on, the account's buttons and the language / refresh / theme buttons sat in two
        rows (two separate bars). They share one bar in the page's flow, which wraps above the title on a phone."""
        print("-> 22. Testing the top-right buttons in one bar...")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        start = html.index('<div class="top-bar">')
        bar = html[start:html.index("<!-- ── Hero ── -->", start)]
        for ident in ('id="auth-bar"', 'id="auth-account-btn"', 'id="auth-users-btn"', 'id="auth-logout-btn"',
                      'data-ui-lang="el"', 'id="refresh-page-btn"', 'id="theme-toggle-btn"'):
            self.assertEqual(html.count(ident), 1, ident)
            self.assertIn(ident, bar, f"{ident} in the one bar")
        hero = html[html.index('<header class="hero'):]
        self.assertNotIn("position:absolute; top:1.2rem", hero[:600], "no second, floating bar in the title")
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.auth-bar \{ display: contents; \}", "its buttons join the bar's row")
        self.assertRegex(css, r"\.top-bar \{[^}]*flex-wrap: wrap;", "wraps on a phone instead of overflowing")
        print("   Top-right buttons in one bar: OK")

    def test_23_the_queue_counter_stays_in_its_card(self):
        """User's report: on a phone the purple counter of the upload card ("2 / 2 ολοκληρώθηκαν (μέγ. 20)") ran out of
        the card, as the card's title could not wrap. The title wraps now: the counter takes a line of its own, never
        wider than the card (checked in Chrome at 390, 360, 320 and 1280 px, Greek and English)."""
        print("-> 23. Testing the queue counter on a phone...")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        counter = re.search(r'<span id="tr-queue-counter"[^>]*>', html).group(0)
        self.assertIn('class="queue-counter"', counter)
        self.assertNotIn("margin-left", counter, "no fixed gap that pushes it out of a narrow card")
        title = html[html.index('id="tr-upload-card"'):html.index('id="tr-upload-zone"')]
        self.assertIn('id="tr-queue-counter"', title, "still in the card's title")
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"#tr-upload-card \.card-title \{[^}]*flex-wrap: wrap;")
        self.assertRegex(css, r"\.queue-counter \{[^}]*max-width: 100%;")
        print("   The queue counter on a phone: OK")

    def test_24_session_history_hide_show_and_pages(self):
        """User's request: Session History shown by default with a button to hide it and one to show it again (the
        choice kept in the browser), and its jobs in pages of 10, the newest first."""
        print("-> 24. Testing Session History: hide / show and pages of 10...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        section = html[html.index('id="history-section"'):html.index("<!-- ── App Footer ── -->")]
        self.assertIn('id="history-toggle-btn" onclick="toggleHistory()" aria-controls="history-grid" '
                      'aria-expanded="true">🙈 Απόκρυψη ιστορικού</button>', section, "shown at first: the button hides it")
        self.assertIn('<nav class="history-pager" id="history-pager"', section)
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        for rule in ("#history-section.history-collapsed #history-grid", "#history-section.history-collapsed #history-pager",
                     "#history-section.history-collapsed #clear-history-btn { display: none !important; }"):
            self.assertIn(rule, css)
        self.assertIn("resetHistoryPage()", Path("frontend/auth.js").read_text(encoding="utf-8"),
                      "an administrator's filter starts again from the newest")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', href: '', dataset: {},
    style: { display: '' }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    removeAttribute() {}, appendChild() {}, click() {}, remove() {}, children: [], scrollIntoView() {},
    getBoundingClientRect: () => ({ top: 10 }), append() {}, replaceChildren() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
function page(store) {
  const els = new Map();
  const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
  const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
    EventSource: class { close() {} }, FormData: class { append() {} }, Notification: undefined, URLSearchParams,
    Audio: class { play() { return Promise.resolve(); } }, navigator: {},
    localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); },
      removeItem: (k) => { delete store[k]; } },
    fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
    window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
    document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
      querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, createTextNode: (data) => ({ data }),
      body: { appendChild() {} } } });
  vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
  ctx.toast = () => {};
  return { ctx, getEl };
}
const store = {};
const { ctx, getEl } = page(store);
const jobs = (n) => Array.from({ length: n }, (_, i) => ({ job_id: `job-${i + 1}`, file_name: `Book ${i + 1}.pdf`,
  status: 'done', mode: 'translate', progress: 100 }));
const ids = () => [...getEl('history-grid').innerHTML.matchAll(/class="history-item" data-job-id="(job-\d+)"/g)].map((m) => m[1]);
const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => `job-${a + i}`);
const pager = () => getEl('history-pager');

// shown by default, with the button that hides it
ctx.renderHistory(jobs(25));
assert.ok(!getEl('history-section').classList.contains('history-collapsed'));
assert.strictEqual(getEl('history-toggle-btn').textContent, '🙈 Απόκρυψη ιστορικού');
assert.strictEqual(getEl('history-toggle-btn').attrs['aria-expanded'], 'true');
// pages of 10, the newest first
assert.deepStrictEqual(ids(), range(1, 10));
assert.strictEqual(pager().hidden, false);
assert.ok(pager().innerHTML.includes('Σελίδα 1 από 3 · 25 εργασίες'), pager().innerHTML);
assert.ok(pager().innerHTML.includes('onclick="goHistoryPage(-1)" disabled'), 'no page before the first');
assert.ok(!pager().innerHTML.includes('onclick="goHistoryPage(1)" disabled'));
ctx.goHistoryPage(1);
assert.deepStrictEqual(ids(), range(11, 20));
assert.ok(pager().innerHTML.includes('Σελίδα 2 από 3 · 25 εργασίες'));
assert.ok(!pager().innerHTML.includes('disabled'), 'both ways open in the middle');
ctx.goHistoryPage(1);
assert.deepStrictEqual(ids(), range(21, 25));
assert.ok(pager().innerHTML.includes('onclick="goHistoryPage(1)" disabled'), 'no page after the last');
ctx.goHistoryPage(1);
assert.deepStrictEqual(ids(), range(21, 25), 'never past the last page');
// a refresh keeps the page; fewer jobs: the last page there is
ctx.renderHistory(jobs(25));
assert.deepStrictEqual(ids(), range(21, 25));
ctx.renderHistory(jobs(12));
assert.deepStrictEqual(ids(), range(11, 12));
assert.ok(pager().innerHTML.includes('Σελίδα 2 από 2 · 12 εργασίες'));
ctx.goHistoryPage(-1);
assert.deepStrictEqual(ids(), range(1, 10));
ctx.goHistoryPage(-1);
assert.deepStrictEqual(ids(), range(1, 10), 'never before the first page');
// ten jobs or fewer: one page, no page buttons
ctx.renderHistory(jobs(10));
assert.deepStrictEqual(ids(), range(1, 10));
assert.strictEqual(pager().hidden, true);
assert.strictEqual(pager().innerHTML, '');
ctx.renderHistory([]);
assert.ok(getEl('history-grid').innerHTML.includes('No jobs yet'));
assert.strictEqual(pager().hidden, true);
// another administrator's filter: from the newest again
ctx.renderHistory(jobs(25));
ctx.goHistoryPage(1);
ctx.resetHistoryPage();
ctx.renderHistory(jobs(25));
assert.deepStrictEqual(ids(), range(1, 10));
// hidden: the list, its pages and Clear All go, the button shows it again; kept in this browser
ctx.toggleHistory();
assert.ok(getEl('history-section').classList.contains('history-collapsed'));
assert.strictEqual(getEl('history-toggle-btn').textContent, '👁️ Εμφάνιση ιστορικού');
assert.strictEqual(getEl('history-toggle-btn').attrs['aria-expanded'], 'false');
assert.strictEqual(store.bookapp_history_hidden, '1');
ctx.renderHistory(jobs(25));
assert.ok(getEl('history-section').classList.contains('history-collapsed'), 'a refresh does not show it again');
const again = page({ bookapp_history_hidden: '1' });
again.ctx.applyHistoryVisibility();
assert.ok(again.getEl('history-section').classList.contains('history-collapsed'), 'still hidden after a reload');
assert.strictEqual(again.getEl('history-toggle-btn').textContent, '👁️ Εμφάνιση ιστορικού');
ctx.toggleHistory();
assert.ok(!getEl('history-section').classList.contains('history-collapsed'));
assert.strictEqual(getEl('history-toggle-btn').textContent, '🙈 Απόκρυψη ιστορικού');
assert.ok(!('bookapp_history_hidden' in store), 'shown again: the default');
// in English
const i18n = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
  localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
  document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
  window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18n);
const en = (t) => i18n.I18N.text(t, 'en');
assert.strictEqual(en('🙈 Απόκρυψη ιστορικού'), '🙈 Hide session history');
assert.strictEqual(en('👁️ Εμφάνιση ιστορικού'), '👁️ Show session history');
assert.strictEqual(en('Σελίδα 2 από 3 · 25 εργασίες'), 'Page 2 of 3 · 25 jobs');
assert.strictEqual(en('‹ Προηγούμενη'), '‹ Previous');
assert.strictEqual(en('Επόμενη ›'), 'Next ›');
assert.strictEqual(en('Επόμενη σελίδα'), 'Next page');
assert.strictEqual(en('Σελίδες ιστορικού'), 'Session History pages');
// the paired devices' list, the times the page writes the Greek way, and a file without an extension
assert.strictEqual(en('iPhone (αυτή η συσκευή) — τελευταία χρήση 4/12/2026, 10:30:00 π.μ.'),
  'iPhone (this device) — last used 4/12/2026, 10:30:00 AM');
assert.strictEqual(en('Kindle — τελευταία χρήση 4/12/2026, 9:05:00 μ.μ.'), 'Kindle — last used 4/12/2026, 9:05:00 PM');
assert.strictEqual(i18n.I18N.text('Kindle — τελευταία χρήση 4/12/2026, 9:05:00 μ.μ.', 'el'),
  'Kindle — τελευταία χρήση 4/12/2026, 9:05:00 μ.μ.');
assert.strictEqual(en('Ο τύπος αρχείου «χωρίς επέκταση» δεν υποστηρίζεται για Book Insights. Χρησιμοποιήστε PDF, DOCX ή EPUB.'),
  'The file type «no extension» is not supported for Book Insights. Use PDF, DOCX or EPUB.');
assert.strictEqual(en('📄 Φορτώθηκε «έγγραφο» στο Book Insights.'), '📄 «document» loaded into Book Insights.');
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   Session History: hide / show and pages of 10: OK")

    def test_25_the_tab_bar_on_a_phone(self):
        """User's report (an iPhone, the Library open): the tab bar's icons sat in uneven rows, the second one starting
        with an empty gap. Since the UI/UX pass (Dec 2026) the bar has two clear rows on every screen: the four tabs
        share the first, the tools (Glossary, Devices, Help, AI engine & keys) a smaller row of their own under a thin
        line, so the rows no longer break at random. A phone: the four tabs in a row, each its icon over its name (the
        icons alone did not say what they were); Glossary, Devices and Help in a row under them; 🔑 with its badge in a
        row of its own. The tab bar's own 🔄 is gone: the same Refresh is in the top bar. Checked in Chrome at 320, 390,
        768, 1024 and 1440 px, light and dark theme, Greek and English, with and without user accounts."""
        print("-> 25. Testing the tab bar on a phone...")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        glossary = re.search(r'<button[^>]*id="btn-glossary"[^>]*>', html).group(0)
        self.assertNotIn("margin-left", glossary, "no inline margin a phone's layout cannot undo")
        nav = html[html.index('<nav class="tab-nav"'):html.index("</nav>", html.index('<nav class="tab-nav"'))]
        self.assertEqual(nav.count('class="tab-btn'), 8, "four tabs, four tools")
        self.assertNotIn("refreshPageApp", nav, "one Refresh, in the top bar")
        self.assertIn('id="refresh-page-btn"', html)
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        self.assertIn(".tab-nav::after { content: \"\"; order: 1; flex-basis: 100%;", css, "the line between the rows")
        self.assertRegex(css, r"\.tab-btn\.tab-btn-tool \{\s*order: 2;", "the tools after the line")
        phone = css[css.index("/* ---- Responsive ---- */"):]
        phone = phone[:phone.index("\n}\n")]
        self.assertIn(".tab-nav > .tab-btn:not(.tab-btn-tool), .tab-nav .tab-btn.tab-btn-tool { flex: 1 1 calc(25% - 4px); "
                      "min-width: 0;", phone)
        self.assertIn("flex-direction: column;", phone, "a phone: the icon over the name")
        self.assertNotIn(".tab-btn span.tab-label { display: none; }", phone, "the names are shown on a phone")
        self.assertIn(".tab-nav .tab-btn.tab-btn-tool { flex-basis: calc(33.333% - 4px); }", phone)
        self.assertIn(".tab-nav #btn-settings { order: 3; flex-basis: 100%;", phone, "🔑 and its badge: a row of their own")
        print("   The tab bar on a phone: OK")

    def test_26_the_footer_in_each_language(self):
        """The footer says who made BookApp, with the help of AI tools, in the interface's language: the name links to
        its own Wikipedia page (Greek: Γεώργιος Κοτσιμπός, the Greek page; English: the English one), in a new tab."""
        print("-> 26. Testing the footer...")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        footer = html[html.index('<footer class="app-footer">'):html.index("</footer>")]
        import html as _html
        text = lambda m: _html.unescape(m.group(1)).replace(" ", " ")  # noqa: E731  (&nbsp;: "AI tools" on one line)
        el = text(re.search(r'<span class="ui-lang" lang="el" translate="no">(.*?)</span>', footer))
        en = text(re.search(r'<span class="ui-lang" lang="en" translate="no">(.*?)</span>', footer))
        from urllib.parse import unquote
        link = lambda part: re.search(r'<a [^>]*href="([^"]+)"[^>]*>([^<]+)</a>', part)  # noqa: E731
        self.assertEqual((unquote(link(el).group(1)), link(el).group(2)),
                         ("https://el.wikipedia.org/wiki/Γιώργος_Κοτσιμπός", "Γεώργιος Κοτσιμπός"))
        self.assertEqual((link(en).group(1), link(en).group(2)),
                         ("https://en.wikipedia.org/wiki/George_Kotsimpos", "George Kotsimpos"))
        for part in (el, en):
            a = re.search(r"<a [^>]*>", part).group(0)
            self.assertIn('target="_blank"', a, "a new browser tab")
            self.assertIn('rel="noopener noreferrer"', a)
        self.assertTrue(el.startswith("Δημιουργία: ") and el.endswith(", με τη βοήθεια εργαλείων AI"), el)
        self.assertTrue(en.startswith("Created by ") and en.endswith(" with the help of AI tools"), en)
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        self.assertIn('html[lang="en"] .ui-lang[lang="el"]', css)
        self.assertIn('html:not([lang="en"]) .ui-lang[lang="en"] { display: none; }', css, "one line at a time")
        print("   The footer: OK")

    def test_27_the_cancel_button_of_a_finished_job(self):
        """User's report (an iPhone): a finished translation (Ολοκληρώθηκε, 100%) still showed 🛑 Ακύρωση μετάφρασης,
        and pressing it stayed at "Cancelling..." for ever. A finished book reopened from Session History (or restored
        after a reload) kept the button of the earlier run; the server answered "done" (it keeps a finished job as it
        is) and the page took that as cancelled, waiting for a 'cancelled' that never came."""
        print("-> 27. Testing the cancel button of a finished job...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        app = Path("frontend/app.js").read_text(encoding="utf-8")
        done = app[app.index("} else if (data.has_output && data.status === 'done'"):]
        done = done[:done.index("} else {")]
        self.assertLess(done.index("resetProgress(prefix, true);"), done.index("setStatusBadge(prefix, 'done');"),
                        "a finished book's card starts from a reset (which hides the button)")
        for start in ("trCancelBtn.style.display = 'inline-flex';", "abCancelBtn.style.display = 'inline-flex';"):
            self.assertIn(start, app, "a job that starts can be cancelled")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', dataset: {},
    style: { display: '' }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    removeAttribute() {}, appendChild() {}, click() {}, remove() {}, children: [], scrollIntoView() {}, pause() {},
    getBoundingClientRect: () => ({ top: 10 }), append() {}, replaceChildren() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const els = new Map();
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const answers = {};
const toasts = [];
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, Notification: undefined, URLSearchParams,
  Audio: class { play() { return Promise.resolve(); } }, navigator: {},
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async (url) => { const k = Object.keys(answers).find((p) => url.includes(p));
    return { ok: true, status: 200, json: async () => (k ? answers[k] : {}) }; },
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, createTextNode: (data) => ({ data }),
    body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = (m) => toasts.push(m);
const btn = getEl('tr-cancel-btn');
(async () => {
  // a finished book redrawn (Session History, a reload): the reset it starts from hides the button
  btn.style.display = 'inline-flex'; btn.textContent = 'Cancelling...'; btn.disabled = true;
  ctx.resetProgress('tr', true);
  assert.deepStrictEqual([btn.style.display, btn.disabled, btn.innerHTML], ['none', false, '🛑 Cancel Translation']);
  // Cancel pressed on a finished job: the server says 'done', nothing was cancelled, the button goes
  vm.runInContext("state.tr.jobId = 'job-1';", ctx);
  btn.style.display = 'inline-flex';
  answers['/jobs/job-1/cancel'] = { job_id: 'job-1', status: 'done' };
  await ctx.cancelJob('tr');
  assert.deepStrictEqual([btn.style.display, btn.disabled, btn.innerHTML], ['none', false, '🛑 Cancel Translation'],
    'never left at "Cancelling..."');
  assert.deepStrictEqual(toasts.slice(-1), ['Η εργασία είχε ήδη ολοκληρωθεί: δεν ακυρώθηκε τίποτα.']);
  // a running job cancelled: its state at once (no live update needed), the button hidden and named again
  btn.style.display = 'inline-flex';
  answers['/jobs/job-1/cancel'] = { job_id: 'job-1', status: 'cancelled' };
  answers['/status/job-1'] = { job_id: 'job-1', status: 'cancelled', progress: 40, current_step: '🛑 Cancelled by user.' };
  await ctx.cancelJob('tr');
  assert.strictEqual(toasts.slice(-1)[0], 'Translation cancelled.');
  assert.deepStrictEqual([btn.style.display, btn.disabled, btn.innerHTML], ['none', false, '🛑 Cancel Translation']);
  assert.strictEqual(getEl('tr-progress-step').textContent, '🛑 Cancelled');
  // in Greek
  const i18n = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
    localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
    document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
    window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
  vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18n);
  assert.strictEqual(i18n.I18N.text('Cancelling...', 'el'), 'Ακύρωση…');
  for (const [en, el] of [['🛑 Cancelled', '🛑 Ακυρώθηκε'], ['✅ Complete', '✅ Ολοκληρώθηκε'], ['✓ Active', '✓ Ενεργό']]) {
    assert.strictEqual(i18n.I18N.text(en, 'el'), el, 'it stayed in English: ' + en);
  }
  assert.strictEqual(i18n.I18N.text('Η εργασία είχε ήδη ολοκληρωθεί: δεν ακυρώθηκε τίποτα.', 'en'),
    'The job had already finished: nothing was cancelled.');
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run([node_bin, "-"], input=harness, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   The cancel button: OK")


    def test_28_the_header_and_session_history_on_every_screen(self):
        """UI/UX pass (Dec 2026), checked in Chrome at 320, 390, 768, 1024 and 1440 px. On a phone the title, the
        badge and the long description filled the whole first screen and the top bar took two rows: now the top bar
        shows its icons only (the names stay as tooltips and for screen readers), the badge and the description stay
        on a wide screen, and the windows take nearly the whole screen. Session History said "Translate · done",
        "Uploaded · idle" and "⬇️ Ready" on the Greek page too: each label is now a phrase of its own, in the page's
        language; on a phone a book's name may take two lines and ⬇️ Ready goes under it."""
        print("-> 28. Testing the header and Session History on every screen...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        bar = html[html.index('<div class="top-bar">'):html.index("<!-- ── Hero ── -->")]
        for ident, name in (("btn-storage", "Χώρος στον δίσκο"), ("auth-users-btn", "Διαχείριση χρηστών"),
                            ("auth-logout-btn", "Αποσύνδεση")):
            button = re.search(r'<button[^>]*id="%s"[^>]*>(.*?)</button>' % ident, bar, re.S)
            self.assertIn(f'aria-label="{name}"', button.group(0), f"{ident}: named for screen readers")
            self.assertIn('class="top-label"', button.group(1), f"{ident}: its name hidden on a phone, not its icon")
        for ident in ("refresh-label", "theme-label"):
            self.assertRegex(bar, r'id="%s" class="top-label"' % ident)
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        phone = css[css.index("/* ---- Responsive ---- */"):]
        phone = phone[:phone.index("\n}\n")]
        for rule in (".top-bar .top-label { display: none; }", ".hero .hero-badge, .hero p { display: none; }",
                     ".history-ready { grid-column: 2; grid-row: 2; }", "-webkit-line-clamp: 2;"):
            self.assertIn(rule, phone)
        last = css[css.rindex("/* ---- A phone: the top bar"):]
        for rule in (".modal-overlay { padding: 8px; }", "max-height: calc(100dvh - 90px);",
                     ".mode-toggle-btn { flex: 1 1 0;", ".top-bar { gap: 6px; padding-top: 10px; }"):
            self.assertIn(rule, last, "after the rules it overrides")
        self.assertLess(css.index(".modal-body {\n"), css.rindex("/* ---- A phone: the top bar"),
                        "the phone's windows come after the general rule (they lost to it before)")
        app = Path("frontend/app.js").read_text(encoding="utf-8")
        self.assertNotIn("nav-refresh-icon", app, "the tab bar's own Refresh is gone")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
function makeEl(id) {
  return { id, value: '', textContent: '', innerHTML: '', style: { display: '' }, dataset: {}, attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; }, removeAttribute() {},
    classList: { add() {}, remove() {}, contains: () => false, toggle() {} }, addEventListener() {},
    querySelector: () => null, querySelectorAll: () => [], appendChild() {}, closest: () => null };
}
const els = new Map();
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, URLSearchParams, navigator: {},
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, fetch: async () => ({ ok: true, json: async () => [] }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
const jobs = [
  { job_id: 'a', file_name: 'Book <one>.pdf', mode: 'translate', status: 'done', progress: 100, has_output: true },
  { job_id: 'b', file_name: 'Two.docx', mode: 'audiobook', status: 'error', progress: 98, has_output: true },
  { job_id: 'c', file_name: 'Three.pdf', mode: '', status: 'idle', progress: 0, has_output: false },
  { job_id: 'd', file_name: 'Four.epub', mode: 'translate', status: 'queued', progress: 0, has_output: false },
  { job_id: 'e', file_name: 'Five.pdf', mode: 'translate', status: 'waiting_quota', progress: 40, has_output: false },
  { job_id: 'f', file_name: 'Six.pdf', mode: 'translate', status: 'running', progress: 12, has_output: false },
  { job_id: 'g', file_name: 'Seven.pdf', mode: 'translate', status: 'cancelled', progress: 30, has_output: false },
  { job_id: 'h', file_name: 'Eight.pdf', mode: 'polish', status: 'mystery', progress: 0, has_output: false },
];
ctx.renderHistory(jobs);
const grid = getEl('history-grid').innerHTML;
// every label a span of its own, in Greek (the page's own language; i18n.js switches it to English)
const spans = [...grid.matchAll(/<span>([^<]*)<\/span>/g)].map((m) => m[1]);
for (const label of ['Μετάφραση', 'Audiobook', 'Ανέβηκε', 'Ολοκληρώθηκε', 'Σφάλμα', 'Αδρανές', 'Στην ουρά',
                     'Αναμονή για το όριο', 'Σε εξέλιξη', 'Ακυρώθηκε', 'Έτοιμο', 'Polish', 'mystery']) {
  assert.ok(spans.includes(label), 'missing: ' + label + ' in ' + JSON.stringify(spans));
}
assert.strictEqual((grid.match(/class="history-ready"/g) || []).length, 2, 'only books with a file are Ready');
assert.ok(!grid.includes('⬇️ Ready') && !/>\s*(done|idle|Uploaded)\s*</.test(grid), 'no English labels in the Greek page source');
assert.ok(grid.includes('Book &lt;one&gt;.pdf') && !grid.includes('<one>'), 'a file name as text, never markup');
assert.ok(grid.includes('· 98%'), "an unfinished job's progress is still shown");
// each label has its English (and back)
const i18n = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
  localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
  document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
  window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18n);
const t = (s, l) => i18n.I18N.text(s, l);
for (const [el, en] of [['Μετάφραση', 'Translation'], ['Ανέβηκε', 'Uploaded'], ['Ολοκληρώθηκε', 'Complete'],
                        ['Σφάλμα', 'Error'], ['Αδρανές', 'Idle'], ['Στην ουρά', 'Queued'],
                        ['Αναμονή για το όριο', 'Waiting for the limit'], ['Σε εξέλιξη', 'Running'],
                        ['Ακυρώθηκε', 'Cancelled'], ['Έτοιμο', 'Ready'], ['Χρήστες', 'Users'],
                        ['Χώρος στον δίσκο', 'Disk space']]) {
  assert.strictEqual(t(el, 'en'), en, el);
  assert.strictEqual(t(en, 'el'), el, en);
}
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-"], input=harness, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   The header and Session History on every screen: OK")

if __name__ == "__main__":
    unittest.main()
