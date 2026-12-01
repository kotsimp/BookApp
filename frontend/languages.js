// languages.js — 🌍 The languages the choices offer: every language BookApp translates and narrates is in langConfig
// (app.js); the user turns on the ones they want (GET/POST /api/settings: enabled_languages, with user accounts their
// own). English and Greek until they choose. A book's own language (detected at upload, or of a job in History) is
// always offered for that book, also when it is not turned on.

const languageState = { enabled: ['english', 'greek'] };

function enabledLanguageKeys() {
  const on = (languageState.enabled || []).filter((k) => langConfig[k]);
  return on.length >= 2 ? on : ['english', 'greek'];
}

// One choice of languages: the user's, plus the one it shows. A choice limited to one language (an audiobook of a
// document uploaded in the Audiobook tab, restrictAudiobookLanguage) stays limited to it.
function refreshLanguageChoice(select) {
  if (!select) return;
  const before = Array.from(select.options || []);
  const limited = before.some((o) => o.disabled);
  const current = select.value;
  setSelectLanguages(select, enabledLanguageKeys());
  if (limited) {
    Array.from(select.options || []).forEach((o) => {
      const blocked = o.value !== current;
      o.disabled = blocked;
      o.hidden = blocked;
    });
  }
}

function refreshLanguageSelects() {
  ['tr-source-lang', 'tr-target-lang', 'ab-lang-select'].forEach((id) => refreshLanguageChoice(document.getElementById(id)));
}

function applyLanguageSettings(sData) {
  if (!sData || !Array.isArray(sData.enabled_languages)) return;
  languageState.enabled = sData.enabled_languages.filter((k) => langConfig[k]);
  refreshLanguageSelects();
}

// A book clearly in a language BookApp does not support (Dutch, Polish, Arabic ...: the upload's unsupported_language)
// gets a note under its file, and a toast. Without data (another file, or none) the note goes.
function showLanguageWarning(prefix, data) {
  const note = document.getElementById(`${prefix}-lang-warning`);
  const foreign = Boolean(data && data.unsupported_language);
  if (note) note.hidden = !foreign;
  if (foreign) toast('⚠️ Το βιβλίο δεν φαίνεται να είναι σε μία από τις γλώσσες του BookApp. Δείτε τη σημείωση κάτω από το αρχείο.', 'warning');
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
