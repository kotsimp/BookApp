/* insights_series.js — 📚 a whole series in Book Insights: questions, summaries, characters, timeline, relations and
   "the series so far" from all the books of one of the user's series (backend/series_insights.py, endpoints
   /api/insights/series/*). Loaded after insights.js and library.js; uses their globals (API, insState, toast, escHtml,
   parseApiError, getClientApiKey, loadSeriesList, ...). The result card, the questions and the 📊 card are shared
   with a single book: insights.js sends them here while a series is loaded (insState.seriesId). */
'use strict';

const INS_SERIES_TYPES = ['series_summary', 'series_synopsis', 'series_characters', 'series_timeline', 'series_relations',
  'series_so_far'];

function _serBooks() {
  const a = insState.series;
  return (a && Array.isArray(a.books)) ? a.books : [];
}

// The language of a series' text: Basic Mode has no choice (the list is Advanced only), so it is the series'
function _serTextLang() {
  if (typeof currentAppMode !== 'undefined' && currentAppMode === 'basic') return 'auto';
  return document.getElementById('ins-series-lang')?.value || 'auto';
}

// The series list under the upload: the user's series with books (library.js keeps them)
async function refreshInsightsSeriesChoice() {
  const row = document.getElementById('ins-series-pick');
  const select = document.getElementById('ins-series-select');
  if (!row || !select) return;
  let list = [];
  try {
    list = (await loadSeriesList()).filter((s) => Array.isArray(s.books) && s.books.length);
  } catch (_) {
    list = [];
  }
  const current = insState.seriesId || '';
  select.innerHTML = '<option value="">Διαλέξτε σειρά…</option>' + list.map((s) => (
    `<option value="${escHtml(s.id)}" translate="no">${escHtml(s.name)} (${s.books.length})</option>`)).join('');
  select.value = list.some((s) => s.id === current) ? current : '';
  row.style.display = list.length ? '' : 'none';
}

function chooseInsightsSeries(seriesId) {
  if (!seriesId) {
    if (insState.seriesId) removeInsightsDocument();
    _serShowChoice();  // still busy: the list shows the series that stays loaded
    return Promise.resolve(false);
  }
  return loadSeriesIntoInsights(seriesId);
}

// The list under the upload shows what is loaded (a choice refused while a text is being made goes back)
function _serShowChoice() {
  const select = document.getElementById('ins-series-select');
  if (select) select.value = insState.seriesId || '';
}

// The series takes the place of the book: the book's cards hide, the series' card shows, questions go to the series
async function loadSeriesIntoInsights(seriesId) {
  if (!seriesId) return false;
  if (insState.busy) {
    toast('Περιμένετε να ολοκληρωθεί η τρέχουσα δημιουργία.', 'info');
    _serShowChoice();
    return false;
  }
  insState.jobId = null;
  insState.fileName = '';
  insState.analysis = null;
  insState.record = null;
  insState.seriesId = seriesId;
  insState.series = null;
  clearInsightFollowUp();
  renderInsightQuestions([]);
  renderInsightsStats(null);
  showInsightsError('');
  setInsightsProgress(null);
  const tab = document.getElementById('tab-insights');
  if (tab && tab.classList) tab.classList.add('ins-series-mode');
  const card = document.getElementById('ins-result-card');
  if (card) card.style.display = 'none';
  const title = document.getElementById('ins-ask-title');
  if (title) title.textContent = 'Ρωτήστε τη σειρά';
  const select = document.getElementById('ins-series-select');
  if (select) select.value = seriesId;
  const known = (typeof libState !== 'undefined' ? libState.series || [] : []).find((s) => s.id === seriesId);
  _insShowDocument(known ? known.name : 'Σειρά', 'Ανάλυση…');
  document.getElementById('ins-file-icon').textContent = '📚';
  const input = document.getElementById('ins-ask-until');  // a page of the chosen book, or none: the whole book
  if (input) {
    input.value = '';
    input.placeholder = 'όλο';
  }
  updateInsightsButtons();
  try {
    const res = await fetch(`${API}/insights/series/${encodeURIComponent(seriesId)}`);
    if (!res.ok) throw new Error(await parseApiError(res, 'Η ανάλυση της σειράς απέτυχε'));
    const a = await res.json();
    if (insState.seriesId !== seriesId) return false;  // another series or a book was chosen meanwhile
    insState.series = a;
    insState.fileName = a.series?.name || '';
    document.getElementById('ins-file-name').textContent = insState.fileName || 'Σειρά';
    document.getElementById('ins-file-meta').textContent = _serMeta(a);
    renderSeriesBooks(a);
    setupSeriesUntil(a);
    if (!a.has_api_key) showInsightsError('Για τα Book Insights απαιτείται κλειδί Google Gemini API (δωρεάν).');
    else if (!a.can_ask) showInsightsError('Η σειρά δεν έχει βιβλία με κείμενο για Book Insights.');
    loadSeriesQuestions(seriesId);
    loadSeriesStats(seriesId);
    _serShowLatest(seriesId);
  } catch (err) {
    if (insState.seriesId !== seriesId) return false;
    showInsightsError(_insFriendlyNetworkError(err));
    document.getElementById('ins-file-meta').textContent = 'Σφάλμα ανάλυσης';
  }
  updateInsightsButtons();
  return true;
}

