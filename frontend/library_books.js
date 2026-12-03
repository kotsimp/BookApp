/* library_books.js — 🏛️ Βιβλιοθήκη: each user's own e-books, kept as they are (any language, any e-book format), to
   download and to read from the e-reader catalogue (backend/library_books.py, endpoints /api/library/books*). A book
   goes to translation or to an audiobook only on request: a copy is then uploaded to that tab as any file is (its
   format and language checked there). Loaded after app.js, insights.js and library.js; uses their globals (API, toast,
   escHtml, parseApiError, saveFile, switchTab, processFile, state). */
'use strict';

const LIB_PAGE_SIZE = 10;                  // books a page, unless the user picks another size
const LIB_PAGE_SIZES = [10, 20, 50, 100];
const LIB_SIZE_KEY = 'bookapp_library_page_size';
const LIB_ICONS = { epub: '📗', pdf: '📕', mobi: '📘', azw3: '📘', azw: '📘', fb2: '📙', cbz: '🖼️', cbr: '🖼️',
  djvu: '📜', docx: '📄', rtf: '📄', txt: '📃' };
const LIB_FORMATS = Object.keys(LIB_ICONS);
const LIB_MAX_BYTES = 250 * 1024 * 1024;
// historyJob: a book of Session History clicked while the Library is open (GET /library/jobs/<id>)
// seriesFilter: '' every book, '-' those in no series, else a series id (its books by number)
const libBooksState = { data: null, page: 0, scope: 'all', filter: '', uploading: false, historyJob: null,
  seriesFilter: '', editing: null };
const LIB_CARRY_KEY = 'bookapp_library_carry_series';

function _libSize(bytes) {
  const b = Number(bytes) || 0;
  if (b >= 1024 * 1024 * 1024) return `${(b / 1024 ** 3).toLocaleString('el-GR', { maximumFractionDigits: 1 })} GB`;
  if (b >= 1024 * 1024) return `${(b / 1024 ** 2).toLocaleString('el-GR', { maximumFractionDigits: 1 })} MB`;
  return `${Math.max(1, Math.round(b / 1024)).toLocaleString('el-GR')} KB`;
}

function _libExt(name) {
  const dot = String(name || '').lastIndexOf('.');
  return dot > 0 ? String(name).slice(dot + 1).toLowerCase() : '';
}

