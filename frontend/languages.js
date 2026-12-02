// languages.js — 🌍 The languages the choices offer: every language BookApp translates and narrates is in langConfig
// (app.js); the user turns on the ones they want (GET/POST /api/settings: enabled_languages, with user accounts their
// own). English and Greek until they choose. A book uploaded in a language turned off asks to turn it on
// (confirmBookLanguage); a book of History keeps its own language offered for it.

const languageState = { enabled: ['english', 'greek'] };

function enabledLanguageKeys() {
  const on = (languageState.enabled || []).filter((k) => langConfig[k]);
  return on.length >= 2 ? on : ['english', 'greek'];
}

// One choice of languages: the user's, plus the one it shows when that is the loaded book's own. A language the user
// turned off is not kept chosen otherwise (live finding: Russian, turned off, stayed the translation's target, and its
// audiobook was read by a Russian voice). A choice limited to one language (an audiobook of a document uploaded in the
// Audiobook tab, restrictAudiobookLanguage) stays limited to it.
function refreshLanguageChoice(select) {
  if (!select) return;
  const before = Array.from(select.options || []);
  const limited = before.some((o) => o.disabled);
  const current = select.value;
  const on = enabledLanguageKeys();
  const keep = limited || on.includes(current) || _bookLanguageShown(select.id, current);
  setSelectLanguages(select, on, keep);
  if (!keep) select.value = _defaultLanguageFor(select.id, on);
  if (limited) {
    Array.from(select.options || []).forEach((o) => {
      const blocked = o.value !== current;
      o.disabled = blocked;
      o.hidden = blocked;
    });
  }
}

// The source shows the loaded book's language, the audiobook's choice the language of its text (the server checks it)
function _bookLanguageShown(id, lang) {
  if (!lang || typeof state === 'undefined') return false;
  if (id === 'tr-source-lang') return Boolean(state.tr && state.tr.jobId);
  if (id === 'ab-lang-select') return Boolean(state.ab && state.ab.jobId);
  return false;
}

// Where a choice goes when its language was turned off: into Greek (into English for a Greek book), from English
function _defaultLanguageFor(id, on) {
  if (id === 'tr-target-lang') {
    const src = document.getElementById('tr-source-lang')?.value;
    const pick = src === 'greek' ? 'english' : 'greek';
    return on.includes(pick) && pick !== src ? pick : (on.find((k) => k !== src) || on[0]);
  }
  if (id === 'tr-source-lang') return on.includes('english') ? 'english' : on[0];
  return on.includes('greek') ? 'greek' : on[0];
}

function refreshLanguageSelects() {
  const audio = document.getElementById('ab-lang-select');
  const audioBefore = audio ? audio.value : '';
  ['tr-source-lang', 'tr-target-lang', 'ab-lang-select'].forEach((id) => refreshLanguageChoice(document.getElementById(id)));
  const src = document.getElementById('tr-source-lang');
  const tgt = document.getElementById('tr-target-lang');
  if (src && tgt && typeof state !== 'undefined') state.langPrev = { source: src.value, target: tgt.value };
  if (audio && audio.value !== audioBefore && typeof updateVoices === 'function') updateVoices();
}

function applyLanguageSettings(sData) {
  if (!sData || !Array.isArray(sData.enabled_languages)) return;
  languageState.enabled = sData.enabled_languages.filter((k) => langConfig[k]);
  refreshLanguageSelects();
}

// After an upload (every tab, the batch queue): a book in one of BookApp's languages that the user has not turned on
// (the upload's language_disabled). The user is asked whether to turn it on and keep the book (true), or not: the
// book is deleted (false). A book in a language BookApp does not support never gets here: the server refuses it.
// `decided` ({language: answer}) asks once per language in a batch.
async function confirmBookLanguage(data, decided = null) {
  const lang = data && data.language_disabled;
  if (!lang || !langConfig[lang] || enabledLanguageKeys().includes(lang)) return true;
  const name = _languageNames([lang]);
  let yes = decided && lang in decided ? decided[lang] : null;
  if (yes === null) {
    yes = window.confirm(`Το «${data.file_name}» είναι στα ${name}, που δεν είναι ενεργοποιημένα στις γλώσσες σας. `
      + `Να ενεργοποιηθούν τα ${name} και να φορτωθεί το βιβλίο;`);
    if (decided) decided[lang] = yes;
  }
  if (yes) {
    await turnOnLanguage(lang);
    return true;
  }
  try {
    await fetch(`${API}/jobs/${encodeURIComponent(data.job_id)}`, { method: 'DELETE' });
  } catch (_) {}
  toast(`Το «${data.file_name}» δεν φορτώθηκε: τα ${name} δεν ενεργοποιήθηκαν.`, 'info');
  return false;
}

// One more language turned on (the 🌍 window's setting); a failure keeps the book and says so
async function turnOnLanguage(lang) {
  if (enabledLanguageKeys().includes(lang)) return true;
  const name = _languageNames([lang]);
  try {
    const res = await fetch(`${API}/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled_languages: [...enabledLanguageKeys(), lang] }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    applyLanguageSettings(data);
    toast(`✅ Ενεργοποιήθηκαν τα ${name}.`, 'success');
    return true;
  } catch (e) {
    toast(`❌ Οι γλώσσες δεν αποθηκεύτηκαν: ${e.message || e}`, 'error');
    return false;
  }
}

function _languageNames(keys) {
  const greekUi = !document.documentElement || document.documentElement.lang !== 'en';
  return keys.map((k) => (greekUi ? langConfig[k].el : langConfig[k].name)).join(', ');
}

function openLanguagesModal() {
  const modal = document.getElementById('languages-modal');
  const box = document.getElementById('languages-checks');
  if (!modal || !box) return;
  const on = enabledLanguageKeys();
  box.innerHTML = '';
  Object.keys(langConfig).forEach((k) => {
    const label = document.createElement('label');
    label.className = 'lang-check';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = k;
    input.checked = on.includes(k);
    const text = document.createElement('span');
    text.textContent = langConfig[k].label;
    label.appendChild(input);
    label.appendChild(text);
    box.appendChild(label);
  });
  modal.style.display = 'flex';
}

function closeLanguagesModal() {
  const modal = document.getElementById('languages-modal');
  if (modal) modal.style.display = 'none';
}

async function saveEnabledLanguages() {
  const chosen = Array.from(document.querySelectorAll('#languages-checks input:checked')).map((i) => i.value);
  if (chosen.length < 2) {
    toast('Ενεργοποιήστε τουλάχιστον δύο γλώσσες: μια μετάφραση χρειάζεται δύο.', 'error');
    return;
  }
  const btn = document.getElementById('languages-save-btn');
  if (btn) btn.disabled = true;
  try {
    const res = await fetch(`${API}/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled_languages: chosen }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      toast(`❌ Οι γλώσσες δεν αποθηκεύτηκαν: ${data.detail || `HTTP ${res.status}`}`, 'error');
      return;
    }
    applyLanguageSettings(data);
    toast(`✅ Οι γλώσσες αποθηκεύτηκαν: ${_languageNames(enabledLanguageKeys())}.`, 'success');
    closeLanguagesModal();
  } catch (e) {
    toast(`❌ Οι γλώσσες δεν αποθηκεύτηκαν: ${e.message || e}`, 'error');
  } finally {
    if (btn) btn.disabled = false;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  refreshLanguageSelects();
  const modal = document.getElementById('languages-modal');
  if (modal) {
    modal.addEventListener('click', (e) => { if (e.target === modal) closeLanguagesModal(); });
  }
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && modal && modal.style.display !== 'none') closeLanguagesModal();
  });
});