function _serMeta(a) {
  const books = (a.books || []).filter((b) => b.usable);
  const words = books.reduce((sum, b) => sum + (Number(b.words) || 0), 0);
  const lang = a.language ? (INS_LANG_LABELS[a.language] || a.language) : 'άγνωστη γλώσσα';
  return `📚 ${books.length} βιβλία · ~${words.toLocaleString('el-GR')} λέξεις · ${lang}`;
}

// The books in the series' order: each opens on its own (📄), a comic or a book without text is left out
function renderSeriesBooks(a) {
  const box = document.getElementById('ins-series-list');
  if (!box) return;
  box.innerHTML = (a.books || []).map((b) => {
    const title = `<span translate="no">${escHtml(b.title)}</span>`;
    const open = `<button type="button" class="btn-sm btn-outline" data-job-id="${escHtml(b.job_id)}" data-title="${escHtml(b.title)}" `
      + 'onclick="loadHistoryJobIntoInsights(this.dataset.jobId, this.dataset.title)">📄 Άνοιγμα</button>';
    if (!b.usable) {
      const why = b.comic ? 'εκτός: κόμικ' : 'εκτός: χωρίς κείμενο';
      return `<div class="ins-series-book ins-series-off">${Number(b.n)}. ${title} <span class="sample-hint">${why}</span></div>`;
    }
    const scan = b.needs_scan_reading ? ' <span class="sample-hint">📖 σαρωμένο: οι σελίδες του διαβάζονται πρώτα</span>' : '';
    const words = Number(b.words) ? ` <span class="sample-hint">~${Number(b.words).toLocaleString('el-GR')} λέξεις</span>` : '';
    return `<div class="ins-series-book">${Number(b.n)}. ${title}${words}${scan} ${open}</div>`;
  }).join('');
}

// "Up to book N (and a page of it)": the story so far and the questions without spoilers
function setupSeriesUntil(a) {
  const books = (a.books || []).filter((b) => b.usable);
  const options = books.map((b) => `<option value="${Number(b.n)}" translate="no">${Number(b.n)}. ${escHtml(b.title)}</option>`).join('');
  for (const [selectId, inputId, unitId] of [['ins-series-until-book', 'ins-series-until', 'ins-series-until-unit'],
    ['ins-ask-book', 'ins-ask-until', 'ins-ask-unit']]) {
    const select = document.getElementById(selectId);
    if (!select) continue;
    select.innerHTML = options;
    if (books.length) select.value = String(books[books.length - 1].n);  // the latest book: where a reader usually is
    updateSeriesUntil(selectId, inputId, unitId);
  }
  updateAskLimit();
}

function updateSeriesUntil(selectId, inputId, unitId) {
  const n = Number(document.getElementById(selectId)?.value);
  const book = _serBooks().find((b) => Number(b.n) === n);
  const unit = document.getElementById(unitId);
  if (unit) unit.textContent = book && book.unit === 'chapter' ? 'κεφάλαιο' : 'σελίδα';
  const input = document.getElementById(inputId);
  if (!input) return;
  input.min = String((book && Number(book.first_page)) || 1);
  if (book && Number(book.last_page)) input.max = String(book.last_page); else input.removeAttribute('max');
  const page = parseInt(input.value, 10);
  if (page && book && Number(book.last_page) && page > Number(book.last_page)) input.value = String(book.last_page);
}