async function refreshLibraryBooks() {
  try {
    const res = await fetch(`${API}/library/books?scope=${encodeURIComponent(libBooksState.scope)}`);
    if (!res.ok) throw new Error(await parseApiError(res, 'Η φόρτωση της Βιβλιοθήκης απέτυχε'));
    libBooksState.data = await res.json();
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  renderLibraryBooks();
}

function _libUsage(d) {
  const used = _libSize(d.used_bytes);
  const text = document.getElementById('lib-usage-text');
  const track = document.getElementById('lib-usage-track');
  const bar = document.getElementById('lib-usage-bar');
  if (d.quota_bytes == null) {
    if (text) text.textContent = `Χρησιμοποιείτε ${used} · χωρίς όριο`;
    if (track) track.hidden = true;
    return;
  }
  const pct = Math.min(100, Math.round((Number(d.used_bytes) || 0) / Math.max(1, Number(d.quota_bytes)) * 100));
  if (text) text.textContent = `Χρησιμοποιείτε ${used} από ${_libSize(d.quota_bytes)}`;
  if (track) track.hidden = false;
  if (bar) {
    bar.style.width = `${pct}%`;
    if (bar.classList) {
      if (pct >= 90) bar.classList.add('full'); else bar.classList.remove('full');
    }
  }
}

function _libMatches(b, words) {
  const hay = `${b.title || ''} ${b.author || ''} ${b.file_name || ''}`.toLocaleLowerCase('el-GR');
  return words.every((w) => hay.includes(w));
}

function renderLibraryBooks() {
  const d = libBooksState.data;
  const list = document.getElementById('lib-list');
  if (!d || !list) return;
  _libUsage(d);
  const admin = document.getElementById('lib-admin');
  if (admin) admin.hidden = !(d.admin && d.accounts);
  const quota = document.getElementById('lib-quota-mb');
  if (quota && d.quota_mb != null && document.activeElement !== quota) quota.value = String(d.quota_mb);
  const scope = document.getElementById('lib-scope');
  if (scope) scope.value = libBooksState.scope;
  const carry = document.getElementById('lib-carry-series');
  if (carry) carry.checked = libraryCarriesSeries();
  const books = Array.isArray(d.books) ? d.books : [];
  _libSeriesFilter(books);
  const words = libBooksState.filter.toLocaleLowerCase('el-GR').split(/\s+/).filter(Boolean);
  let shown = words.length ? books.filter((b) => _libMatches(b, words)) : books;
  const sf = libBooksState.seriesFilter;
  if (sf === '-') shown = shown.filter((b) => !b.series_id);
  else if (sf) {  // one series: its books by their number
    shown = shown.filter((b) => b.series_id === sf).sort((a, b) => (a.series_number ?? 1e9) - (b.series_number ?? 1e9)
      || String(a.title || '').localeCompare(String(b.title || ''), 'el'));
  }
  const count = document.getElementById('lib-count');
  if (count) count.textContent = books.length === 1 ? '1 βιβλίο' : `${books.length} βιβλία`;
  const size = libraryPageSize();
  const pages = Math.max(1, Math.ceil(shown.length / size));
  libBooksState.page = Math.min(Math.max(libBooksState.page, 0), pages - 1);
  const pageBooks = shown.slice(libBooksState.page * size, (libBooksState.page + 1) * size);
  if (!books.length) {
    list.innerHTML = '<p class="lib-empty">Η Βιβλιοθήκη είναι άδεια. Ρίξτε εδώ πάνω βιβλία για να τα κρατήσετε.</p>';
  } else if (!shown.length) {
    list.innerHTML = '<p class="lib-empty">Κανένα βιβλίο δεν ταιριάζει στην αναζήτηση.</p>';
  } else {
    list.innerHTML = pageBooks.map((b) => _libBookHtml(b, d)).join('');
  }
  _libPager(shown.length, pages);
}

function _libBookHtml(b, d) {
  const id = escHtml(b.id);
  const fmt = String(b.format || '').toUpperCase();
  // the words in spans of their own, so the interface language switches them (not the user's name)
  const owner = (d.admin && d.accounts && !b.mine && b.owner)
    ? ` · 👤 ${b.owner_name ? `<span translate="no">${escHtml(b.owner_name)}</span>` : '<span>(διαγραμμένος χρήστης)</span>'}` : '';
  const when = b.added_at ? new Date(Number(b.added_at) * 1000).toLocaleDateString('el-GR') : '';
  const meta = [fmt, _libSize(b.size), b.language ? escHtml(String(b.language)) : '', when].filter(Boolean).join(' · ')
    + (b.source === 'translation' ? ' · <span>από μετάφραση</span>' : '') + owner;
  const shelf = b.series_id && b.series_name
    ? `<div class="lib-book-series">📚 <span translate="no">${escHtml(b.series_name)}</span>${_libNumber(b.series_number)}</div>` : '';
  const h = b.series_hint;
  const hint = h && h.name
    // the text in one span: the row's gap goes between it and the buttons, never inside «…»
    ? `<div class="lib-book-hint"><span class="lib-hint-text">💡 <span>Προτεινόμενη σειρά:</span> «<span translate="no">${escHtml(h.name)}</span>»${_libNumber(h.number)}`
      + `${h.series_id ? '' : ' <span>(νέα σειρά)</span>'}</span>`
      + ` <button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="acceptLibraryHint(this.dataset.id)" title="Το βιβλίο μπαίνει σε αυτή τη σειρά">✓ Ναι</button>`
      + ` <button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="dismissLibraryHint(this.dataset.id)" title="Η πρόταση ξεχνιέται">✕ Όχι</button></div>`
    : '';
  const author = b.author ? `<div class="lib-book-author" translate="no">${escHtml(b.author)}</div>` : '';
  const tr = b.translatable
    ? `<button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="sendLibraryBook(this.dataset.id, 'tr')" title="Ένα αντίγραφο ανεβαίνει στη Μετάφραση"><span class="lib-wide">🌐 Αποστολή για μετάφραση</span><span class="lib-narrow">🌐 Μετάφραση</span></button>`
    : `<button type="button" class="btn-sm btn-outline" disabled title="Μεταφράζονται PDF, DOCX, EPUB, CBZ και CBR"><span class="lib-wide">🌐 Αποστολή για μετάφραση</span><span class="lib-narrow">🌐 Μετάφραση</span></button>`;
  const ab = b.narratable
    ? `<button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="sendLibraryBook(this.dataset.id, 'ab')" title="Ένα αντίγραφο ανεβαίνει στο Audiobook"><span class="lib-wide">🎧 Δημιουργία audiobook</span><span class="lib-narrow">🎧 Audiobook</span></button>`
    : `<button type="button" class="btn-sm btn-outline" disabled title="Audiobook γίνεται από PDF, DOCX και EPUB"><span class="lib-wide">🎧 Δημιουργία audiobook</span><span class="lib-narrow">🎧 Audiobook</span></button>`;
  return `<div class="lib-book" data-id="${id}">`
    + `<span class="lib-book-icon" aria-hidden="true">${LIB_ICONS[b.format] || '📄'}</span>`
    + '<div class="lib-book-info">'
    + `<div class="lib-book-title" translate="no">${escHtml(b.title || b.file_name || '')}</div>${author}`
    + `${shelf}<div class="lib-book-meta">${meta}</div>${hint}`
    + '<div class="lib-book-actions">'
    + `<button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="downloadLibraryBook(this.dataset.id)">⬇️ Λήψη</button>`
    + tr + ab
    + `<button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="editLibraryBook(this.dataset.id)" title="Τίτλος, συγγραφέας και σειρά, όπως τα δείχνουν οι εφαρμογές e-reader">✏️ Στοιχεία</button>`
    + `<button type="button" class="btn-sm btn-outline lib-delete" data-id="${id}" onclick="deleteLibraryBook(this.dataset.id)">🗑️ Διαγραφή</button>`
    + '</div></div></div>';
}

// " #3", " #2.5", '' for none
function _libNumber(n) {
  return n == null || n === '' ? '' : ` #${String(n).replace('.', ',')}`;
}

// The series list above the books: every series their books are in (shown only when there is one)
function _libSeriesFilter(books) {
  const select = document.getElementById('lib-series-filter');
  if (!select) return;
  const named = new Map();  // id -> label (an administrator sees two users' series of one name with their owner)
  books.forEach((b) => { if (b.series_id && b.series_name) named.set(b.series_id, [b.series_name, b.owner_name || '']); });
  const counts = {};
  named.forEach(([name]) => { counts[name] = (counts[name] || 0) + 1; });
  named.forEach((v, sid) => named.set(sid, counts[v[0]] > 1 && v[1] ? `${v[0]} · ${v[1]}` : v[0]));
  if (libBooksState.seriesFilter && libBooksState.seriesFilter !== '-' && !named.has(libBooksState.seriesFilter)) {
    libBooksState.seriesFilter = '';
  }
  const options = [...named.entries()].sort((a, b) => a[1].localeCompare(b[1], 'el'))
    .map(([sid, name]) => `<option value="${escHtml(sid)}" translate="no">📚 ${escHtml(name)}</option>`).join('');
  select.innerHTML = '<option value="">Όλα τα βιβλία</option><option value="-">Χωρίς σειρά</option>' + options;
  select.value = libBooksState.seriesFilter;
  select.hidden = named.size === 0;
}

function librarySeriesFilterChanged(value) {
  libBooksState.seriesFilter = String(value || '');
  libBooksState.page = 0;
  renderLibraryBooks();
}

// How many books a page: 10, or the size the user picked (kept in the browser)
function libraryPageSize() {
  try {
    const n = Number(localStorage.getItem(LIB_SIZE_KEY));
    return LIB_PAGE_SIZES.includes(n) ? n : LIB_PAGE_SIZE;
  } catch (_) {
    return LIB_PAGE_SIZE;
  }
}

function libraryPageSizeChanged(value) {
  const n = Number(value);
  if (!LIB_PAGE_SIZES.includes(n)) return;
  const firstShown = libBooksState.page * libraryPageSize();
  try {
    if (n === LIB_PAGE_SIZE) localStorage.removeItem(LIB_SIZE_KEY); else localStorage.setItem(LIB_SIZE_KEY, String(n));
  } catch (_) {}
  libBooksState.page = Math.floor(firstShown / n);  // the book at the top stays on the page shown
  renderLibraryBooks();
}

// ‹ Προηγούμενη · Σελίδα 1 από 3 · Επόμενη › and the page size, when there are more books than the smallest page
function _libPager(total, pages) {
  const pager = document.getElementById('lib-pager');
  if (!pager) return;
  if (pages <= 1 && total <= LIB_PAGE_SIZES[0]) {
    pager.hidden = true;
    pager.innerHTML = '';
    return;
  }
  const first = libBooksState.page === 0;
  const last = libBooksState.page >= pages - 1;
  const size = libraryPageSize();
  const sizes = `<select class="form-select-sm lib-page-size" onchange="libraryPageSizeChanged(this.value)" aria-label="Βιβλία ανά σελίδα">`
    + LIB_PAGE_SIZES.map((n) => `<option value="${n}"${n === size ? ' selected' : ''}>${n} ανά σελίδα</option>`).join('')
    + '</select>';
  pager.hidden = false;
  pager.innerHTML = (pages > 1
    ? `<button type="button" class="history-tool-btn history-page-btn" onclick="goLibraryPage(-1)"${first ? ' disabled' : ''} aria-label="Προηγούμενη σελίδα">‹ Προηγούμενη</button>`
      + `<span class="history-page-info" aria-live="polite">Σελίδα ${libBooksState.page + 1} από ${pages} · ${total} βιβλία</span>`
      + `<button type="button" class="history-tool-btn history-page-btn" onclick="goLibraryPage(1)"${last ? ' disabled' : ''} aria-label="Επόμενη σελίδα">Επόμενη ›</button>`
    : `<span class="history-page-info">${total} βιβλία</span>`) + sizes;
}

function goLibraryPage(step) {
  libBooksState.page += Number(step) || 0;
  renderLibraryBooks();
}

function libraryFilterChanged(value) {
  libBooksState.filter = String(value || '');
  libBooksState.page = 0;
  renderLibraryBooks();
}

function libraryScopeChanged(value) {
  libBooksState.scope = value === 'mine' ? 'mine' : 'all';
  libBooksState.page = 0;
  refreshLibraryBooks();
}

function _libBook(id) {
  return ((libBooksState.data && libBooksState.data.books) || []).find((b) => b.id === id) || null;
}

// ── Upload: one request per book, one after the other ──

function handleLibraryDrop(e) {
  e.preventDefault();
  e.stopPropagation();
  const zone = document.getElementById('lib-upload-zone');
  if (zone && zone.classList) zone.classList.remove('dragover');
  uploadLibraryFiles(Array.from(e.dataTransfer?.files || []));
}

function handleLibraryFileSelect(e) {
  const files = Array.from(e.target.files || []);
  try { e.target.value = ''; } catch (_) {}
  uploadLibraryFiles(files);
}

async function uploadLibraryFiles(files) {
  if (!files.length) return;
  if (libBooksState.uploading) {
    toast('Περιμένετε να τελειώσει το ανέβασμα που γίνεται.', 'info');
    return;
  }
  libBooksState.uploading = true;
  const status = document.getElementById('lib-upload-status');
  const errors = [];
  let added = 0;
  try {
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      const ext = _libExt(file.name);
      if (!LIB_FORMATS.includes(ext)) {
        errors.push(`Η μορφή «${ext || 'χωρίς επέκταση'}» του «${file.name}» δεν μπαίνει στη Βιβλιοθήκη.`);
        continue;
      }
      if (file.size > LIB_MAX_BYTES) {
        errors.push(`Το «${file.name}» είναι μεγαλύτερο από 250 MB.`);
        continue;
      }
      if (status) status.textContent = `Ανέβασμα ${i + 1} από ${files.length}: ${file.name}…`;
      const form = new FormData();
      form.append('file', file, file.name);
      try {
        const res = await fetch(`${API}/library/books`, { method: 'POST', body: form });
        if (!res.ok) throw new Error(await parseApiError(res, 'Το ανέβασμα απέτυχε'));
        added += 1;
      } catch (err) {
        errors.push(err.message);
      }
    }
  } finally {
    libBooksState.uploading = false;
    if (status) status.textContent = errors.length ? `⚠️ ${errors.join(' ')}` : '';
  }
  if (added) toast(added === 1 ? '✅ 1 βιβλίο μπήκε στη Βιβλιοθήκη.' : `✅ ${added} βιβλία μπήκαν στη Βιβλιοθήκη.`, 'success');
  if (errors.length && !added) toast(`❌ ${errors[0]}`, 'error');
  libBooksState.page = 0;
  await refreshLibraryBooks();
}

