/* Book Insights UI (summaries, synopses, audio) — loaded after app.js; uses its globals (API, state, toast, escHtml, parseApiError, ...). */
'use strict';

// ============================================================
// Book Insights — summaries, synopses & their audio versions
// (backend: backend/book_insights.py, endpoints /api/insights/*)
// ============================================================
const insState = {
  jobId: null,
  fileName: '',
  analysis: null,
  busy: false,
  record: null,     // last displayed insight record
  pollTimer: null,
  followUp: null,   // ↪ {question, until, until_book}: the next question follows this earlier one
  seriesId: null,   // 📚 a whole series instead of one book (insights_series.js): its id...
  series: null,     // ... and what GET /insights/series/<id> says of it (its books, language, key)
};

const INS_LANG_LABELS = { greek: 'Ελληνικά', english: 'English', other: 'Γλώσσα εγγράφου' };
// the insights of the "More about the book" card (backend/insights_more.py)
const INS_EXTRA_TYPES = ['characters', 'chapter_summaries', 'chapter', 'blurb', 'quotes', 'study_guide', 'timeline', 'recap',
  'characters_so_far', 'relations', 'vocabulary', 'series_recap', 'key_ideas'];
// written only from the pages up to the "story so far" page (relations: with its second button)
const INS_UNTIL_TYPES = ['recap', 'characters_so_far'];

function _insApiOrigin() {
  return API.replace(/\/api$/, '');
}

// The language of a "More about the book" text or an answer. Basic Mode has no language choice (its card is
// Advanced only), so there it is the book's (an answer: its question's), whatever the hidden list still says.
function _insTextLang() {
  if (typeof currentAppMode !== 'undefined' && currentAppMode === 'basic') return 'auto';
  return document.getElementById('ins-more-lang')?.value || 'auto';
}

function _insFriendlyNetworkError(err) {
  if (err && (err.name === 'TypeError' || /Failed to fetch|NetworkError/i.test(String(err.message || '')))) {
    return 'Δεν υπάρχει σύνδεση με τον διακομιστή. Ελέγξτε ότι η εφαρμογή εκτελείται και τη σύνδεσή σας στο διαδίκτυο.';
  }
  return (err && err.message) ? err.message : 'Παρουσιάστηκε απρόσμενο σφάλμα.';
}

// `reasons`: the checks a rejected text failed, on a line of their own, each its own sentence. The ❌ stands apart
// from the message, so the message is still a sentence the English screen knows.
function showInsightsError(msg, reasons = []) {
  const box = document.getElementById('ins-error');
  if (!box) return;
  if (!msg) {
    box.style.display = 'none';
    box.textContent = '';
    return;
  }
  const text = document.createElement('span');
  text.textContent = msg;
  box.replaceChildren(document.createTextNode('❌ '), text);
  const said = (Array.isArray(reasons) ? reasons : []).filter((r) => typeof r === 'string' && r.trim());
  if (said.length) {
    const why = document.createElement('div');
    why.className = 'ins-error-reason';
    const label = document.createElement('strong');
    label.textContent = 'Αιτία:';
    why.append(label);
    for (const r of said) {
      const one = document.createElement('span');
      one.textContent = r;
      why.append(document.createTextNode(' '), one);
    }
    box.append(why);
  }
  box.style.display = '';
}

// The progress, the messages and the result sit below the "More about the book" card: a button high on the page
// (on a phone, most of them) would otherwise seem to do nothing, as a stored result comes back at once.
function _insReveal(id, block = 'nearest') {
  const el = document.getElementById(id);
  if (el && el.style.display !== 'none' && typeof el.scrollIntoView === 'function') {
    el.scrollIntoView({ behavior: 'smooth', block });
  }
}

function setInsightsBusy(busy) {
  insState.busy = !!busy;
  updateInsightsButtons();
  const audioBtn = document.getElementById('ins-audio-btn');
  if (audioBtn) audioBtn.disabled = !!busy;
  const resultCard = document.getElementById('ins-result-card');
  if (resultCard && resultCard.classList) {
    if (busy) resultCard.classList.add('ins-busy'); else resultCard.classList.remove('ins-busy');
  }
}

function setInsightsProgress(pct, step) {
  const card = document.getElementById('ins-progress-card');
  if (!card) return;
  if (pct === null) {
    card.style.display = 'none';
    return;
  }
  card.style.display = '';
  const p = Math.max(0, Math.min(100, Math.round(pct)));
  document.getElementById('ins-progress-bar').style.width = `${p}%`;
  document.getElementById('ins-progress-pct').textContent = `${p}%`;
  document.getElementById('ins-progress-step').textContent = step || '';
}

function updateInsightsButtons() {
  if (insState.seriesId && typeof updateSeriesButtons === 'function') {  // 📚 a whole series: its own buttons
    updateSeriesButtons();
    return;
  }
  const a = insState.analysis;
  const ready = Boolean(insState.jobId && a && a.has_api_key);
  const canSummary = ready && a.can_summary;
  const canSynopsis = ready && a.can_synopsis;
  const set = (id, enabled) => { const el = document.getElementById(id); if (el) el.disabled = insState.busy || !enabled; };
  set('ins-basic-summary-btn', canSummary);
  set('ins-basic-synopsis-btn', canSynopsis);
  set('ins-adv-summary-btn', canSummary);
  set('ins-adv-synopsis-btn', canSynopsis);
  INS_EXTRA_TYPES.forEach((t) => set(`ins-more-${t}`, canSummary));
  set('ins-more-relations_so_far', canSummary);
  // the earlier books are recapped, not this one: a short book of a series has its recap too (live finding)
  set('ins-more-series_recap', ready);
  set('ins-more-chapter', canSummary && Boolean(a && Array.isArray(a.chapters) && a.chapters.length));
  set('ins-ask-btn', canSummary);

  const synReason = (a && !a.can_synopsis) ? (a.reasons?.synopsis || '') : '';
  const sumReason = (a && !a.can_summary) ? (a.reasons?.summary || '') : '';
  ['ins-basic-synopsis-reason', 'ins-adv-synopsis-reason'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    const msg = sumReason || synReason;
    el.textContent = msg ? `ℹ️ ${msg}` : '';
    el.style.display = msg ? '' : 'none';
  });
  const keyWarn = document.getElementById('ins-key-warning');
  if (keyWarn) keyWarn.style.display = (insState.jobId && a && !a.has_api_key) ? '' : 'none';
}

function refreshInsightsPanel() {
  const btn = document.getElementById('ins-use-current-btn');
  if (!btn) return;
  const other = state.tr.jobId ? 'tr' : (state.ab.jobId ? 'ab' : null);
  const show = Boolean(other && !insState.jobId && !insState.seriesId);
  btn.style.display = show ? '' : 'none';
  if (show) {
    const name = state[other].file?.name || '';
    btn.textContent = name ? `📎 Χρήση του «${name}»` : '📎 Χρήση του εγγράφου που ήδη ανεβάσατε';
  }
  if (typeof refreshInsightsSeriesChoice === 'function') refreshInsightsSeriesChoice();  // 📚 the user's series
}