// (book, page) as chosen: the page is empty for "the whole book"
function _serUntil(selectId, inputId) {
  const book = parseInt(document.getElementById(selectId)?.value, 10);
  const raw = String(document.getElementById(inputId)?.value || '').trim();
  const page = raw ? parseInt(raw, 10) : null;
  return { book: book > 0 ? book : null, page: page > 0 ? page : null, bad: Boolean(raw) && !(page > 0) };
}

function updateSeriesButtons() {
  const a = insState.series;
  const ready = Boolean(insState.seriesId && a && a.has_api_key && a.can_ask);
  const set = (id, enabled) => { const el = document.getElementById(id); if (el) el.disabled = insState.busy || !enabled; };
  INS_SERIES_TYPES.forEach((t) => set(`ins-series-${t}`, ready));
  set('ins-ask-btn', ready);
  const keyWarn = document.getElementById('ins-key-warning');
  if (keyWarn) keyWarn.style.display = (insState.seriesId && a && !a.has_api_key) ? '' : 'none';
}

async function runSeriesInsight(type) {
  if (insState.busy) {
    toast('Μια δημιουργία εκτελείται ήδη — περιμένετε να ολοκληρωθεί.', 'info');
    return;
  }
  if (!insState.seriesId) {
    showInsightsError('Διαλέξτε πρώτα μια σειρά.');
    return;
  }
  const body = { series_id: insState.seriesId, insight_type: type, language: _serTextLang(), api_key: getClientApiKey() };
  if (type === 'series_so_far') {
    const until = _serUntil('ins-series-until-book', 'ins-series-until');
    if (!until.book || until.bad) {
      _insShowError(new Error('Διαλέξτε το βιβλίο της σειράς που διαβάζετε (και, αν θέλετε, τη σελίδα του).'));
      return;
    }
    body.until_book = until.book;
    if (until.page) body.until = until.page;
  }
  showInsightsError('');
  setInsightsBusy(true);
  setInsightsProgress(2, 'Έναρξη…');
  _insReveal('ins-progress-card');
  try {
    const task = await _insRunTask('/insights/series/generate', body);
    _insShowResult(task.result);
    toast('✅ Ολοκληρώθηκε!', 'success');
  } catch (err) {
    _insShowError(err);
  } finally {
    setInsightsProgress(null);
    setInsightsBusy(false);
  }
}

async function askSeries(question) {
  const seriesId = insState.seriesId;
  const body = { series_id: seriesId, question, language: _serTextLang(), api_key: getClientApiKey() };
  if (document.getElementById('ins-ask-limit')?.checked) {  // 🛡️ only from what has been read
    const until = _serUntil('ins-ask-book', 'ins-ask-until');
    if (!until.book || until.bad) {
      _insShowError(new Error('Διαλέξτε το βιβλίο της σειράς που διαβάζετε (και, αν θέλετε, τη σελίδα του).'));
      return;
    }
    body.until_book = until.book;
    if (until.page) body.until = until.page;
  }
  if (insState.followUp) {  // ↪ asked in the light of an earlier question
    body.follow_up_of = insState.followUp.question;
    if (insState.followUp.until_book) body.follow_up_until_book = insState.followUp.until_book;
    if (insState.followUp.until) body.follow_up_until = insState.followUp.until;
  }
  showInsightsError('');
  setInsightsBusy(true);
  setInsightsProgress(2, 'Η ερώτηση στέλνεται…');
  _insReveal('ins-progress-card');
  try {
    await _insRunTask('/insights/series/ask', body);
    const input = document.getElementById('ins-ask-input');
    if (input) input.value = '';
    clearInsightFollowUp();
    await loadSeriesQuestions(seriesId);
  } catch (err) {
    _insShowError(err);
  } finally {
    setInsightsProgress(null);
    setInsightsBusy(false);
  }
}

async function loadSeriesQuestions(seriesId) {
  try {
    const res = await fetch(`${API}/insights/series/${encodeURIComponent(seriesId)}/questions`);
    if (!res.ok || insState.seriesId !== seriesId) return;
    renderInsightQuestions((await res.json()).questions || []);
  } catch (_) {}
}