// ── One book ──

function downloadLibraryBook(id) {
  const book = _libBook(id);
  if (!book) return;
  saveFile(`${API}/library/books/${encodeURIComponent(id)}/file`, book.file_name || 'book');
}

// ✏️ The details: title, author, series (one of the book owner's 📚 Σειρές, or a new one) and number
function editLibraryBook(id) {
  const book = _libBook(id);
  const box = document.getElementById('lib-edit');
  if (!book || !box) return;
  libBooksState.editing = id;
  document.getElementById('lib-edit-name').textContent = book.file_name || book.title || '';
  document.getElementById('lib-edit-title').value = book.title || '';
  document.getElementById('lib-edit-author').value = book.author || '';
  const shelves = ((libBooksState.data && libBooksState.data.series) || {})[book.owner || ''] || [];
  const select = document.getElementById('lib-edit-series');
  select.innerHTML = '<option value="">— Καμία σειρά —</option>'
    + shelves.map((x) => `<option value="${escHtml(x.id)}" translate="no">${escHtml(x.name)}</option>`).join('')
    + '<option value="__new">➕ Νέα σειρά…</option>';
  select.value = book.series_id && shelves.some((x) => x.id === book.series_id) ? book.series_id : '';
  document.getElementById('lib-edit-series-new').value = '';
  // a text field: "2,5" and "2.5" both (a number field empties a decimal comma in some browsers, silently)
  document.getElementById('lib-edit-number').value = book.series_number == null ? '' : String(book.series_number).replace('.', ',');
  libraryEditSeriesChanged();
  box.hidden = false;
  if (typeof box.scrollIntoView === 'function') box.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function libraryEditSeriesChanged() {
  const value = document.getElementById('lib-edit-series')?.value || '';
  const name = document.getElementById('lib-edit-series-new');
  if (name) name.hidden = value !== '__new';
  const number = document.getElementById('lib-edit-number');
  if (number) number.disabled = value === '';
}

function closeLibraryEdit() {
  libBooksState.editing = null;
  const box = document.getElementById('lib-edit');
  if (box) box.hidden = true;
}

async function saveLibraryEdit() {
  const id = libBooksState.editing;
  if (!id) return;
  const title = document.getElementById('lib-edit-title').value.trim();
  if (!title) {
    toast('Γράψτε έναν τίτλο.', 'error');
    return;
  }
  const body = { title, author: document.getElementById('lib-edit-author').value.trim() };
  const chosen = document.getElementById('lib-edit-series').value;
  const raw = String(document.getElementById('lib-edit-number').value || '').trim().replace(',', '.');
  const number = raw === '' ? null : Number(raw);
  if (chosen === '__new') {
    const name = document.getElementById('lib-edit-series-new').value.trim();
    if (!name) {
      toast('Γράψτε το όνομα της νέας σειράς.', 'error');
      return;
    }
    body.series_name = name;
  } else {
    body.series_id = chosen || null;
  }
  if (chosen && number !== null && !(number >= 0 && number <= 9999)) {
    toast('Γράψτε τον αριθμό του βιβλίου στη σειρά (από 0 έως 9999, π.χ. 3 ή 2,5).', 'error');
    return;
  }
  body.series_number = chosen ? number : null;
  try {
    const res = await fetch(`${API}/library/books/${encodeURIComponent(id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η αλλαγή απέτυχε'));
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  closeLibraryEdit();
  await refreshLibraryBooks();
}

// 💡 A suggested series: ✓ puts the book in it (a new one is made by name), ✕ forgets the suggestion
async function acceptLibraryHint(id) {
  const book = _libBook(id);
  const h = book && book.series_hint;
  if (!h) return;
  const body = h.series_id ? { series_id: h.series_id } : { series_name: h.name };
  body.series_number = h.number ?? null;
  await _libPut(id, body);
}

async function dismissLibraryHint(id) {
  await _libPut(id, { dismiss_hint: true });
}

async function _libPut(id, body) {
  try {
    const res = await fetch(`${API}/library/books/${encodeURIComponent(id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η αλλαγή απέτυχε'));
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  await refreshLibraryBooks();
}

// 🌐 / 🎧 carry the book's series to the new job (switched off in the Library card)
function libraryCarriesSeries() {
  try {
    return localStorage.getItem(LIB_CARRY_KEY) !== '0';
  } catch (_) {
    return true;
  }
}

function setLibraryCarrySeries(on) {
  try {
    if (on) localStorage.removeItem(LIB_CARRY_KEY); else localStorage.setItem(LIB_CARRY_KEY, '0');
  } catch (_) {}
}

async function deleteLibraryBook(id) {
  const book = _libBook(id);
  if (!book) return;
  if (!window.confirm(`Να διαγραφεί το «${book.title}» από τη Βιβλιοθήκη; Δεν αναιρείται.`)) return;
  try {
    const res = await fetch(`${API}/library/books/${encodeURIComponent(id)}`, { method: 'DELETE' });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η διαγραφή απέτυχε'));
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  toast('🗑️ Το βιβλίο διαγράφηκε από τη Βιβλιοθήκη.', 'info');
  await refreshLibraryBooks();
}

// 🌐 / 🎧: a copy of the book is uploaded to that tab as a file chosen there would be (its format and language are
// checked there, as for any upload); the book stays in the Library
async function sendLibraryBook(id, prefix) {
  const book = _libBook(id);
  if (!book) return;
  if (prefix === 'tr' && !book.translatable) return;
  if (prefix === 'ab' && !book.narratable) return;
  toast(`Φόρτωση του «${book.title}»…`, 'info');
  let file;
  try {
    const res = await fetch(`${API}/library/books/${encodeURIComponent(id)}/file`);
    if (!res.ok) throw new Error(await parseApiError(res, 'Η λήψη του βιβλίου απέτυχε'));
    const blob = await res.blob();
    file = new File([blob], book.file_name || `book.${book.format}`, { type: book.media_type || blob.type || '' });
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  switchTab(prefix === 'ab' ? 'audiobook' : 'translate');
  await processFile(file, prefix);
  // the new job in the book's series (its own: an administrator's job never goes in another user's series)
  const jobId = state[prefix] && state[prefix].file === file ? state[prefix].jobId : null;
  if (!jobId || !book.series_id || !book.mine || !libraryCarriesSeries()) return;
  try {
    const number = Number(book.series_number);
    const res = await fetch(`${API}/jobs/${encodeURIComponent(jobId)}/series`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ series_id: book.series_id, position: number >= 1 ? Math.round(number) : null }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η σειρά δεν αποθηκεύτηκε'));
    toast(`📚 Και στη σειρά «${book.series_name}».`, 'info');
    if (prefix === 'tr' && typeof refreshBookSeries === 'function') refreshBookSeries();
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
  }
}

async function saveLibraryQuota() {
  const input = document.getElementById('lib-quota-mb');
  const value = parseInt(input?.value, 10);
  if (!(value >= 1)) {
    toast('Γράψτε το όριο σε MB (ακέραιος αριθμός).', 'error');
    return;
  }
  try {
    const res = await fetch(`${API}/library/quota`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ quota_mb: value }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η αποθήκευση του ορίου απέτυχε'));
    const data = await res.json();
    toast(`💾 Το όριο αποθηκεύτηκε: ${data.quota_mb} MB ανά χρήστη.`, 'success');
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  await refreshLibraryBooks();
}

// ── 🕑 A book of Session History clicked while the Library is open: its original, or its translation ──

const LIB_FORMAT_LABELS = { epub: 'EPUB', pdf: 'PDF', docx: 'DOCX', txt: 'TXT', cbz: 'CBZ' };

async function offerHistoryJobToLibrary(jobId, fileName) {
  const box = document.getElementById('lib-from-history');
  if (!box || !jobId) return false;
  let info;
  try {
    const res = await fetch(`${API}/library/jobs/${encodeURIComponent(jobId)}`);
    if (!res.ok) throw new Error(await parseApiError(res, 'Η φόρτωση από το Ιστορικό απέτυχε'));
    info = await res.json();
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return false;
  }
  libBooksState.historyJob = info;
  document.getElementById('lib-from-history-name').textContent = info.file_name || fileName || '';
  const original = document.getElementById('lib-add-original');
  if (original) {
    original.disabled = !info.original;
    original.title = info.original ? 'Το αρχείο που ανεβάσατε, όπως είναι'
      : 'Το πρωτότυπο αρχείο δεν βρέθηκε ή η μορφή του δεν μπαίνει στη Βιβλιοθήκη';
  }
  const tr = document.getElementById('lib-from-history-tr');
  if (tr) tr.hidden = !info.translated;
  const select = document.getElementById('lib-history-format');
  if (select) {
    select.innerHTML = (info.formats || []).map((f) => `<option value="${escHtml(f)}">${escHtml(LIB_FORMAT_LABELS[f] || f.toUpperCase())}</option>`).join('');
  }
  const note = document.getElementById('lib-from-history-note');
  if (note) {
    note.textContent = info.translated ? 'Διαλέξτε τι μπαίνει στη Βιβλιοθήκη: το πρωτότυπο ή η μετάφρασή του.'
      : 'Το βιβλίο δεν έχει ακόμη μετάφραση: μπαίνει το πρωτότυπο.';
  }
  box.hidden = false;
  if (typeof box.scrollIntoView === 'function') box.scrollIntoView({ behavior: 'smooth', block: 'center' });
  return true;
}

function closeLibraryFromHistory() {
  libBooksState.historyJob = null;
  const box = document.getElementById('lib-from-history');
  if (box) box.hidden = true;
}

async function addHistoryJobToLibrary(kind) {
  const info = libBooksState.historyJob;
  if (!info) return;
  const body = { job_id: info.job_id, kind: kind === 'translation' ? 'translation' : 'original' };
  if (body.kind === 'translation') body.format = document.getElementById('lib-history-format')?.value || 'epub';
  try {
    const res = await fetch(`${API}/library/books/from-job`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η προσθήκη στη Βιβλιοθήκη απέτυχε'));
    const data = await res.json();
    toast(`🏛️ Μπήκε στη Βιβλιοθήκη: «${data.book.title}».`, 'success');
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  closeLibraryFromHistory();
  libBooksState.page = 0;
  await refreshLibraryBooks();
}

// ── 🏛️ The book loaded in the Translation tab, as it is (its original), into the Library ──

async function addLoadedFileToLibrary() {
  const jobId = state.tr.jobId;
  if (!jobId) {  // still uploading: the server has no file yet
    toast('Περιμένετε να ανέβει το αρχείο.', 'info');
    return;
  }
  const btn = document.getElementById('tr-file-library-btn');
  if (btn) btn.disabled = true;
  try {
    const res = await fetch(`${API}/library/books/from-job`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: jobId, kind: 'original' }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η προσθήκη στη Βιβλιοθήκη απέτυχε'));
    const data = await res.json();
    toast(`🏛️ Μπήκε στη Βιβλιοθήκη: «${data.book.title}».`, 'success');
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
  } finally {
    if (btn) btn.disabled = false;
  }
}

// ── 🏛️ A finished translation into the Library, on request (the Translation tab's result card) ──

async function addTranslationToLibrary() {
  const jobId = state.tr.jobId;
  if (!jobId) return;
  if (state.tr.status === 'running') {
    toast('⏳ Περιμένετε να ολοκληρωθεί η μετάφραση.', 'info');
    return;
  }
  const format = document.getElementById('tr-output-format')?.value || 'epub';
  const layout = document.getElementById('tr-layout-mode')?.value || 'standard';
  const btn = document.getElementById('tr-library-btn');
  if (btn) btn.disabled = true;
  try {
    const res = await fetch(`${API}/library/books/from-job`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: jobId, format, layout }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η προσθήκη στη Βιβλιοθήκη απέτυχε'));
    const data = await res.json();
    toast(`🏛️ Μπήκε στη Βιβλιοθήκη: «${data.book.title}».`, 'success');
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
  } finally {
    if (btn) btn.disabled = false;
  }
}