// 📚 A whole series (insights_series.js) gives way to a book: its questions, choices and glance go with it
function _insLeaveSeries() {
  if (!insState.seriesId) return;
  insState.seriesId = null;
  insState.series = null;
  insState.record = null;
  const tab = document.getElementById('tab-insights');
  if (tab && tab.classList) tab.classList.remove('ins-series-mode');
  const select = document.getElementById('ins-series-select');
  if (select) select.value = '';
  const title = document.getElementById('ins-ask-title');
  if (title) title.textContent = 'Ρωτήστε το βιβλίο';
  const card = document.getElementById('ins-result-card');
  if (card) card.style.display = 'none';
  renderInsightsStats(null);
  renderInsightQuestions([]);
  clearInsightFollowUp();
}

function _insShowDocument(name, metaText) {
  document.getElementById('ins-file-name').textContent = name || 'Έγγραφο';
  document.getElementById('ins-file-meta').textContent = metaText || '';
  const ext = (name || '').split('.').pop().toLowerCase();
  document.getElementById('ins-file-icon').textContent = ({ pdf: '📕', docx: '📘', epub: '📗' })[ext] || '📄';
  document.getElementById('ins-selected-file').classList.add('visible');
  document.getElementById('ins-upload-zone').style.display = 'none';
  const useBtn = document.getElementById('ins-use-current-btn');
  if (useBtn) useBtn.style.display = 'none';
}

function removeInsightsDocument() {
  if (insState.busy) {
    toast('Περιμένετε να ολοκληρωθεί η τρέχουσα δημιουργία.', 'info');
    return;
  }
  _insLeaveSeries();
  insState.jobId = null;
  insState.fileName = '';
  insState.analysis = null;
  insState.record = null;
  document.getElementById('ins-selected-file').classList.remove('visible');
  document.getElementById('ins-upload-zone').style.display = '';
  document.getElementById('ins-result-card').style.display = 'none';
  renderInsightsStats(null);
  updateChapterButton();
  renderInsightQuestions([]);
  const inp = document.getElementById('ins-file-input');
  if (inp) inp.value = '';
  showInsightsError('');
  setInsightsProgress(null);
  updateInsightsButtons();
  refreshInsightsPanel();
}

function handleInsightsDrop(e) {
  e.preventDefault();
  e.stopPropagation();
  const zone = document.getElementById('ins-upload-zone');
  if (zone) zone.classList.remove('dragover');
  const files = Array.from(e.dataTransfer?.files || []);
  if (files.length) uploadInsightsDocument(files[0]);
}

function handleInsightsFileSelect(e) {
  const files = Array.from(e.target.files || []);
  if (files.length) uploadInsightsDocument(files[0]);
  try { e.target.value = ''; } catch (_) {}
}

async function uploadInsightsDocument(file) {
  if (insState.busy) {
    toast('Περιμένετε να ολοκληρωθεί η τρέχουσα δημιουργία.', 'info');
    return;
  }
  const dot = file.name.lastIndexOf('.');
  const ext = dot > 0 ? file.name.slice(dot).toLowerCase() : '';
  if (!['.pdf', '.docx', '.epub'].includes(ext)) {
    showInsightsError(`Ο τύπος αρχείου «${ext || 'χωρίς επέκταση'}» δεν υποστηρίζεται για Book Insights. Χρησιμοποιήστε PDF, DOCX ή EPUB.`);
    return;
  }
  _insLeaveSeries();
  showInsightsError('');
  _insShowDocument(file.name, 'Μεταφόρτωση…');
  const formData = new FormData();
  formData.append('file', file);
  try {
    const res = await fetch(`${API}/upload`, { method: 'POST', body: formData });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η μεταφόρτωση απέτυχε'));
    const data = await res.json();
    // a book in one of BookApp's languages that is turned off: turn it on and keep the book, or not (it is deleted)
    if (typeof confirmBookLanguage === 'function' && !(await confirmBookLanguage(data))) {
      removeInsightsDocument();  // no book here now (the one before is not shown under this name)
      return;
    }
    insState.jobId = data.job_id;
    insState.fileName = file.name;
    await loadInsightsAnalysis();
  } catch (err) {
    // not loaded (a language BookApp does not support, a damaged file): the tab is empty again, with the reason
    removeInsightsDocument();
    showInsightsError(_insFriendlyNetworkError(err));
  }
}

async function useCurrentDocumentForInsights() {
  const other = state.tr.jobId ? 'tr' : (state.ab.jobId ? 'ab' : null);
  if (!other) return;
  _insLeaveSeries();
  insState.jobId = state[other].jobId;
  insState.fileName = state[other].file?.name || '';
  _insShowDocument(insState.fileName, 'Ανάλυση…');
  await loadInsightsAnalysis();
}

// Session History click while the Book Insights tab is open: load that document here (not into
// Translation) and show its most recent saved summary/synopsis, if any.
async function loadHistoryJobIntoInsights(jobId, fileName) {
  if (!jobId) return false;
  if (insState.busy) {
    toast('Περιμένετε να ολοκληρωθεί η τρέχουσα δημιουργία.', 'info');
    return false;
  }
  _insLeaveSeries();
  insState.jobId = jobId;
  insState.fileName = fileName || '';
  insState.analysis = null;
  insState.record = null;
  document.getElementById('ins-result-card').style.display = 'none';
  renderInsightsStats(null);
  updateChapterButton();
  setInsightsProgress(null);
  showInsightsError('');
  _insShowDocument(insState.fileName || 'Έγγραφο', 'Φόρτωση από το Ιστορικό…');
  const card = document.getElementById('ins-selected-file');
  if (card && typeof card.scrollIntoView === 'function') card.scrollIntoView({ behavior: 'smooth', block: 'center' });

  await loadInsightsAnalysis();
  if (insState.jobId !== jobId) return false;   // another item was clicked meanwhile
  if (!fileName && insState.fileName) _insShowDocument(insState.fileName, document.getElementById('ins-file-meta').textContent);

  try {
    const res = await fetch(`${API}/insights/${encodeURIComponent(jobId)}`);
    if (res.ok && insState.jobId === jobId) {
      const data = await res.json();
      const saved = (Array.isArray(data.insights) ? data.insights : []).filter((r) => r && r.text);
      saved.sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')));
      if (saved.length) renderInsightResult(saved[0]);
    }
  } catch (_) {}
  toast(`📄 Φορτώθηκε «${insState.fileName || 'έγγραφο'}» στο Book Insights.`, 'info');
  return true;
}