// The latest result made for the series, shown as a book's is when it is opened from the History
async function _serShowLatest(seriesId) {
  try {
    const res = await fetch(`${API}/insights/series/${encodeURIComponent(seriesId)}/results`);
    if (!res.ok || insState.seriesId !== seriesId) return;
    const saved = ((await res.json()).insights || []).filter((r) => r && r.text);
    if (saved.length && insState.seriesId === seriesId && !insState.record) renderInsightResult(saved[0]);
  } catch (_) {}
}

// "(Βιβλίο 2, σ. 45)" / "(Book 2, p. 45, 47)": each page opens that book of the series in the reader there
const SERIES_PAGE_REF_RE = /\((Βιβλίο|Book)\s+(\d+),\s*(σ\.|p\.|κεφ\.|ch\.)\s*(\d+(?:\s*(?:,|–|-|και|and)\s*\d+)*)\)/g;

function linkSeriesPages(html) {
  return (html || '').replace(SERIES_PAGE_REF_RE, (all, word, n, unit, numbers) => {
    const book = _serBooks().find((b) => Number(b.n) === Number(n));
    if (!book) return all;
    return `(${word} ${n}, ${unit} ${numbers.replace(/\d+/g, (p) => (
      `<a href="#" class="ins-page-link" onclick="return openSeriesPage(${Number(n)}, ${Number(p)})" title="Άνοιγμα στον αναγνώστη">${p}</a>`
    ))})`;
  });
}

function openSeriesPage(n, page) {
  const book = _serBooks().find((b) => Number(b.n) === Number(n));
  if (book && page > 0 && typeof openReaderModal === 'function') {
    openReaderModal(book.job_id, { page, kind: 'original', title: book.title || undefined });
  }
  return false;
}

// ── 📊 The series at a glance (counted on the server, no Gemini request) ──

async function loadSeriesStats(seriesId) {
  try {
    const res = await fetch(`${API}/insights/series/${encodeURIComponent(seriesId)}/stats`);
    if (!res.ok || insState.seriesId !== seriesId) return;
    const s = await res.json();
    if (insState.seriesId === seriesId) renderSeriesStats(s);
  } catch (_) {}
}

function renderSeriesStats(s) {
  const card = document.getElementById('ins-glance-card');
  if (!card) return;
  if (!s || !s.available) {
    card.style.display = 'none';
    return;
  }
  const books = (s.books || []).filter((b) => b.available);
  document.getElementById('ins-glance-tiles').innerHTML = [
    _insTile('Βιβλία', _insNumber(books.length), ''),
    _insTile('Λέξεις', _insNumber(s.words), `${_insNumber(s.pages)} σελίδες με κείμενο`),
    _insTile('Ανάγνωση', _insDuration(s.reading), 'με 230 λέξεις το λεπτό'),
    _insTile('Ακρόαση', _insDuration(s.listening), 'με τον κανονικό ρυθμό αφήγησης'),
    _insTile('Διάλογος', `${Number(s.dialogue) || 0}%`, 'του κειμένου'),
  ].join('');
  const names = Array.isArray(s.names) ? s.names : [];
  document.getElementById('ins-glance-names').innerHTML = names.length
    ? '<span class="ins-glance-label">Ονόματα που επανέρχονται</span> '
      + names.map((n) => `<span class="ins-chip"><span translate="no">${escHtml(n.name)}</span> <small>×${Number(n.count)}</small></span>`).join(' ')
    : '';
  const box = document.getElementById('ins-glance-chapters-box');
  if (box) box.style.display = books.length > 1 ? '' : 'none';
  const summary = document.getElementById('ins-glance-chapters-title');
  if (summary) summary.textContent = `Μήκος βιβλίων (${books.length})`;
  const most = Math.max(1, ...books.map((b) => Number(b.words) || 0));
  document.getElementById('ins-glance-bars').innerHTML = books.map((b) => {
    const name = `${b.n}. ${b.title}`;
    const width = Math.max(1, Math.round((Number(b.words) || 0) / most * 100));
    return '<div class="ins-bar-row" role="listitem">'
      + `<span class="ins-bar-name" translate="no" title="${escHtml(name)}">${escHtml(name)}</span>`
      + `<span class="ins-bar-track"><span class="ins-bar" style="width:${width}%"></span></span>`
      + `<span class="ins-bar-value">${_insNumber(b.words)}</span></div>`;
  }).join('');
  card.style.display = '';
}
