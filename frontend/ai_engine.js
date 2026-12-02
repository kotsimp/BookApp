/* ai_engine.js - The AI engine in the 🔑 window: Gemini (free, the default), or Claude (Anthropic) / OpenAI with the
   user's own key and model, charged per request to the user's own account (server: backend/ai_engines.py).
   Wherever a paid engine works, a 💳 note says so; the translation estimate gives the cost in US dollars before a job
   starts, and every job, Book Insights result and the 👤 menu give the cost spent. Keys reach the page only masked. */
'use strict';

const PAID_ENGINES = ['anthropic', 'openai'];
const aiEngineState = { engine: 'gemini', label: 'Gemini', paid: {}, catalogue: null, spending: null };

function isPaidEngine(engine) {
  return PAID_ENGINES.includes(engine);
}

function paidEngineCompany(engine) {
  return (aiEngineState.catalogue && aiEngineState.catalogue.engines[engine] || {}).company || engine;
}

function formatUsd(value) {
  const n = Number(value || 0);
  if (n > 0 && n < 0.01) return '< $0.01';
  return `$${n.toFixed(2)}`;
}

// A small real cost, exactly: $0.0213
function formatUsdExact(value) {
  const n = Number(value || 0);
  return n >= 1 ? `$${n.toFixed(2)}` : `$${n.toFixed(4)}`;
}

function _price(p) {
  const n = Number(p || 0);
  if (Number.isInteger(n)) return String(n);
  const s = n.toFixed(3);  // 0.10, 0.125, 0.01
  return s.endsWith('0') ? s.slice(0, -1) : s;
}

// From GET /api/settings (and the save answers): the picked engine, masked keys, models, prices
function applyAiEngineState(sData) {
  if (!sData || !sData.ai_engine_catalogue) return;
  aiEngineState.engine = sData.ai_engine || 'gemini';
  aiEngineState.label = sData.ai_engine_label || 'Gemini';
  aiEngineState.paid = sData.paid_engines || {};
  aiEngineState.catalogue = sData.ai_engine_catalogue;
  aiEngineState.spending = sData.paid_spending || null;
  renderPaidEngineNotes();
}

// From GET /api/gemini/status (polled): the engine may have been changed in another tab or device
function applyAiEngineStatus(data) {
  if (!data || !data.ai_engine) return;
  const changed = data.ai_engine !== aiEngineState.engine || data.ai_engine_label !== aiEngineState.label;
  aiEngineState.engine = data.ai_engine;
  aiEngineState.label = data.ai_engine_label || aiEngineState.label;
  if (changed) renderPaidEngineNotes();
}

function selectedAiEngine() {
  const r = document.querySelector('input[name="ai-engine"]:checked');
  return r ? r.value : 'gemini';
}

function showAiEngineFields() {
  const sel = selectedAiEngine();
  for (const e of PAID_ENGINES) {
    const box = document.getElementById(`ai-engine-${e}`);
    if (box) box.style.display = sel === e ? '' : 'none';
  }
}

function onAiEngineChange() {
  showAiEngineFields();
}