async function loadInsightsAnalysis() {
  if (!insState.jobId) return;
  const jobId = insState.jobId;
  showInsightsError('');
  document.getElementById('ins-file-meta').textContent = 'Ανάλυση κειμένου…';
  try {
    const res = await fetch(`${API}/insights/${encodeURIComponent(jobId)}/analysis`);
    if (!res.ok) throw new Error(await parseApiError(res, 'Η ανάλυση του εγγράφου απέτυχε'));
    const a = await res.json();
    if (insState.jobId !== jobId) return;   // a different document was loaded while this one was analysed
    insState.analysis = a;
    if (a.file_name && !insState.fileName) insState.fileName = a.file_name;
    setupRecapInput(a);
    setupAskLimit(a);
    setupChapterSelect(a);
    loadInsightQuestions(jobId);
    loadInsightsStats(jobId);
    if (typeof refreshInsightsLibrary === 'function') refreshInsightsLibrary(jobId);  // reading position, series
    const lang = a.detected_language ? (INS_LANG_LABELS[a.detected_language] || a.detected_language) : 'άγνωστη γλώσσα';
    if (a.needs_scan_reading) {
      // a scanned book: Gemini Vision reads its pages first, when a summary or synopsis is asked for
      document.getElementById('ins-file-meta').textContent =
        `📖 Σκαναρισμένο PDF: πρώτα διαβάζονται ${a.scan_pages} σελίδες με Gemini Vision (1 αίτημα ανά σελίδα)`;
      if (!a.has_api_key) showInsightsError('Χρειάζεται κλειδί Gemini για να διαβαστεί το κείμενο των σελίδων.');
      updateInsightsButtons();
      return;
    }
    document.getElementById('ins-file-meta').textContent =
      `~${a.meaningful_words.toLocaleString('el-GR')} λέξεις · ~${a.estimated_pages} σελίδες · ${lang}`;
    if (!a.can_summary) showInsightsError(a.reasons?.summary || 'Το έγγραφο δεν περιέχει αρκετό κείμενο.');
    else if (!a.detected_language) showInsightsError('Δεν εντοπίστηκε η γλώσσα του εγγράφου. Στην Προχωρημένη Λειτουργία μπορείτε να επιλέξετε γλώσσα εξόδου.');
  } catch (err) {
    if (insState.jobId !== jobId) return;
    insState.analysis = null;
    showInsightsError(_insFriendlyNetworkError(err));
    document.getElementById('ins-file-meta').textContent = 'Σφάλμα ανάλυσης';
  }
  updateInsightsButtons();
}

function _insPollTask(taskId) {
  return new Promise((resolve, reject) => {
    let failures = 0;
    const tick = async () => {
      try {
        const res = await fetch(`${API}/insights/tasks/${encodeURIComponent(taskId)}`);
        if (!res.ok) throw new Error(await parseApiError(res, 'Χάθηκε η παρακολούθηση της εργασίας'));
        failures = 0;
        const t = await res.json();
        setInsightsProgress(t.progress || 0, t.step || '');
        if (t.status === 'done') return resolve(t);
        if (t.status === 'error') {
          const failed = new Error(t.error?.message || 'Η δημιουργία απέτυχε.');
          failed.reasons = t.error?.reasons || [];
          return reject(failed);
        }
      } catch (err) {
        failures += 1;
        if (failures >= 5) return reject(err);
      }
      insState.pollTimer = setTimeout(tick, 1500);
    };
    tick();
  });
}

