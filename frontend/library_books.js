/* library_books.js — 🏛️ Βιβλιοθήκη: each user's own e-books, kept as they are (any language, any e-book format), to
   download and to read from the e-reader catalogue (backend/library_books.py, endpoints /api/library/books*). A book
   goes to translation or to an audiobook only on request: a copy is then uploaded to that tab as any file is (its
   format and language checked there). Loaded after app.js, insights.js and library.js; uses their globals (API, toast,
   escHtml, parseApiError, saveFile, switchTab, processFile, state). */
'use strict';

const LIB_PAGE_SIZE = 10;
const LIB_ICONS = { epub: '📗', pdf: '📕', mobi: '📘', azw3: '📘', azw: '📘', fb2: '📙', cbz: '🖼️', cbr: '🖼️',
  djvu: '📜', docx: '📄', rtf: '📄', txt: '📃' };
const LIB_FORMATS = Object.keys(LIB_ICONS);
const LIB_MAX_BYTES = 250 * 1024 * 1024;
// historyJob: a book of Session History clicked while the Library is open (GET /library/jobs/<id>)
const libBooksState = { data: null, page: 0, scope: 'all', filter: '', uploading: false, historyJob: null };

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
  const books = Array.isArray(d.books) ? d.books : [];
  const words = libBooksState.filter.toLocaleLowerCase('el-GR').split(/\s+/).filter(Boolean);
  const shown = words.length ? books.filter((b) => _libMatches(b, words)) : books;
  const count = document.getElementById('lib-count');
  if (count) count.textContent = books.length === 1 ? '1 βιβλίο' : `${books.length} βιβλία`;
  const pages = Math.max(1, Math.ceil(shown.length / LIB_PAGE_SIZE));
  libBooksState.page = Math.min(Math.max(libBooksState.page, 0), pages - 1);
  const pageBooks = shown.slice(libBooksState.page * LIB_PAGE_SIZE, (libBooksState.page + 1) * LIB_PAGE_SIZE);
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
  const author = b.author ? `<div class="lib-book-author" translate="no">${escHtml(b.author)}</div>` : '';
  const tr = b.translatable
    ? `<button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="sendLibraryBook(this.dataset.id, 'tr')" title="Ένα αντίγραφο ανεβαίνει στη Μετάφραση">🌐 Αποστολή για μετάφραση</button>`
    : `<button type="button" class="btn-sm btn-outline" disabled title="Μεταφράζονται PDF, DOCX, EPUB, CBZ και CBR">🌐 Αποστολή για μετάφραση</button>`;
  const ab = b.narratable
    ? `<button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="sendLibraryBook(this.dataset.id, 'ab')" title="Ένα αντίγραφο ανεβαίνει στο Audiobook">🎧 Δημιουργία audiobook</button>`
    : `<button type="button" class="btn-sm btn-outline" disabled title="Audiobook γίνεται από PDF, DOCX και EPUB">🎧 Δημιουργία audiobook</button>`;
  return `<div class="lib-book" data-id="${id}">`
    + `<span class="lib-book-icon" aria-hidden="true">${LIB_ICONS[b.format] || '📄'}</span>`
    + '<div class="lib-book-info">'
    + `<div class="lib-book-title" translate="no">${escHtml(b.title || b.file_name || '')}</div>${author}`
    + `<div class="lib-book-meta">${meta}</div>`
    + '<div class="lib-book-actions">'
    + `<button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="downloadLibraryBook(this.dataset.id)">⬇️ Λήψη</button>`
    + tr + ab
    + `<button type="button" class="btn-sm btn-outline" data-id="${id}" onclick="editLibraryBook(this.dataset.id)" title="Τίτλος και συγγραφέας, όπως τα δείχνουν οι εφαρμογές e-reader">✏️ Στοιχεία</button>`
    + `<button type="button" class="btn-sm btn-outline lib-delete" data-id="${id}" onclick="deleteLibraryBook(this.dataset.id)">🗑️ Διαγραφή</button>`
    + '</div></div></div>';
}

function _libPager(total, pages) {
  const pager = document.getElementById('lib-pager');
  if (!pager) return;
  if (pages <= 1) {
    pager.hidden = true;
    pager.innerHTML = '';
    return;
  }
  const first = libBooksState.page === 0;
  const last = libBooksState.page >= pages - 1;
  pager.hidden = false;
  pager.innerHTML = `<button type="button" class="history-tool-btn history-page-btn" onclick="goLibraryPage(-1)"${first ? ' disabled' : ''} aria-label="Προηγούμενη σελίδα">‹ Προηγούμενη</button>`
    + `<span class="history-page-info" aria-live="polite">Σελίδα ${libBooksState.page + 1} από ${pages} · ${total} βιβλία</span>`
    + `<button type="button" class="history-tool-btn history-page-btn" onclick="goLibraryPage(1)"${last ? ' disabled' : ''} aria-label="Επόμενη σελίδα">Επόμενη ›</button>`;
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

async function editLibraryBook(id) {
  const book = _libBook(id);
  if (!book) return;
  const title = window.prompt('Τίτλος του βιβλίου:', book.title || '');
  if (title === null) return;
  const author = window.prompt('Συγγραφέας (κενό: κανένας):', book.author || '');
  if (author === null) return;
  try {
    const res = await fetch(`${API}/library/books/${encodeURIComponent(id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, author }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η αλλαγή απέτυχε'));
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  await refreshLibraryBooks();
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