function renderAiEngineSection() {
  const section = document.getElementById('ai-engine-section');
  if (!section || !aiEngineState.catalogue) return;
  const cur = aiEngineState.engine;
  section.querySelectorAll('input[name="ai-engine"]').forEach((r) => { r.checked = r.value === cur; });
  for (const e of PAID_ENGINES) {
    const info = aiEngineState.catalogue.engines[e];
    const mine = aiEngineState.paid[e] || {};
    const sel = document.getElementById(`ai-engine-${e}-model`);
    if (sel && info) {
      sel.innerHTML = '';
      for (const m of info.models) {
        const o = document.createElement('option');
        o.value = m.id;
        o.textContent = `${m.label} — $${_price(m.in)} / $${_price(m.out)} ανά εκατ. tokens (είσοδος / έξοδος)`;
        sel.appendChild(o);
      }
      sel.value = mine.model || info.default_model;
    }
    const key = document.getElementById(`ai-engine-${e}-key`);
    if (key) key.value = mine.key || '';
    const check = document.getElementById(`ai-engine-${e}-check`);
    if (check) check.textContent = '';
    const cost = document.getElementById(`ai-engine-${e}-cost`);
    if (cost) cost.textContent = '';
    renderAiEngineCosts(e);
    const keysLink = document.getElementById(`ai-engine-${e}-keys-link`);
    if (keysLink && info) keysLink.href = info.keys_url;
    const pricingLink = document.getElementById(`ai-engine-${e}-pricing-link`);
    if (pricingLink && info) pricingLink.href = info.pricing_url;
  }
  showAiEngineFields();
  const curEl = document.getElementById('ai-engine-current');
  if (curEl) {
    curEl.textContent = isPaidEngine(cur) ? `💳 Σε χρήση: ${aiEngineState.label}` : 'Σε χρήση: Gemini (δωρεάν)';
    curEl.classList.toggle('paid', isPaidEngine(cur));
  }
  const note = document.getElementById('ai-engine-prices-note');
  if (note) note.textContent = `Τιμές όπως τις δημοσίευσαν οι εταιρείες στις ${aiEngineState.catalogue.prices_as_of}.`;
  renderMonthlyLimit();
}

// The monthly limit for Claude and OpenAI together, and what this month cost so far (backend: ai_engines.spending)
function renderMonthlyLimit() {
  const s = aiEngineState.spending;
  const input = document.getElementById('ai-engine-monthly-limit');
  if (input) input.value = s && s.limit_usd ? String(s.limit_usd) : '';
  const spent = document.getElementById('ai-engine-month-spent');
  if (!spent) return;
  if (!s) { spent.textContent = ''; return; }
  const used = `$${Number(s.spent_usd || 0).toFixed(2)}`;
  spent.textContent = s.limit_usd
    ? `Αυτόν τον μήνα: ${used} από $${Number(s.limit_usd).toFixed(2)}.`
    : `Αυτόν τον μήνα: ${used}.`;
  spent.classList.toggle('over', Boolean(s.limit_usd && s.spent_usd >= s.limit_usd));
}

// Under the model: what 100 pages cost, measured on this server or still rough
function renderAiEngineCosts(engine) {
  const el = document.getElementById(`ai-engine-${engine}-measured`);
  const sel = document.getElementById(`ai-engine-${engine}-model`);
  if (!el || !sel) return;
  const c = ((aiEngineState.paid[engine] || {}).costs || {})[sel.value];
  if (!c) {
    el.textContent = '';
    return;
  }
  const range = `${formatUsd(c.per_100_pages_low)}–${formatUsd(c.per_100_pages_high)}`;
  const measured = Boolean(c.basis && c.basis.kind === 'measured');
  el.textContent = measured
    ? `📏 Μετρημένο: περίπου ${range} ανά 100 σελίδες (${c.basis.requests} πραγματικά αιτήματα)`
    : `📏 Πρόχειρα: περίπου ${range} ανά 100 σελίδες· η 🧪 Δοκιμή πραγματικού κόστους το μετρά.`;
  el.classList.toggle('measured', measured);
}