async function runInsight(mode, kind) {
  if (insState.busy) {
    toast('Μια δημιουργία εκτελείται ήδη — περιμένετε να ολοκληρωθεί.', 'info');
    return;
  }
  if (!insState.jobId) {
    showInsightsError('Ανεβάστε πρώτα ένα βιβλίο ή έγγραφο.');
    return;
  }
  let insightType = kind;            // basic: 'summary' | 'synopsis' (server maps to short/standard)
  let language = 'auto';
  let format = 'screen';
  if (mode === 'advanced') {
    insightType = document.getElementById(kind === 'summary' ? 'ins-summary-type' : 'ins-synopsis-type').value;
    language = document.getElementById(kind === 'summary' ? 'ins-summary-lang' : 'ins-synopsis-lang').value;
    format = document.getElementById(kind === 'summary' ? 'ins-summary-format' : 'ins-synopsis-format').value;
  }
  showInsightsError('');
  setInsightsBusy(true);
  setInsightsProgress(2, 'Έναρξη…');
  _insReveal('ins-progress-card');
  try {
    const apiKey = getClientApiKey();
    const res = await fetch(`${API}/insights/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: insState.jobId, insight_type: insightType, language, api_key: apiKey }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η δημιουργία δεν ξεκίνησε'));
    const started = await res.json();
    if (started.duplicate) toast('Η ίδια δημιουργία εκτελείται ήδη — εμφανίζεται η πρόοδός της.', 'info');
    const task = await _insPollTask(started.task_id);
    _insShowResult(task.result);
    if (format !== 'screen') await exportInsight(format);
    toast('✅ Ολοκληρώθηκε!', 'success');
  } catch (err) {
    _insShowError(err);
  } finally {
    setInsightsProgress(null);
    setInsightsBusy(false);
  }
}

function renderInsightMarkdown(md) {
  // Escape first, then apply a tiny safe subset of Markdown (headings, bullets, bold, paragraphs)
  const blocks = escHtml(md || '').split(/\n\s*\n/);
  return blocks.map((block) => {
    const lines = block.split('\n');
    if (lines.every((l) => /^\s*-\s+/.test(l))) {
      return '<ul>' + lines.map((l) => `<li>${l.replace(/^\s*-\s+/, '')}</li>`).join('') + '</ul>';
    }
    return lines.map((l) => {
      const h = l.match(/^(#{2,3})\s+(.*)$/);
      if (h) return h[1].length === 2 ? `<h3>${h[2]}</h3>` : `<h4>${h[2]}</h4>`;
      if (/^\s*-\s+/.test(l)) return `<ul><li>${l.replace(/^\s*-\s+/, '')}</li></ul>`;
      return l.trim() ? `<p>${l}</p>` : '';
    }).join('');
  }).join('').replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
}

// A page cited in a result or an answer ("(σ. 42)", "(p. 11–36)", "(σ. 179, 209 και 223)", "(κεφ. 3)"): each number
// opens the book in the reader at that page (the original's pages, as Book Insights count them)
const INS_PAGE_REF_RE = /\((σ\.|p\.|κεφ\.|ch\.)\s*(\d+(?:\s*(?:,|–|-|και|and)\s*\d+)*)\)/g;

function linkInsightPages(html) {
  // 📚 a whole series: "(Βιβλίο 2, σ. 45)" opens that book at that page (insights_series.js)
  if (insState.seriesId && typeof linkSeriesPages === 'function') return linkSeriesPages(html);
  if (!insState.jobId) return html;
  return (html || '').replace(INS_PAGE_REF_RE, (_all, unit, numbers) => `(${unit} ${numbers.replace(/\d+/g, (n) => (
    `<a href="#" class="ins-page-link" onclick="return openInsightPage(${Number(n)})" title="Άνοιγμα στον αναγνώστη">${n}</a>`
  ))})`);
}

function openInsightPage(page) {
  if (insState.jobId && page > 0 && typeof openReaderModal === 'function') {
    openReaderModal(insState.jobId, { page, kind: 'original', title: insState.fileName || undefined });
  }
  return false;
}

// 🎓 The study guide: the quiz's answers stay hidden until asked for, each under its question and all together.
// Only when the guide ends with its quiz and the answers to the same numbers; anything else shows as it is.
function renderStudyGuide(md) {
  const sections = String(md || '').split(/\n(?=##\s)/);
  if (sections.length < 4) return renderInsightMarkdown(md);
  const answersMd = sections[sections.length - 1];
  const quizMd = sections[sections.length - 2];
  const numbered = (block) => {
    const found = {};
    block.split('\n').forEach((line) => {
      const m = line.match(/^\s*(\d+)[.)]\s+(.+)$/);
      if (m) found[m[1]] = m[2];
    });
    return found;
  };
  const answers = numbered(answersMd);
  const questions = Object.keys(numbered(quizMd));
  const answered = Object.keys(answers);
  if (!questions.length || questions.length !== answered.length || !questions.every((n) => n in answers)) {
    return renderInsightMarkdown(md);
  }
  const quiz = quizMd.split('\n').map((line) => {
    const m = line.match(/^\s*(\d+)[.)]\s+(.+)$/);
    if (!m) return line.trim() ? renderInsightMarkdown(line) : '';
    const answer = answers[m[1]]
      ? `<details class="ins-quiz-answer"><summary>Απάντηση</summary>${renderInsightMarkdown(answers[m[1]])}</details>` : '';
    return `<div class="ins-quiz-q">${renderInsightMarkdown(line.trim())}${answer}</div>`;
  }).join('');
  return renderInsightMarkdown(sections.slice(0, -2).join('\n')) + quiz
    + `<details class="ins-quiz-all"><summary>👁️ Όλες οι απαντήσεις</summary>${renderInsightMarkdown(answersMd)}</details>`;
}

function renderInsightResult(rec) {
  if (!rec || !rec.text) {
    showInsightsError('Δεν επιστράφηκε έγκυρο αποτέλεσμα. Δοκιμάστε ξανά.');
    return;
  }
  insState.record = rec;
  document.getElementById('ins-result-title').textContent = `${rec.label || 'Αποτέλεσμα'} — ${rec.title || ''}`;
  const target = Array.isArray(rec.target_words) ? ` · στόχος ${rec.target_words[0]}–${rec.target_words[1]}` : '';
  document.getElementById('ins-result-meta').textContent =
    `${rec.word_count} λέξεις${target} · ${INS_LANG_LABELS[rec.language] || rec.language}` +
    (rec.from_notes ? ' · από ανάλυση ολόκληρου του βιβλίου ανά ενότητα' : '') +
    (rec.gemini_usage ? (typeof usageMetaText === 'function' ? usageMetaText(rec.gemini_usage)
      : ` · Gemini: ${formatGeminiUsage(rec.gemini_usage)}`) : '');
  const warnEl = document.getElementById('ins-result-warnings');
  const warnings = Array.isArray(rec.warnings) ? rec.warnings : [];
  warnEl.textContent = warnings.length ? `⚠️ Σημειώσεις ελέγχου: ${warnings.join(' · ')}` : '';
  warnEl.style.display = warnings.length ? '' : 'none';
  const body = rec.insight_type === 'study_guide' ? renderStudyGuide(rec.text) : renderInsightMarkdown(rec.text);
  // the earlier books' pages of a series recap are no pages of this book: not links
  document.getElementById('ins-result-body').innerHTML = rec.insight_type === 'series_recap' ? body : linkInsightPages(body);
  const audioBox = document.getElementById('ins-audio-box');
  if (rec.audio_url) {
    _insShowAudio(rec.audio_url);
  } else if (audioBox) {
    audioBox.style.display = 'none';
  }
  const audioBtn = document.getElementById('ins-audio-btn');
  if (audioBtn) audioBtn.style.display = (rec.language === 'greek' || rec.language === 'english') ? '' : 'none';
  const csvBtn = document.getElementById('ins-csv-btn');
  if (csvBtn) csvBtn.style.display = rec.insight_type === 'vocabulary' ? '' : 'none';
  const glossaryBtn = document.getElementById('ins-glossary-btn');
  if (glossaryBtn) {
    const named = ['characters', 'series_characters'].includes(rec.insight_type) && rec.language === 'greek'
      && rec.source_language !== 'greek'
      && rec.data && ((rec.data.people || []).length || (rec.data.terms || []).length);
    glossaryBtn.style.display = named ? '' : 'none';
  }
  document.getElementById('ins-result-card').style.display = '';
  renderRelationsMap(rec);  // after the card shows: the map is drawn to its width
  updateChapterButton();
}

async function copyInsightText() {
  if (!insState.record) return;
  if (await copyToClipboard(insState.record.text)) {
    toast('📋 Αντιγράφηκε.', 'success');
  } else {
    toast('Η αντιγραφή δεν επιτρέπεται από τον browser.', 'error');
  }
}

async function exportInsight(fmt) {
  const rec = insState.record;
  if (!rec || !(insState.jobId || rec.series_id)) return;
  try {
    const res = rec.series_id  // 📚 a whole series' result
      ? await fetch(`${API}/insights/series/export`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ series_id: rec.series_id, insight_type: rec.insight_type, language: rec.language, format: fmt }),
      })
      : await fetch(`${API}/insights/export`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: insState.jobId, insight_type: rec.insight_type, language: rec.language, format: fmt }),
      });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η εξαγωγή αρχείου απέτυχε'));
    const data = await res.json();
    saveFile(`${_insApiOrigin()}${data.url}`, data.file_name || 'insight');  // the iPhone app keeps its page
  } catch (err) {
    showInsightsError(_insFriendlyNetworkError(err));
  }
}

function _insShowAudio(url) {
  const box = document.getElementById('ins-audio-box');
  const player = document.getElementById('ins-audio-player');
  const dl = document.getElementById('ins-audio-download');
  const full = `${_insApiOrigin()}${url}`;
  player.src = full;
  dl.href = full;
  box.style.display = '';
}

async function generateInsightAudio() {
  const rec = insState.record;
  if (!rec || !(insState.jobId || rec.series_id)) return;
  if (insState.busy) {
    toast('Μια δημιουργία εκτελείται ήδη — περιμένετε να ολοκληρωθεί.', 'info');
    return;
  }
  showInsightsError('');
  setInsightsBusy(true);
  setInsightsProgress(2, 'Προετοιμασία εκφώνησης…');
  try {
    const res = rec.series_id  // 📚 a whole series' result
      ? await fetch(`${API}/insights/series/audio`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ series_id: rec.series_id, insight_type: rec.insight_type, language: rec.language }),
      })
      : await fetch(`${API}/insights/audio`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: insState.jobId, insight_type: rec.insight_type, language: rec.language }),
      });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η δημιουργία ήχου δεν ξεκίνησε'));
    const started = await res.json();
    const task = await _insPollTask(started.task_id);
    const audioUrl = task.result && task.result.audio_url;
    if (!audioUrl) throw new Error('Η δημιουργία ήχου απέτυχε.');
    insState.record = task.result;
    _insShowAudio(audioUrl);
    toast('🎧 Ο ήχος είναι έτοιμος.', 'success');
  } catch (err) {
    showInsightsError(_insFriendlyNetworkError(err));
  } finally {
    setInsightsProgress(null);
    setInsightsBusy(false);
  }
}

// ============================================================
// More about the book: characters & terms, chapter by chapter, the story so far, blurb, quotes, study guide,
// timeline, questions to the book (backend: backend/insights_more.py)
// ============================================================

function setupRecapInput(a) {
  const input = document.getElementById('ins-recap-until');
  const unit = document.getElementById('ins-recap-unit');
  if (unit) unit.textContent = a && a.unit === 'chapter' ? 'κεφάλαιο' : 'σελίδα';
  if (!input) return;
  const first = Number(a && a.first_page) || 1;
  const last = Number(a && a.last_page) || 0;
  input.min = String(first);
  if (last) input.max = String(last);
  const current = parseInt(input.value, 10) || first;
  input.value = String(last ? Math.min(Math.max(current, first), last) : Math.max(current, first));
}

// "One chapter": the chapters of the book as "Chapter by chapter" finds them (a long part in pieces, e.g. "(2/4)")
function setupChapterSelect(a) {
  const select = document.getElementById('ins-chapter-select');
  if (!select) return;
  const chapters = (a && Array.isArray(a.chapters)) ? a.chapters : [];
  select.innerHTML = chapters.map((c) => {  // the book's own titles, with their pages (chapters, in an EPUB)
    const name = c.title || `#${c.n}`;
    const piece = Array.isArray(c.piece) ? ` (${c.piece[0]}/${c.piece[1]})` : '';
    const where = c.first === c.last ? `${c.first}` : `${c.first}–${c.last}`;
    return `<option value="${Number(c.n)}">${escHtml(`${c.n}. ${name}${piece} (${where})`)}</option>`;
  }).join('');
  select.disabled = !chapters.length;
}

