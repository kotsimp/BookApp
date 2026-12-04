/* 💾 Storage (administrators; everyone without user accounts): the disk, each user's originals, translations,
   audiobooks and Library, what belongs to no one, and the translation cache with its limits (backend/housekeeping.py).
   Loaded after app.js; uses its globals (API, toast, escHtml, parseApiError). */
'use strict';

function _storeSize(bytes) {
  const b = Number(bytes) || 0;
  if (b <= 0) return '—';
  if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toLocaleString('el-GR', { maximumFractionDigits: 1 })} GB`;
  if (b >= 1024 ** 2) return `${(b / 1024 ** 2).toLocaleString('el-GR', { maximumFractionDigits: 1 })} MB`;
  return `${Math.max(1, Math.round(b / 1024)).toLocaleString('el-GR')} KB`;
}

function _storeDate(ts) {
  if (!ts) return '—';
  try {
    return new Date(ts * 1000).toLocaleDateString('el-GR');
  } catch (_) {
    return '—';
  }
}

async function openStorageModal() {
  const modal = document.getElementById('storage-modal');
  if (!modal) return;
  modal.style.display = 'flex';
  await refreshStorage();
}

function closeStorageModal() {
  const modal = document.getElementById('storage-modal');
  if (modal) modal.style.display = 'none';
}

async function refreshStorage() {
  const disk = document.getElementById('storage-disk');
  if (disk) disk.textContent = 'Φόρτωση…';
  try {
    const res = await fetch(`${API}/admin/storage`);
    if (!res.ok) throw new Error(await parseApiError(res, 'Η φόρτωση του χώρου απέτυχε'));
    renderStorage(await res.json());
  } catch (err) {
    if (disk) disk.textContent = `❌ ${err.message}`;
  }
}

function renderStorage(data) {
  const d = data || {};
  const disk = document.getElementById('storage-disk');
  if (disk) {
    const k = d.disk || {};
    disk.textContent = k.total
      ? `Δίσκος: ελεύθερα ${_storeSize(k.free)} από ${_storeSize(k.total)} · το BookApp πιάνει ${_storeSize(d.app_total)}.`
      : `Το BookApp πιάνει ${_storeSize(d.app_total)}.`;
  }
  const table = document.getElementById('storage-users');
  if (table) {
    const users = Array.isArray(d.users) ? d.users : [];
    const labels = { everyone: 'Όλα τα βιβλία', admins: '(διαχειριστές)', deleted: '(διαγραμμένος χρήστης)' };
    // a user's name stays as it is; the page's own words switch language
    const who = (u) => (u.kind === 'user' ? `<span translate="no">${escHtml(u.user)}</span>`
      : escHtml(labels[u.kind] || labels.everyone));
    const head = '<thead><tr><th>Χρήστης</th><th>Εργασίες</th><th>Πρωτότυπα</th><th>Μεταφράσεις</th>'
      + '<th>Audiobooks</th><th>Βιβλιοθήκη</th><th>Σύνολο</th></tr></thead>';
    const body = users.length
      ? users.map((u) => `<tr><td>${who(u)}</td>`
        + `<td>${Number(u.jobs) || 0}</td><td>${_storeSize(u.originals)}</td><td>${_storeSize(u.translations)}</td>`
        + `<td>${_storeSize(u.audiobooks)}</td><td>${_storeSize(u.library)}</td>`
        + `<td><strong>${_storeSize(u.total)}</strong></td></tr>`).join('')
      : '<tr><td colspan="7">Κανένα βιβλίο ακόμη.</td></tr>';
    table.innerHTML = `${head}<tbody>${body}</tbody>`;
  }
  const other = document.getElementById('storage-other');
  if (other) {
    const o = d.other || {};
    // each its own element: the page's translation reads a '·' between sentences as the Greek ';'
    other.innerHTML = [
      `Βάση δεδομένων: ${_storeSize(o.database)}`,
      `Book Insights σειρών: ${_storeSize(o.series_insights)}`,
      `Αντίγραφα ασφαλείας: ${_storeSize(o.backups)}`,
      `Αρχεία χωρίς εργασία: ${_storeSize(o.leftovers)}`,
      `Πρόχειρα αρχεία: ${_storeSize(o.scratch)}`,
    ].map((t) => `<span>${escHtml(t)}</span>`).join(' · ');
  }
  renderCacheState(d.cache || {});
}

function renderCacheState(cache) {
  const c = cache || {};
  const line = document.getElementById('storage-cache');
  if (line) {
    line.textContent = c.entries
      ? `${Number(c.entries).toLocaleString('el-GR')} καταχωρίσεις · ${_storeSize(c.bytes)} · η παλαιότερη χρήση: ${_storeDate(c.oldest_use)}.`
      : 'Η μνήμη μεταφράσεων είναι άδεια.';
  }
  const limits = c.limits || {};
  const days = document.getElementById('cache-max-days');
  if (days && document.activeElement !== days && limits.max_days != null) days.value = String(limits.max_days);
  const mb = document.getElementById('cache-max-mb');
  if (mb && document.activeElement !== mb && limits.max_mb != null) mb.value = String(limits.max_mb);
  const last = document.getElementById('storage-last');
  if (last) {
    const l = c.last_cleanup || {};
    last.textContent = l.at
      ? `Τελευταίος καθαρισμός: ${_storeDate(l.at)} · αφαιρέθηκαν ${Number(l.removed_entries) || 0} καταχωρίσεις.`
      : '';
  }
}

async function saveCacheLimits() {
  const days = parseInt(document.getElementById('cache-max-days')?.value, 10);
  const mb = parseInt(document.getElementById('cache-max-mb')?.value, 10);
  if (!(days >= 0) || !(mb >= 0)) {
    toast('Γράψτε τα όρια ως ακέραιους αριθμούς (0 = χωρίς όριο).', 'error');
    return;
  }
  try {
    const res = await fetch(`${API}/admin/cache`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ max_days: days, max_mb: mb }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Η αποθήκευση των ορίων απέτυχε'));
    const data = await res.json();
    const l = data.limits || {};
    toast(`💾 Τα όρια αποθηκεύτηκαν: ${l.max_days} ημέρες, ${l.max_mb} MB.`, 'success');
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
  }
}

async function cleanCacheNow(everything) {
  if (everything && !window.confirm('Να αδειάσει όλη η μνήμη μεταφράσεων; Τα βιβλία μένουν· μια νέα μετάφραση απλώς ξαναζητά τα αιτήματά της.')) return;
  try {
    const res = await fetch(`${API}/admin/cache/clean`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ all: Boolean(everything) }),
    });
    if (!res.ok) throw new Error(await parseApiError(res, 'Ο καθαρισμός απέτυχε'));
    const r = await res.json();
    const n = Number(r.removed_entries) || 0;
    const freed = Math.max(0, (Number(r.before?.bytes) || 0) - (Number(r.after?.bytes) || 0));
    toast(n ? `🧹 Αφαιρέθηκαν ${n} καταχωρίσεις (${_storeSize(freed)}).`
      : '🧹 Τίποτα για αφαίρεση: η μνήμη μεταφράσεων είναι μέσα στα όριά της.', 'success');
    if (n && !r.reclaimed) toast('Ο χώρος θα επιστραφεί στον δίσκο στον επόμενο αυτόματο καθαρισμό, όταν δεν τρέχει καμία εργασία.', 'info');
  } catch (err) {
    toast(`❌ ${err.message}`, 'error');
    return;
  }
  await refreshStorage();
}