// 🧪 One real request (a page of a novel into Greek) with the saved key and model: charged, so asked first
async function runAiCostTest(engine) {
  const out = document.getElementById(`ai-engine-${engine}-cost`);
  const mine = aiEngineState.paid[engine] || {};
  const keyEl = document.getElementById(`ai-engine-${engine}-key`);
  const sel = document.getElementById(`ai-engine-${engine}-model`);
  const typed = keyEl ? keyEl.value.trim() : '';
  if (!mine.has_key || (typed && typed !== mine.key) || (sel && sel.value !== mine.model)) {
    toast('Αποθηκεύστε πρώτα το κλειδί και το μοντέλο.', 'info');
    return;
  }
  const info = aiEngineState.catalogue && aiEngineState.catalogue.engines[engine];
  const m = info && info.models.find((x) => x.id === mine.model);
  const price = ((mine.costs || {})[mine.model] || {}).cost_test_usd || 0.01;
  const ok = window.confirm(`Η δοκιμή στέλνει ένα πραγματικό αίτημα (μία σελίδα κειμένου) στο ${m ? m.label : mine.model} και χρεώνεται στον λογαριασμό σας στην ${paidEngineCompany(engine)}: περίπου ${formatUsd(price)}. Συνέχεια;`);
  if (!ok) return;
  const btn = document.getElementById(`ai-engine-${engine}-cost-btn`);
  if (btn) btn.disabled = true;
  if (out) {
    out.textContent = '⏳ Δοκιμή…';
    out.className = 'ai-engine-check';
  }
  try {
    const res = await fetch(`${API}/ai/cost-test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ engine }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η δοκιμή απέτυχε'));
    const d = await res.json();
    if (!d.ok) throw new Error(d.message || 'Η δοκιμή απέτυχε');
    if (out) {
      out.textContent = `✅ Πραγματικό κόστος: ${formatUsdExact(d.cost_usd)} για 1 αίτημα (${Number(d.input_tokens).toLocaleString('el-GR')} tokens εισόδου, ${Number(d.output_tokens).toLocaleString('el-GR')} εξόδου). Μετάφραση 100 σελίδων: περίπου ${formatUsd(d.per_100_pages_low)}–${formatUsd(d.per_100_pages_high)}.`;
      out.className = 'ai-engine-check ok';
    }
    if (typeof refreshGeminiKeyState === 'function') await refreshGeminiKeyState();  // the measured costs
    renderAiEngineCosts(engine);
    if (typeof scheduleTranslationEstimate === 'function') scheduleTranslationEstimate();
  } catch (err) {
    if (out) {
      out.textContent = err.message || 'Σφάλμα';
      out.className = 'ai-engine-check bad';
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function saveAiEngine() {
  const body = { ai_engine: selectedAiEngine() };
  for (const e of PAID_ENGINES) {
    const key = document.getElementById(`ai-engine-${e}-key`);
    const sel = document.getElementById(`ai-engine-${e}-model`);
    if (key) body[`${e}_api_key`] = key.value.trim();
    if (sel && sel.value) body[`${e}_model`] = sel.value;
  }
  const limit = document.getElementById('ai-engine-monthly-limit');
  if (limit) body.paid_monthly_limit_usd = Math.max(0, Number(String(limit.value).replace(',', '.')) || 0);
  const btn = document.getElementById('ai-engine-save-btn');
  if (btn) btn.disabled = true;
  try {
    const res = await fetch(`${API}/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η αποθήκευση της μηχανής AI απέτυχε'));
    if (typeof refreshGeminiKeyState === 'function') await refreshGeminiKeyState();
    renderAiEngineSection();
    if (isPaidEngine(aiEngineState.engine)) {
      toast(`💳 Μηχανή AI: ${aiEngineState.label}. Κάθε αίτημα χρεώνεται στον λογαριασμό σας στην ${paidEngineCompany(aiEngineState.engine)}.`, 'warning');
    } else {
      toast('✨ Μηχανή AI: Gemini (δωρεάν).', 'success');
    }
    if (typeof checkGlobalGeminiQuotaStatus === 'function') checkGlobalGeminiQuotaStatus();
    if (typeof scheduleTranslationEstimate === 'function') scheduleTranslationEstimate();
  } catch (err) {
    toast(err.message || 'Σφάλμα', 'error');
  } finally {
    if (btn) btn.disabled = false;
  }
}

// Asks the company whether it accepts the key: its model list, which is free (no request is charged)
async function checkAiEngineKey(engine) {
  const out = document.getElementById(`ai-engine-${engine}-check`);
  const keyEl = document.getElementById(`ai-engine-${engine}-key`);
  if (out) out.textContent = '⏳ Έλεγχος…';
  try {
    const res = await fetch(`${API}/ai/check-key`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ engine, key: keyEl ? keyEl.value.trim() : '' }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Ο έλεγχος απέτυχε'));
    const d = await res.json();
    if (!out) return;
    if (d.ok) {
      const info = aiEngineState.catalogue && aiEngineState.catalogue.engines[engine];
      const names = (d.models || []).map((id) => {
        const m = info && info.models.find((x) => x.id === id);
        return m ? m.label : id;
      });
      out.textContent = names.length ? `✅ Έγκυρο κλειδί · μοντέλα: ${names.join(', ')}`
        : '✅ Έγκυρο κλειδί, αλλά κανένα από τα παραπάνω μοντέλα δεν είναι διαθέσιμο σε αυτόν τον λογαριασμό.';
      out.className = 'ai-engine-check ok';
    } else {
      out.textContent = d.message || '❌ Το κλειδί δεν έγινε δεκτό.';
      out.className = 'ai-engine-check bad';
    }
  } catch (err) {
    if (out) {
      out.textContent = err.message || 'Σφάλμα';
      out.className = 'ai-engine-check bad';
    }
  }
}

// 💳 notes next to the work a paid engine does (translation, audiobook polish, Book Insights, questions)
function renderPaidEngineNotes() {
  const paid = isPaidEngine(aiEngineState.engine);
  document.querySelectorAll('.paid-engine-note').forEach((el) => {
    if (!paid) {
      el.style.display = 'none';
      el.innerHTML = '';
      return;
    }
    const label = escHtml(aiEngineState.label);
    const company = escHtml(paidEngineCompany(aiEngineState.engine));
    let html = el.dataset.paidNote === 'audiobook'
      ? `<span>💳 Με το AI Polish για εκφώνηση: ${label} — κάθε αίτημα χρεώνεται στον λογαριασμό σας στην ${company}. Οι φωνές είναι δωρεάν.</span>`
      : `<span>💳 Μηχανή AI: ${label} — κάθε αίτημα χρεώνεται στον λογαριασμό σας στην ${company}.</span>`;
    if (el.dataset.paidNote === 'translate') html += ' <span>Τα κόμικ μεταφράζονται με το Gemini (δωρεάν).</span>';
    html += ' <button type="button" class="paid-engine-change" onclick="openApiKeyModal()">🔑 Αλλαγή</button>';
    el.innerHTML = html;
    el.style.display = '';
  });
}

// The top bar shows the paid engine instead of the Gemini keys' state (true: it did)
function showPaidEngineBadge() {
  if (!isPaidEngine(aiEngineState.engine)) return false;
  const nav = document.getElementById('nav-gemini-quota-badge');
  if (!nav) return true;
  nav.style.display = 'inline-block';
  nav.style.background = 'rgba(124,58,237,0.14)';
  nav.style.color = 'var(--violet)';
  nav.style.border = '1px solid rgba(124,58,237,0.4)';
  nav.textContent = `💳 ${aiEngineState.label}`;
  nav.title = `Μηχανή AI: ${aiEngineState.label} — κάθε αίτημα χρεώνεται στον λογαριασμό σας στην ${paidEngineCompany(aiEngineState.engine)}`;
  return true;
}

function formatPaidUsage(p) {
  const tok = Number(p.input_tokens || 0) + Number(p.output_tokens || 0);
  const cached = p.cached ? ` · ${p.cached} από cache` : '';
  return `${p.requests || 0} αιτήματα · ~${tok.toLocaleString('el-GR')} tokens · ≈ ${formatUsd(p.cost_usd)}${cached}`;
}

// " · 💳 Claude Opus 5.5: …" for a result made with a paid engine, else the Gemini usage (Book Insights, jobs)
function usageMetaText(u) {
  if (!u) return '';
  const paid = u.paid && Object.values(u.paid);
  if (paid && paid.length) return paid.map((p) => ` · 💳 ${p.model_label}: ${formatPaidUsage(p)}`).join('');
  return typeof formatGeminiUsage === 'function' ? ` · Gemini: ${formatGeminiUsage(u)}` : '';
}

const _shownPaidUsage = new Set();

// After a job (done or stopped): what it cost, once per job
function notifyPaidUsage(jobId, usage) {
  const paid = usage && usage.paid && Object.values(usage.paid);
  if (!paid || !paid.length || (jobId && _shownPaidUsage.has(jobId))) return;
  if (jobId) _shownPaidUsage.add(jobId);
  for (const p of paid) {
    if ((p.requests || 0) + (p.cached || 0) > 0) toast(`💳 ${p.model_label}: ${formatPaidUsage(p)}`, 'warning');
  }
}

const _paidCostChecked = new Set();

// A job ended (done or stopped): its cost with a paid engine. When the last update had no usage yet (an audiobook
// saves it a moment after it ends), the job is looked at once more.
function notifyPaidJobCost(jobId, usage) {
  if (usage && usage.paid) {
    notifyPaidUsage(jobId, usage);
    return;
  }
  if (!isPaidEngine(aiEngineState.engine) || _paidCostChecked.has(jobId)) return;
  _paidCostChecked.add(jobId);
  setTimeout(async () => {
    try {
      const res = await fetch(`${API}/status/${encodeURIComponent(jobId)}`);
      if (!res.ok) return;
      const d = await res.json();
      if (d && d.gemini_usage) notifyPaidUsage(jobId, d.gemini_usage);
    } catch (_) {}
  }, 2500);
}

// The 👤 menu and the Users window: today's spend per paid engine
function paidUsageTodayHtml(byEngine) {
  const rows = Object.values(byEngine || {}).filter((p) => (p.requests || 0) + (p.cached || 0) > 0);
  return rows.map((p) => `<div class="auth-muted">💳 ${escHtml(p.label)} σήμερα: ${escHtml(formatPaidUsage(p))}</div>`).join('');
}

// The translation estimate with a paid engine: requests and about what they cost
function formatPaidEstimate(e, s = null) {
  const p = e.paid;
  let html = `<span>💳 Εκτίμηση με ${escHtml(p.model_label)}: ~${e.total} αιτήματα, περίπου ${formatUsd(p.low_usd)}–${formatUsd(p.high_usd)}</span>`
    + ` <span>(χρεώνονται στον λογαριασμό σας στην ${escHtml(p.company)}).</span>`;
  html += p.basis && p.basis.kind === 'measured'
    ? ` <span>📏 Από ${p.basis.requests} πραγματικά αιτήματα.</span>`
    : ' <span>📏 Πρόχειρη εκτίμηση: η 🧪 Δοκιμή πραγματικού κόστους στο 🔑 τη διορθώνει.</span>';
  if (s && s.paid && Array.isArray(s.sample) && s.total < e.total) {
    html += ` <span>Δείγμα ${s.sample[0]}–${s.sample[1]}: ~${s.total} αιτήματα, περίπου ${formatUsd(s.paid.low_usd)}–${formatUsd(s.paid.high_usd)}.</span>`;
  }
  // the monthly limit (🔑): a job that may not fit stops when the month reaches it
  if (typeof p.month_left_usd === 'number') {
    if (p.month_left_usd <= 0) {
      html += ' <span class="paid-limit-warn">⛔ Το μηνιαίο όριο δαπάνης έχει εξαντληθεί: με αυτή τη μηχανή η εργασία δεν θα ξεκινήσει.</span>';
    } else if (p.high_usd > p.month_left_usd) {
      html += ` <span class="paid-limit-warn">⚠️ Μένουν $${p.month_left_usd.toFixed(2)} από το μηνιαίο όριο: η εργασία μπορεί να σταματήσει πριν τελειώσει.</span>`;
    }
  }
  return html;
}