async function _insRunTask(path, body) {
  const res = await fetch(`${API}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await parseApiError(res, 'Η δημιουργία δεν ξεκίνησε'));
  const started = await res.json();
  if (started.duplicate) toast('Η ίδια δημιουργία εκτελείται ήδη — εμφανίζεται η πρόοδός της.', 'info');
  return _insPollTask(started.task_id);
}

// `upToPage`: a relationship map of the characters up to the "story so far" page (🕸️ Relations up to there)
async function runExtraInsight(type, upToPage = false) {
  if (insState.busy) {
    toast('Μια δημιουργία εκτελείται ήδη — περιμένετε να ολοκληρωθεί.', 'info');
    return;
  }
  if (!insState.jobId) {
    showInsightsError('Ανεβάστε πρώτα ένα βιβλίο ή έγγραφο.');
    return;
  }
  const body = {
    job_id: insState.jobId,
    insight_type: type,
    language: _insTextLang(),
    api_key: getClientApiKey(),
  };
  if (INS_UNTIL_TYPES.includes(type) || (type === 'relations' && upToPage)) {
    const until = parseInt(document.getElementById('ins-recap-until')?.value, 10);
    if (!until || until < 1) {
      _insShowError(new Error('Γράψτε ως ποια σελίδα έχετε διαβάσει.'));
      return;
    }
    body.until = until;
  }
  if (type === 'chapter') {
    const chapter = parseInt(document.getElementById('ins-chapter-select')?.value, 10);
    if (!chapter || chapter < 1) {
      _insShowError(new Error('Διαλέξτε ένα κεφάλαιο.'));
      return;
    }
    body.chapter = chapter;
  }
  showInsightsError('');
  setInsightsBusy(true);
  setInsightsProgress(2, 'Έναρξη…');
  _insReveal('ins-progress-card');
  try {
    const task = await _insRunTask('/insights/generate', body);
    _insShowResult(task.result);
    toast('✅ Ολοκληρώθηκε!', 'success');
  } catch (err) {
    _insShowError(err);
  } finally {
    setInsightsProgress(null);
    setInsightsBusy(false);
  }
}

// A result or a message asked for by a click: the progress bar goes first (else the page moves under the
// scrolling), then the page scrolls to it
function _insShowResult(rec) {
  setInsightsProgress(null);
  renderInsightResult(rec);
  _insReveal(rec && rec.text ? 'ins-result-card' : 'ins-error', 'start');
}

function _insShowError(err) {
  setInsightsProgress(null);
  showInsightsError(_insFriendlyNetworkError(err), err?.reasons || []);
  _insReveal('ins-error');
}

// "📖 In detail" is a switch: pressed, the chosen chapter's account is shown; pressed again, it is hidden.
// Another chapter or language chosen meanwhile is asked for instead.
function _chapterShown() {
  const card = document.getElementById('ins-result-card');
  const rec = insState.record;
  const chosen = parseInt(document.getElementById('ins-chapter-select')?.value, 10);
  const lang = _insTextLang();
  return Boolean(card && card.style.display !== 'none' && rec && rec.insight_type === 'chapter'
    && Number(rec.chapter) === chosen && (lang === 'auto' || lang === rec.language));
}

function updateChapterButton() {
  const btn = document.getElementById('ins-more-chapter');
  if (btn) btn.setAttribute('aria-pressed', _chapterShown() ? 'true' : 'false');
}

async function toggleChapterInsight() {
  if (_chapterShown()) {
    closeInsightResult();
    return;
  }
  await runExtraInsight('chapter');
}

function closeInsightResult() {
  const card = document.getElementById('ins-result-card');
  if (card) card.style.display = 'none';
  const audio = document.getElementById('ins-audio-player');
  if (audio && typeof audio.pause === 'function') audio.pause();
  updateChapterButton();
}

function renderInsightQuestions(list) {
  const box = document.getElementById('ins-answers');
  if (!box) return;
  insState.questions = Array.isArray(list) ? list : [];
  // the question and the answer are the book's words (translate="no"); the buttons follow the interface language
  const pageLimit = (r) => (r.unit === 'chapter' ? `🛡️ ως το κεφάλαιο ${Number(r.until)}` : `🛡️ ως τη σελίδα ${Number(r.until)}`);
  const limit = (r) => {
    if (Number(r.until_book) > 0) {  // 📚 a question to a whole series: up to a book (and a page of it)
      return `<span class="ins-answer-limit">${Number(r.until) > 0
        ? `${pageLimit(r)} του βιβλίου ${Number(r.until_book)}` : `🛡️ ως το τέλος του βιβλίου ${Number(r.until_book)}`}</span>`;
    }
    return Number(r.until) > 0 ? `<span class="ins-answer-limit">${pageLimit(r)}</span>` : '';
  };
  const followed = (r) => (r.follow_up_of
    ? `<div class="ins-followup-of">↪ <span>συνέχεια της ερώτησης</span> «<span translate="no">${escHtml(r.follow_up_of)}</span>»</div>`
    : '');
  const answers = insState.questions.map((r, i) => (
    `<div class="ins-answer"><div class="ins-answer-head"><div class="ins-q" translate="no">❓ ${escHtml(r.question || '')}</div>`
    + limit(r)
    + `<button type="button" class="btn-sm btn-outline ins-answer-follow" onclick="followUpInsightQuestion(${i})" `
    + 'title="Ρωτήστε συνέχεια αυτής της απάντησης" aria-label="Ρωτήστε συνέχεια αυτής της απάντησης">↪</button>'
    + `<button type="button" class="btn-sm btn-outline ins-answer-del" onclick="deleteInsightQuestion(${i})" `
    + 'title="Διαγραφή της ερώτησης" aria-label="Διαγραφή της ερώτησης">🗑️</button></div>'
    + followed(r)
    + `<div class="ins-a" translate="no">${linkInsightPages(renderInsightMarkdown(r.answer || ''))}</div></div>`
  ));
  // a follow-up waiting for a question that is no longer there (deleted, another book) is dropped
  const f = insState.followUp;
  if (f && !insState.questions.some((r) => r.question === f.question && (r.until ?? null) === f.until
    && (r.until_book ?? null) === (f.until_book ?? null))) {
    clearInsightFollowUp();
  }
  const all = insState.questions.length > 1
    ? '<div class="ins-answers-tools"><button type="button" class="btn-sm btn-outline" '
      + 'onclick="deleteAllInsightQuestions()">🗑️ Διαγραφή όλων</button></div>'
    : '';
  box.innerHTML = all + answers.join('');
}

async function _insDeleteQuestions(query) {
  const seriesId = insState.seriesId;
  const jobId = insState.jobId;
  if (!jobId && !seriesId) return;
  try {
    const res = seriesId  // 📚 a whole series' questions
      ? await fetch(`${API}/insights/series/${encodeURIComponent(seriesId)}/questions?${query}`, { method: 'DELETE' })
      : await fetch(`${API}/insights/${encodeURIComponent(jobId)}/questions?${query}`, { method: 'DELETE' });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η διαγραφή απέτυχε'));
    const data = await res.json();
    if (insState.jobId === jobId && insState.seriesId === seriesId) renderInsightQuestions(data.questions || []);
  } catch (err) {
    showInsightsError(_insFriendlyNetworkError(err));
  }
}

async function deleteInsightQuestion(index) {
  const rec = (insState.questions || [])[index];
  if (!rec || !rec.question) return;
  // only this answer: the same question asked up to another page (or of the whole book) stays
  const book = Number(rec.until_book) > 0 ? `&until_book=${Number(rec.until_book)}` : '';
  const which = book + (Number(rec.until) > 0 ? `&until=${Number(rec.until)}` : '');
  await _insDeleteQuestions(`question=${encodeURIComponent(rec.question)}${which}`);
}

async function deleteAllInsightQuestions() {
  if (!(insState.questions || []).length) return;
  if (!window.confirm(insState.seriesId ? 'Να διαγραφούν όλες οι ερωτήσεις και οι απαντήσεις αυτής της σειράς;'
    : 'Να διαγραφούν όλες οι ερωτήσεις και οι απαντήσεις αυτού του βιβλίου;')) return;
  await _insDeleteQuestions('all=true');
}

async function loadInsightQuestions(jobId) {
  try {
    const res = await fetch(`${API}/insights/${encodeURIComponent(jobId)}/questions`);
    if (!res.ok || insState.jobId !== jobId) return;
    renderInsightQuestions((await res.json()).questions || []);
  } catch (_) {}
}

// ↪ A follow-up: the next question is asked in the light of an earlier one and its answer ("and then what did he do?")
function followUpInsightQuestion(index) {
  const rec = (insState.questions || [])[index];
  if (!rec || !rec.question) return;
  insState.followUp = { question: rec.question, until: Number(rec.until) > 0 ? Number(rec.until) : null,
    until_book: Number(rec.until_book) > 0 ? Number(rec.until_book) : null };
  const chip = document.getElementById('ins-followup');
  const text = document.getElementById('ins-followup-text');
  if (text) text.textContent = rec.question;
  if (chip) chip.hidden = false;
  const input = document.getElementById('ins-ask-input');
  if (input && typeof input.focus === 'function') input.focus();
}

function clearInsightFollowUp() {
  insState.followUp = null;
  const chip = document.getElementById('ins-followup');
  if (chip) chip.hidden = true;
}

async function askBook() {
  const input = document.getElementById('ins-ask-input');
  const question = (input?.value || '').trim();
  if (question.length < 3) {
    _insShowError(new Error('Γράψτε μια ερώτηση για το βιβλίο.'));
    return;
  }
  if (insState.busy) {
    toast('Μια δημιουργία εκτελείται ήδη — περιμένετε να ολοκληρωθεί.', 'info');
    return;
  }
  if (insState.seriesId && typeof askSeries === 'function') {  // 📚 a whole series (insights_series.js)
    await askSeries(question);
    return;
  }
  if (!insState.jobId) {
    showInsightsError('Ανεβάστε πρώτα ένα βιβλίο ή έγγραφο.');
    return;
  }
  const jobId = insState.jobId;
  const lang = _insTextLang();
  const body = { job_id: jobId, question, language: lang, api_key: getClientApiKey() };
  if (document.getElementById('ins-ask-limit')?.checked) {  // 🛡️ only from what has been read
    const until = parseInt(document.getElementById('ins-ask-until')?.value, 10);
    if (!until || until < 1) {
      _insShowError(new Error('Γράψτε ως ποια σελίδα έχετε διαβάσει.'));
      return;
    }
    body.until = until;
  }
  if (insState.followUp) {  // ↪ asked in the light of an earlier question
    body.follow_up_of = insState.followUp.question;
    if (insState.followUp.until) body.follow_up_until = insState.followUp.until;
  }
  showInsightsError('');
  setInsightsBusy(true);
  setInsightsProgress(2, 'Η ερώτηση στέλνεται…');
  _insReveal('ins-progress-card');
  try {
    await _insRunTask('/insights/ask', body);
    if (input) input.value = '';
    clearInsightFollowUp();
    await loadInsightQuestions(jobId);
  } catch (err) {
    _insShowError(err);
  } finally {
    setInsightsProgress(null);
    setInsightsBusy(false);
  }
}

async function addInsightNamesToGlossary() {
  const rec = insState.record;
  const series = rec && rec.insight_type === 'series_characters' && rec.series_id;  // 📚 a whole series' names
  if (!rec || !(series || (insState.jobId && rec.insight_type === 'characters'))) return;
  try {
    const res = series
      ? await fetch(`${API}/insights/series/glossary`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ series_id: rec.series_id, language: rec.language }),
      })
      : await fetch(`${API}/insights/glossary`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: insState.jobId, language: rec.language }),
      });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η προσθήκη στο Γλωσσάρι απέτυχε'));
    const data = await res.json();
    toast(`➕ Προστέθηκαν ${data.added} όροι στο Γλωσσάρι.`, 'success');
  } catch (err) {
    showInsightsError(_insFriendlyNetworkError(err));
  }
}

// ============================================================
// 🛡️ Questions without spoilers: answered only from the pages up to the one given
// ============================================================

function setupAskLimit(a) {
  const input = document.getElementById('ins-ask-until');
  const unit = document.getElementById('ins-ask-unit');
  if (unit) unit.textContent = a && a.unit === 'chapter' ? 'κεφάλαιο' : 'σελίδα';
  if (!input) return;
  const first = Number(a && a.first_page) || 1;
  const last = Number(a && a.last_page) || 0;
  input.min = String(first);
  if (last) input.max = String(last);
  const current = parseInt(input.value, 10) || first;
  input.value = String(last ? Math.min(Math.max(current, first), last) : Math.max(current, first));
  updateAskLimit();
}

function updateAskLimit() {
  const on = Boolean(document.getElementById('ins-ask-limit')?.checked);
  for (const id of ['ins-ask-until', 'ins-ask-book']) {  // the book: 📚 a whole series only
    const el = document.getElementById(id);
    if (el) el.disabled = !on;
  }
}

// ============================================================
// 📊 The book at a glance (GET /api/insights/<job>/stats: counted on the server, no Gemini request)
// ============================================================

const INS_LEVELS = { easy: 'Εύκολο', medium: 'Μέτριο', demanding: 'Απαιτητικό' };

function _insNumber(n) {
  return Number(n || 0).toLocaleString('el-GR');
}

// "5 ώρες 20 λεπτά", "1 ώρα", "45 λεπτά": the wordings the interface already has in both languages
function _insDuration(d) {
  const h = Number(d && d.hours) || 0;
  const m = Number(d && d.rest) || 0;
  const minutes = m === 1 ? '1 λεπτό' : `${m} λεπτά`;
  if (!h) return minutes;
  if (!m) return h === 1 ? '1 ώρα' : `${h} ώρες`;
  return `${h} ${h === 1 ? 'ώρα' : 'ώρες'} ${minutes}`;
}

async function loadInsightsStats(jobId) {
  try {
    const res = await fetch(`${API}/insights/${encodeURIComponent(jobId)}/stats`);
    if (!res.ok || insState.jobId !== jobId) return;
    const s = await res.json();
    if (insState.jobId === jobId) renderInsightsStats(s);
  } catch (_) {}
}

function _insTile(label, value, sub) {
  return `<div class="ins-tile"><div class="ins-tile-label">${escHtml(label)}</div>`
    + `<div class="ins-tile-value">${escHtml(value)}</div>`
    + (sub ? `<div class="ins-tile-sub">${escHtml(sub)}</div>` : '') + '</div>';
}

function renderInsightsStats(s) {
  const card = document.getElementById('ins-glance-card');
  if (!card) return;
  if (!s || !s.available) {
    card.style.display = 'none';
    return;
  }
  const d = s.difficulty || {};
  const detail = d.level
    ? (d.flesch !== undefined
      ? `${String(d.words_per_sentence).replace('.', ',')} λέξεις ανά πρόταση · Flesch ${d.flesch}`
      : `${String(d.words_per_sentence).replace('.', ',')} λέξεις ανά πρόταση`)
    : '';
  const tiles = [
    _insTile('Λέξεις', _insNumber(s.words), s.unit === 'chapter' ? `${_insNumber(s.pages)} ενότητες EPUB` : `${_insNumber(s.pages)} σελίδες με κείμενο`),
    _insTile('Ανάγνωση', _insDuration(s.reading), 'με 230 λέξεις το λεπτό'),
    _insTile('Ακρόαση', _insDuration(s.listening), 'με τον κανονικό ρυθμό αφήγησης'),
    _insTile('Διάλογος', `${Number(s.dialogue) || 0}%`, 'του κειμένου'),
    _insTile('Διαφορετικές λέξεις', _insNumber(s.different_words), ''),
  ];
  if (d.level) tiles.push(_insTile('Δυσκολία', INS_LEVELS[d.level] || d.level, detail));
  document.getElementById('ins-glance-tiles').innerHTML = tiles.join('');

  const names = Array.isArray(s.names) ? s.names : [];
  document.getElementById('ins-glance-names').innerHTML = names.length
    ? '<span class="ins-glance-label">Ονόματα που επανέρχονται</span> '
      + names.map((n) => `<span class="ins-chip"><span translate="no">${escHtml(n.name)}</span> <small>×${Number(n.count)}</small></span>`).join(' ')
    : '';

  const rows = Array.isArray(s.chapters) ? s.chapters : [];
  const box = document.getElementById('ins-glance-chapters-box');
  if (box) box.style.display = rows.length > 1 ? '' : 'none';
  const summary = document.getElementById('ins-glance-chapters-title');
  if (summary) summary.textContent = s.equal_parts ? `Μήκος ανά μέρος (${rows.length})` : `Μήκος κεφαλαίων (${rows.length})`;
  const most = Math.max(1, ...rows.map((r) => Number(r.words) || 0));
  // one series: one hue, no legend; every value printed at its bar's tip (the list is its own table view)
  document.getElementById('ins-glance-bars').innerHTML = rows.map((r) => {
    const name = `${r.n}. ${r.title || `#${r.n}`}${Array.isArray(r.piece) ? ` (${r.piece[0]}/${r.piece[1]})` : ''}`;
    const width = Math.max(1, Math.round((Number(r.words) || 0) / most * 100));
    return `<div class="ins-bar-row" role="listitem">`
      + `<span class="ins-bar-name" translate="no" title="${escHtml(name)}">${escHtml(name)}</span>`
      + `<span class="ins-bar-track"><span class="ins-bar" style="width:${width}%"></span></span>`
      + `<span class="ins-bar-value">${_insNumber(r.words)}</span></div>`;
  }).join('');
  card.style.display = '';
}

// ============================================================
// 🕸️ The relationship map: the people as points, their relations as lines (data of a "relations" record)
// ============================================================

// A force layout, the same every time for the same list: people pushed apart, related people pulled together
function _insLayout(nodes, links, w, h) {
  const n = nodes.length;
  const pos = nodes.map((_, i) => ({
    x: w / 2 + Math.cos(2 * Math.PI * i / n) * w * 0.35,
    y: h / 2 + Math.sin(2 * Math.PI * i / n) * h * 0.35,
  }));
  const k = Math.sqrt((w * h) / Math.max(n, 1)) * 0.7;
  const index = new Map(nodes.map((node, i) => [node.id, i]));
  const edges = links.map((l) => [index.get(l.a), index.get(l.b)]).filter(([a, b]) => a !== undefined && b !== undefined);
  const steps = 300;
  for (let step = 0; step < steps; step++) {
    const move = pos.map(() => ({ x: 0, y: 0 }));
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        let dx = pos[i].x - pos[j].x;
        let dy = pos[i].y - pos[j].y;
        const d = Math.max(Math.hypot(dx, dy), 0.01);
        const f = (k * k) / d;
        dx /= d; dy /= d;
        move[i].x += dx * f; move[i].y += dy * f;
        move[j].x -= dx * f; move[j].y -= dy * f;
      }
    }
    for (const [a, b] of edges) {
      let dx = pos[a].x - pos[b].x;
      let dy = pos[a].y - pos[b].y;
      const d = Math.max(Math.hypot(dx, dy), 0.01);
      const f = (d * d) / k;
      dx /= d; dy /= d;
      move[a].x -= dx * f; move[a].y -= dy * f;
      move[b].x += dx * f; move[b].y += dy * f;
    }
    const heat = (w / 8) * (1 - step / steps) + 1;
    for (let i = 0; i < n; i++) {
      move[i].x += (w / 2 - pos[i].x) * 0.02;  // a little pull to the middle keeps groups on the page
      move[i].y += (h / 2 - pos[i].y) * 0.02;
      const len = Math.max(Math.hypot(move[i].x, move[i].y), 0.01);
      pos[i].x += (move[i].x / len) * Math.min(len, heat);
      pos[i].y += (move[i].y / len) * Math.min(len, heat);
    }
  }
  // the finished picture is scaled into the box (room for the names at both sides): points held at the border
  // while it formed pressed a group into a row, its labels on top of each other (live finding, Blindsight)
  const xs = pos.map((p) => p.x);
  const ys = pos.map((p) => p.y);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const side = w < 520 ? 48 : 80;  // a phone keeps more of its width for the points
  return pos.map((p) => ({
    x: x1 > x0 ? side + (p.x - x0) / (x1 - x0) * (w - 2 * side) : w / 2,
    y: y1 > y0 ? 30 + (p.y - y0) / (y1 - y0) * (h - 60) : h / 2,
  }));
}

// Whether a box (x, y: its middle) overlaps any of `boxes`
function _insOverlaps(box, boxes) {
  return boxes.some((b) => Math.abs(box.x - b.x) * 2 < box.w + b.w && Math.abs(box.y - b.y) * 2 < box.h + b.h);
}

function renderRelationsMap(rec) {
  const box = document.getElementById('ins-result-graph');
  if (!box) return;
  const data = rec && ['relations', 'series_relations'].includes(rec.insight_type) ? (rec.data || {}) : {};
  const links = Array.isArray(data.links) ? data.links : [];
  const linked = new Set(links.flatMap((l) => [l.a, l.b]));
  const nodes = (Array.isArray(data.nodes) ? data.nodes : []).filter((p) => linked.has(p.id));
  if (!nodes.length || !links.length) {
    box.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  box.style.display = '';
  const w = Math.max(300, Math.min(900, box.clientWidth || 640));
  // a phone gets a taller page than it is wide, so the names have room above and below each other
  const ratio = w < 520 ? (nodes.length > 8 ? 1.9 : 1.2) : (nodes.length > 12 ? 0.8 : 0.6);
  const h = Math.round(Math.max(300, Math.min(w < 520 ? 820 : 620, w * ratio)));
  const pos = _insLayout(nodes, links, w, h);
  const at = new Map(nodes.map((p, i) => [p.id, pos[i]]));
  const most = Math.max(1, ...nodes.map((p) => Number(p.degree) || 0));
  const showLabels = links.length <= 25;  // selective labels: a crowded map keeps them for hover
  // the names' places first (right of their point, left on the right side of the map; a name that would cover
  // another goes to its other side); a relation's label that would cover a name or another label is left to the
  // tooltip and the list under the map
  const leftOf = new Map();
  const placed = [];
  const nameBox = (q, width, left) => ({ x: left ? q.x - width / 2 - 6 : q.x + width / 2 + 6, y: q.y, w: width + 12, h: 18 });
  nodes.forEach((p) => {
    const q = at.get(p.id);
    const width = String(p.name).length * 7 + 6;
    let left = q.x > w * 0.62;
    if (_insOverlaps(nameBox(q, width, left), placed) && !_insOverlaps(nameBox(q, width, !left), placed)) left = !left;
    leftOf.set(p.id, left);
    placed.push(nameBox(q, width, left));
  });
  const lines = links.map((l, i) => {
    const a = at.get(l.a);
    const b = at.get(l.b);
    const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, w: String(l.label || '').length * 6 + 6, h: 14 };
    const fits = showLabels && l.label && !_insOverlaps(mid, placed);
    if (fits) placed.push(mid);
    const label = fits ? `<text class="ins-graph-edge-label" x="${mid.x.toFixed(1)}" y="${mid.y.toFixed(1)}">${escHtml(l.label)}</text>` : '';
    return `<g class="ins-graph-edge" data-a="${Number(l.a)}" data-b="${Number(l.b)}" data-i="${i}">`
      + `<line x1="${a.x.toFixed(1)}" y1="${a.y.toFixed(1)}" x2="${b.x.toFixed(1)}" y2="${b.y.toFixed(1)}"/>`
      + label
      + `<title>${escHtml(l.label || '')}</title></g>`;
  }).join('');
  const points = nodes.map((p) => {
    const q = at.get(p.id);
    const r = 5 + 5 * Math.sqrt((Number(p.degree) || 0) / most);
    const left = leftOf.get(p.id);
    const tip = p.role ? `${p.name} — ${p.role}` : p.name;
    return `<g class="ins-graph-node" tabindex="0" data-id="${Number(p.id)}" role="button" aria-label="${escHtml(p.name)}">`
      + `<circle cx="${q.x.toFixed(1)}" cy="${q.y.toFixed(1)}" r="${r.toFixed(1)}"/>`
      + `<text x="${(q.x + (left ? -(r + 5) : r + 5)).toFixed(1)}" y="${(q.y + 4).toFixed(1)}" text-anchor="${left ? 'end' : 'start'}">${escHtml(p.name)}</text>`
      + `<title>${escHtml(tip)}</title></g>`;
  }).join('');
  box.innerHTML = `<svg class="ins-graph-svg" viewBox="0 0 ${w} ${h}" width="100%" role="img" translate="no" `
    + `aria-label="${escHtml(rec.label || '')}">${lines}${points}</svg>`
    + '<p class="sample-hint">Πατήστε ένα πρόσωπο για να φανούν μόνο οι σχέσεις του· ξανά για όλες. Ο κατάλογος των σχέσεων είναι από κάτω.</p>';
  const svg = box.querySelector('svg');
  let chosen = null;
  const focus = (id) => {
    chosen = chosen === id ? null : id;
    const near = new Set([id]);
    svg.querySelectorAll('.ins-graph-edge').forEach((e) => {
      const on = chosen === null || Number(e.dataset.a) === chosen || Number(e.dataset.b) === chosen;
      e.classList.toggle('dim', !on);
      e.classList.toggle('lit', chosen !== null && on);
      if (on && chosen !== null) { near.add(Number(e.dataset.a)); near.add(Number(e.dataset.b)); }
    });
    svg.querySelectorAll('.ins-graph-node').forEach((g) => g.classList.toggle('dim', chosen !== null && !near.has(Number(g.dataset.id))));
  };
  svg.querySelectorAll('.ins-graph-node').forEach((g) => {
    g.addEventListener('click', () => focus(Number(g.dataset.id)));
    g.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); focus(Number(g.dataset.id)); }
    });
  });
}
