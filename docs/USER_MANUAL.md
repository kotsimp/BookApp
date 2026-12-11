# 📖 User Manual
### AI Book Companion · DocTranslate & AudioBook

Welcome to the **AI Book Companion** (DocTranslate & AudioBook) user guide. This application allows you to translate documents between English, Greek, French, German, Spanish, Italian, Portuguese and Russian (in any direction) while preserving original formatting, create professional-grade audiobooks in MP3 and M4B formats using natural Microsoft Edge neural voices, and get to know every book through summaries, characters and questions (Book Insights). The page's title reads **AI Book Companion**, with *DocTranslate & AudioBook · AI translation, audiobooks and book insights* under it (in Greek on the Greek page: *DocTranslate & AudioBook · Μετάφραση με AI, ηχητικά βιβλία και ανάλυση βιβλίων*).

---

## 📑 Table of Contents
1. [Accessing the Application](#1-accessing-the-application)
   - [On a Phone](#-on-a-phone)
   - [Help: Guide & FAQ](#-help-guide--faq)
   - [Light by Day, Dark at Night](#---light-by-day-dark-at-night)
   - [Devices: E-reader Catalogue](#-devices-e-reader-catalogue)
   - [Reading-Position Sync (KOReader, Readest)](#-reading-position-sync-koreader-readest)
   - [Signing In & Your Account](#-signing-in--your-account)
   - [Managing Users (Administrators)](#-managing-users-administrators)
   - [Disk Space (Administrators)](#-disk-space-administrators)
   - [What Uses Gemini (AI Tokens) and What Is Free](#-what-uses-gemini-ai-tokens-and-what-is-free)
   - [Claude and OpenAI: Optional Paid AI Engines](#-claude-and-openai-optional-paid-ai-engines)
   - [New AI Models and Voices, by Themselves](#-new-ai-models-and-voices-by-themselves)
2. [Operating Modes: Basic Mode vs Advanced Mode](#2-operating-modes-basic-mode-vs-advanced-mode)
3. [Document Translation](#3-document-translation)
   - [Supported File Formats](#supported-file-formats)
   - [Languages: French, German, Spanish, Italian, Portuguese, Russian](#-languages-french-german-spanish-italian-portuguese-russian)
   - [Graphic Novels, Comics & Manga (RTL)](#-graphic-novels-comics--manga-rtl)
   - [Scanned PDFs (Page Images Only)](#-scanned-pdfs-page-images-only)
   - [Gemini Request Estimate](#-gemini-request-estimate)
   - [Sample First: Translate a Few Pages](#-sample-first-translate-a-few-pages)
   - [Auto-Genre & Document Style Detection](#-auto-genre--document-style-detection)
   - [Automatic Greek Editorial Typography](#-automatic-greek-editorial-typography--scripted-sanitization-pass)
   - [Step-by-Step Translation Guide](#step-by-step-translation-guide)
   - [Output Format Selection](#step-by-step-translation-guide)
   - [Document Layout Styles](#step-by-step-translation-guide)
   - [Book Cover Image Management](#step-by-step-translation-guide)
   - [Gemini Quota Handling Choice & Free Mode](#step-by-step-translation-guide)
   - [Instant On-Demand Export Without Retranslating](#-instant-on-demand-export-without-retranslating)
   - [Bilingual Edition](#-bilingual-edition)
   - [Distraction-Free "Read Now" Reader View](#-distraction-free-read-now-reader-view)
   - [Smart Resume Banner](#-smart-resume-banner)
   - [Live ETA, Speed & Hybrid Engine Badge](#-live-eta-speed--hybrid-engine-badge)
   - [In-Browser Review & Edit](#-in-browser-review--edit)
   - [Gemini AI Polish & Proofreading](#-gemini-ai-polish--proofreading)
   - [Gemini Multi-Key API Pool & Auto-Failover](#-gemini-multi-key-api-pool--auto-failover)
   - [Categorized Custom Glossary](#-categorized-custom-glossary)
   - [The Glossary Learns From Your Translations](#-the-glossary-learns-from-your-translations)
   - [Book Series: the Same Names in Every Book](#-book-series-the-same-names-in-every-book)
   - [A "Characters" Page in the EPUB](#-a-characters-page-in-the-epub)
   - [In-Place Layout & Style Preservation](#in-place-layout--style-preservation)
   - [Automatic Final Quality Check](#-automatic-final-quality-check-final-output-refinement)
4. [Audiobook Generation](#4-audiobook-generation)
   - [Available Neural Voices & Live Auditions](#available-neural-voices--live-auditions)
   - [Multi-Voice Dramatization](#-multi-voice-dramatization)
   - [M4B Export & Embedded Cover Art](#-m4b-export--embedded-cover-art)
   - [Step-by-Step Audiobook Guide](#step-by-step-audiobook-guide)
   - [Direct Conversion: Send to Audiobook](#direct-conversion-send-to-audiobook)
   - [Narration Styles, Speed & Pitch Tuning](#-narration-styles-speed--pitch-tuning)
   - [AI Polish for Spoken Audio](#-ai-polish-for-spoken-audio)
   - [Built-In Pro Audiobook Player](#-built-in-pro-audiobook-player)
   - [Reading Along](#-reading-along)
   - [Understanding Progress: "Audio Parts" vs "Pages"](#understanding-progress-audio-parts-vs-pages)
5. [Book Insights: Summaries, Synopses & Audio](#5-book-insights-summaries-synopses--audio)
   - [The Book at a Glance](#-the-book-at-a-glance)
   - [More About the Book](#-more-about-the-book)
   - [No Spoilers: Only What You Have Read](#-no-spoilers-only-what-you-have-read)
   - [The Relationship Map](#-the-relationship-map)
   - [Vocabulary and Anki Cards](#-vocabulary-and-anki-cards)
   - [Previously in the Series](#-previously-in-the-series)
   - [Ask the Book](#-ask-the-book)
   - [A Whole Series](#-a-whole-series)
6. [Session History & Task Management](#6-session-history--task-management)
   - [The Library (Βιβλιοθήκη)](#-the-library-βιβλιοθήκη)
   - [Search in Every Book](#-search-in-every-book)
   - [Backup & Restore](#-backup--restore)
7. [Frequently Asked Questions & Troubleshooting](#7-frequently-asked-questions--troubleshooting)

---

## 1. Accessing the Application

Open your modern web browser (Google Chrome, Microsoft Edge, Mozilla Firefox, Brave, or Safari) and navigate to:
👉 **[http://localhost:8000](http://localhost:8000)** *(the web interface also adapts automatically to `http://127.0.0.1:8000` or your local network LAN IP)*

If BookApp runs on a server or a Synology NAS, open the address your administrator gives you, for example `http://10.9.251.250:2000`. Installing it is described step by step in the [Administrator Manual, section 3](ADMIN_MANUAL.md#3-step-by-step-installation): on an Ubuntu server, a Synology NAS or a Windows computer, each with or without Docker.

You will see the main user interface:
* **At the top right:** 💾 Disk space (administrators), **ΕΛ | EN**, 🔄 Refresh and ☀️ / 🌙 Theme (with user accounts also 👤 your name, 👥 Users and 🚪 Sign out).
* **The four tabs**, in the first row of the tab bar: 🌐 **Translate Document**, 🎧 **Generate Audiobook**, 💡 **Book Insights** and 🏛️ **Library**.
* **The tools**, in a smaller row under a thin line: 📚 **Glossary**, 📲 **Devices**, ❓ **Help** and 🔑 **AI engine & API keys** (with your keys' status).

### 📱 On a Phone
BookApp fits a phone's screen (from 320 px), so the work starts on the first screen instead of under the title:
* The top bar shows its icons only (💾, ΕΛ | EN, 🔄, ☀️ / 🌙); hold or hover a button to see its name. The title stays, the badge and the long description do not (they are on a computer's screen).
* Each tab shows its icon over its name; 📚 Glossary, 📲 Devices and ❓ Help are in a row under the tabs, 🔑 with its key status in a row of its own.
* Windows (keys, Help, Devices, the Glossary…) take nearly the whole screen, so more of them shows at once.
* In Session History a book's name may take two lines, and **⬇️ Έτοιμο** goes under it.

### 🌐 Interface Language: Ελληνικά / English
The **ΕΛ | EN** switch at the top right (next to Refresh and Theme, and on the sign-in page) shows the whole interface in Greek or in English: menus, tabs, buttons, settings, tooltips, notifications, a job's progress steps, its final notes and error messages. The choice is remembered in your browser. The first time, BookApp follows your browser's language. Each person sees their own choice, also on a shared server.
* Your books, file names, glossary terms and the reader's text are never translated by the switch.
* Product and format names stay as they are in both languages (AI Polish, Smart Batch Queue, Gemini, PDF, EPUB…), and so do technical details quoted inside a message (an HTTP code, a model's error text).

### ❓ Help: Guide & FAQ
The **❓ Help** button in the tab bar opens a short guide, with a **📑 Contents** list at the top that jumps to each section and each group of questions (⬆ next to a heading goes back to it) (translation, audiobooks, Book Insights, Gemini keys, what uses Gemini and what is free, Claude and OpenAI) and answers to frequently asked questions: whether you need a Gemini key, why a translation can take hours, what happens when the daily Gemini limit runs out, whether several keys from one Google account help, what survives closing the page or a server restart, how accurate the time left is, what Maximum quality does, trying a few pages first, asking questions about a book, reading on an e-reader, translating a scanned PDF (no OCR needed, but a Gemini key is), names translated inconsistently, where your files go, a forgotten password, the iPhone home screen and an old look after an update. It shows in the interface language (ΕΛ | EN). Close it with ✕, Esc or a click outside.

### ☀️ / 🌙 Light by Day, Dark at Night
The interface is light from sunrise to sunset and dark at night, by itself (the times follow the date; on Greek time they are those of Athens). The **Theme** button at the top right still switches it whenever you like: your choice holds until the next sunrise or sunset, and then the automatic theme takes over again. Hover over the button to see until when your choice lasts.

### 📲 Devices: E-reader Catalogue
The **📲 Συσκευές** button in the tab bar opens the link for your reading devices. With user accounts, each user has their own.

**📚 E-reader catalogue (OPDS).** Reading apps such as **KOReader**, **Moon+ Reader**, **Librera** or **Panels** (comics) list your finished translations and download them directly.
1. Press **🔗 Νέος σύνδεσμος** and copy the link (`http://<server>:8000/opds/…/`).
2. In the reading app, add it as an OPDS catalogue (KOReader: *Search → OPDS catalog → +*; Moon+ Reader: *My Shelf → Net Library → Add*).
* **Folders above the books.** The catalogue lists every book, newest first, as it always has. Above them, folders appear when they hold something:
  * **Σειρές · Series**: one folder per series (📚 Series in Session History), its books in their order, numbered (*1. …, 2. …*). A series with no finished translation is left out.
  * **Διαβάζω τώρα · Reading now**: the books KOReader or Readest synced a position for (see [Reading-Position Sync](#-reading-position-sync-koreader-readest)), the one read last first, with how far you are (*37% · …*). A book read to the end (98% or more) leaves it.
  * **Πρόσφατα · Recent**: in a library of more than 30 books, the 30 finished or changed most recently.
  * **Βιβλιοθήκη · Library**: every book of your 🏛️ Library (see [The Library](#-the-library-βιβλιοθήκη)), each in its own format. The books you uploaded to the Library are also on the first page, after your translations; a translation you put in the Library is there as a translation already, so it is only in this folder. Inside it, above the books, one folder per series your Library books are in, its books by their number (*1. …, 2. …*).

  The downloads in a folder are the same as on the first page. A reading app that does not show folders still lists every book as before.
* **What the catalogue shows: your translations and the Library, or the Library only.** Under the link, *Ο κατάλογος δείχνει* offers **Τις μεταφράσεις μου και τη Βιβλιοθήκη** (the default, as above) or **Μόνο τη Βιβλιοθήκη**: then the reading app lists only what you put in the 🏛️ Library (its series folders, then every book in it, translations you added there too), and none of Session History's translations, nor the Series, Reading now and Recent folders. Choose it to keep the device to a list you curate; Session History stays your workspace. Each user chooses for their own catalogue, and a new link keeps the choice.
* **A book you deleted still shows on the reader:** the catalogue stops listing a job deleted with **✕** at once (refresh it in the reading app). What stays is the copy the reading app downloaded before: KOReader keeps it in its folder, Readest in its library. BookApp cannot delete files on your devices (the sync server only syncs reading positions), so delete it in the reading app. A book you also put in the 🏛️ Library stays in the Library's folder until you delete it there.
* Books offer **EPUB**, **PDF** and **Δίγλωσσο EPUB** (the bilingual edition); comics offer **CBZ**, **EPUB** (a picture per page) and **PDF**. Files are made on demand, as the app's own downloads are; a comic's EPUB and CBZ are made in advance when the catalogue is opened, so the download starts at once. Their pages keep the scan's own sharpness (up to 2,560 pixels on the long side), about 1.2 MB a page: a comic of 150 pages is about 180 MB.
* **The reading app shows PDF or CBZ greyed out, or says the catalogue offers the book only in formats it cannot open:** that app does not open those formats (several iPhone reading apps open only EPUB; KOReader itself runs on Kindle, Kobo, PocketBook, Android and computers, not on the iPhone). Choose **EPUB**, also for comics (a picture per page). On an iPhone you can also download the book in BookApp and choose **Books** in the Share sheet (Apple Books opens PDF and EPUB), or use a reading app that adds OPDS catalogues and opens PDF and CBZ (comic readers such as Panels or Chunky, or KyBook 3).
* **Readest shows only EPUB:** it offers EPUB on its main button and the other formats (PDF, CBZ, the bilingual EPUB) under the small **▾** next to it (*More formats*). An older Readest without the ▾ shows EPUB only: update it from the App Store.
* **A download stays on "Downloading…":** some reading apps check a link before downloading it; the catalogue now answers that check (it used to refuse it, and such an app waited for ever). If an iPhone app still waits while Readest downloads the same book, the app may refuse plain `http://` downloads: use the server's `https://` address in the catalogue link if you have one, or Readest. Also: a comic's EPUB used to be made far larger than its scans (4–7.5 MB a page, 600 MB or more for a long comic), and while a comic's files were being made (when the catalogue opens) the server sent everything else, downloads too, at a crawl. Comic files are now made at the scan's own size, about a quarter of that, by a separate process that does not slow the server: open the catalogue, wait a minute while they are made, then download. A book (not a comic) downloads in seconds; if one stays on "Downloading…", check that the e-reader reaches the server (the same address works in its browser).
* The link is secret: whoever has it sees your books, so don't share it. It is shown only when made; a new link stops the old one, and **🗑️ Κατάργηση** stops it for good.
* If you opened BookApp as `localhost`, put the server's network address (e.g. `192.168.1.10`) in its place on the e-reader. The e-reader must reach the server (same network, or through your HTTPS address).

### 🔄 Reading-Position Sync (KOReader, Readest)
BookApp is also a sync server for **KOReader** and **Readest**: they send it where you stopped in each book, and you carry on from the same place on another device (a Kobo at home, the phone on the bus). BookApp then knows how far you have read: Session History shows **📍 42%** on the book, and Book Insights writes **🧭 Η ιστορία ως τώρα** up to there with one click.
1. In **📲 Συσκευές → 🔄 Συγχρονισμός θέσης ανάγνωσης**, press **🔑 Νέος κωδικός συγχρονισμού**. You see three things to copy: the **server** (`http://<server>:8000/kosync`), your **user name** (your BookApp one; with user accounts off, any name) and the **sync password**. The password shows only now; a new one stops the old one, and **🗑️ Κατάργηση** stops syncing.
2. **KOReader:** open a book, then the tools menu (🔧) → **Progress sync** → **Custom sync server**, enter the server address, then **Login** with the user name and the password. Choose when it syncs (for example on every page turn, or when the book is closed) in the same menu.
3. **Readest:** in its settings, **KOReader Sync**: enter the same server, user name and password.

**Which address to enter.** The sync server is part of BookApp, so its address is **the address you open BookApp with in the browser, with `/kosync` at the end**, for example `http://192.168.1.10:8000/kosync`.
* **The easiest way:** open BookApp in the browser with the server's address (not `localhost`) and press **🔑 Νέος κωδικός συγχρονισμού** in **📲 Συσκευές**: the **Διακομιστής** box shows the full address to enter, next to the user name and the password. Opened as `localhost`, the window says so: put the server's network address in its place.
* **The server's IP address:** on the Ubuntu server, the command `hostname -I` (the first address, e.g. `192.168.1.x`); on a Synology, **Control Panel → Network → Network Interface**.
* **The port:** 8000, or the `BOOKAPP_PORT` you set in the `.env` file next to `docker-compose.yml`. `docker ps` shows it too: `0.0.0.0:2000->8000` means port 2000.
* **With HTTPS** through a reverse proxy: your own address, e.g. `https://books.example.com/kosync`.
* **Before trying:** the server must have the update that brought the sync server (`git pull && docker compose up -d --build`); before it, `/kosync` does not exist. The e-reader must reach the server: on the same network, or through your HTTPS address.
* **Which books:** those you downloaded from BookApp, from the e-reader catalogue or with a download button, while signed in as yourself (with user accounts, the books you download count for your own sync password). KOReader recognises a book by a fingerprint of its file (or of its file name, if you chose that in KOReader); BookApp notes the fingerprint of every file it hands out. Positions in other books are synced between your devices too, but BookApp cannot show them with a book.
* **The story so far:** in Book Insights (Advanced Mode, **🔎 Περισσότερα για το βιβλίο**), a book with a synced position shows **📍 Έχετε διαβάσει 42% (σελίδα 120).** and the button **📍 Από τη θέση ανάγνωσης**, which puts that page (an EPUB: chapter) in the box; then press **🧭 Ανακεφαλαίωση**. The page is worked out from how much of the book's text lies before your position, so it can be a page or two off.
* KOReader's **Register** is not needed: the account is the one in BookApp. (Register with the same name and password simply succeeds.)
* The reading device must reach the server, as for the catalogue. Readest in a web browser needs the server's `https://` address.

### 🔐 Signing In & Your Account

If your administrator has switched on user accounts, BookApp first shows a sign-in page:
* **Username and password** are given to you by an administrator. The first password is **temporary**: right after signing in you choose your own (at least 10 characters; a phrase of a few words is ideal).
* **Να παραμείνω συνδεδεμένος/η** (ticked by default) keeps you signed in on that device for 60 days, and every visit starts the 60 days again. If you use BookApp regularly, you stay signed in until you press **🚪 Αποσύνδεση**. Untick it on a shared computer: you are then signed out when the browser closes.
* **👤 your name** (top right, in one row with 👥 Users, 🚪 Sign out, ΕΛ | EN, Refresh and Theme; on a phone the buttons show their icons only, above the title) shows your role, your last sign-in and your Gemini use today, and lets you **change your password**. Changing it signs you out on your other devices.
* **Forgot your password?** Ask an administrator to reset it; you get a new temporary password.
* **5 wrong passwords** pause sign-in to that account for 15 minutes.
* **Privacy between users:** you see only your own jobs in Session History, the batch queue and everywhere else. The shared settings (such as the default of the final quality check) are managed by the administrators.
* **Your own Gemini API keys:** add them under **🔑 Μηχανή AI & κλειδιά API** (*AI engine & API keys*), as described in [Gemini Multi-Key API Pool](#-gemini-multi-key-api-pool--auto-failover). They are yours alone: only you see them (masked), only your own jobs use them, and nobody else, not even an administrator, can see or use them. They are deleted with your account. Without keys of your own, your jobs use the free translation engines. When your keys reach their daily limit, only your jobs wait; other users' jobs go on with their own keys. **Gemini use today** in the 👤 menu and in the key window counts your keys only.

### 👥 Managing Users (Administrators)

Administrators see the **👥 Χρήστες** button next to their name:
* **Create a user:** type a username, choose *Χρήστης* or *Διαχειριστής* and press **➕ Δημιουργία**. Leave the password field empty to get a temporary password, shown once with a **📋 Αντιγραφή κωδικού** button. Give it to the person; they choose their own at the first sign-in. The button copies also when BookApp is opened over plain `http://` (for example `http://192.168.1.10:8000`), where browsers offer no clipboard to web pages; if a browser still refuses, the password is selected so that Ctrl+C (or a long press) copies it.
* **⭐ Κάνε διαχειριστή:** the user gets exactly your rights (users, settings, all jobs). Gemini API keys are not among them: every user, administrators too, has their own, and nobody sees another person's keys. **⬇️ Αφαίρεση δικαιωμάτων διαχειριστή** turns an administrator back into a user.
* **🔑 Επαναφορά κωδικού:** a new temporary password; the user is signed out everywhere. On your own row it is **🔑 Αλλαγή κωδικού** instead, which opens **👤 Ο λογαριασμός μου** (a temporary password for yourself signed you out at once, and the new password was gone with the page).
* **⏸️ Απενεργοποίηση / ✅ Ενεργοποίηση:** blocks or restores sign-in; disabling signs the user out at once.
* **🚪 Αποσύνδεση παντού:** ends all of the user's sessions (for example, a lost phone). On your own row: **🚪 Αποσύνδεση από τις άλλες συσκευές**, which keeps the page you are on.
* **🗑️ Διαγραφή:** you choose whether the user's jobs are transferred to you or deleted with their files.
* There is always at least one active administrator: the app refuses to demote, disable or delete the last one, and you cannot disable or delete your own account.
* **Session History** has a filter for administrators: *Οι εργασίες μου* (default, including jobs from before accounts were switched on), *Όλοι οι χρήστες*, or one user. With the filter on someone else's jobs, **🗑️ Clear All** deletes only those.
* **📜 Ιστορικό ενεργειών διαχείρισης** at the bottom lists who created, promoted, reset, disabled or deleted which account.

### 💾 Disk Space (Administrators)

**💾 Χώρος** (a button at the top right, next to ΕΛ / EN; administrators, and everyone in an app without user
accounts) shows what the server keeps:
* **The disk:** how much is free, and how much BookApp takes.
* **Per user:** jobs, originals, translations, audiobooks and 🏛️ Library, the largest first. *(διαχειριστές)* are the
  administrators' jobs (and those from before accounts were switched on). Books are **never deleted automatically**:
  only their users delete them (✕ or Clear All in Session History).
* **The rest:** the database, series Book Insights, backups (deleted a day after they were made), files of deleted jobs
  and scratch files.
* **🧠 Translation memory (cache):** the AI's answers kept so that a translation made again does not ask for them
  again (that is why translating a book again goes quickly and costs few requests). It holds no books. Once a day, when
  no job is running, BookApp removes the entries of older app versions, entries **not used for 180 days**, and above
  **500 MB** the least recently used ones; then it gives the room back to the disk. Change the two limits here (0 = no
  limit), clean now with **🧹 Καθαρισμός τώρα**, or empty it with **🗑️ Άδειασμα** (a translation made later then asks
  all its requests again).
* **The server's log** (Docker) keeps at most 100 MB.

### 🪙 What Uses Gemini (AI Tokens) and What Is Free
Everything that uses Google Gemini runs on **your own keys** and counts toward their free daily limit: Google counts requests per model per day, and tokens (pieces of text) per minute. **Gemini σήμερα** (*Gemini today*) in the 👤 menu and in the 🔑 key window shows your requests and tokens of the day; administrators see every user's in 👥 Users. Everything else in BookApp never touches your keys or your limit.

If you pick **Claude** or **OpenAI** as the AI engine (see the next section), every ✅ row below runs on that engine instead, with your key for it, and **each request is charged** to your account with that company; comics still use Gemini. The ❌ rows stay free either way.

| Feature | Uses Gemini? | How much, and what to know |
|---|---|---|
| Translation with **✨ AI Polish (Gemini)**, or **✨ Μετάφραση βιβλίου με AI (1 κλικ)** in Basic Mode | ✅ Yes | One request per group of pages (a DOCX or EPUB kept in its own format: per group of paragraphs), and one or two at the start for the book's names and terms. The line above Start estimates the number ([Gemini Request Estimate](#-gemini-request-estimate)). |
| **🏆 Μέγιστη ποιότητα** (*Maximum quality*) | ✅ Yes | A second pass over the whole book with the full models: about as many requests again. |
| **✨ AI Polish** of a text, or of a finished translation in **✏️ Έλεγχος & διόρθωση** | ✅ Yes | One request per group of pages. |
| **✨ AI Polish για εκφώνηση** in the audiobook | ✅ Yes | The text is polished for listening before the voices read it. |
| Comics | ✅ Partly | Balloons drawn inside the picture are read by **Gemini Vision**, 3 pages per request. Balloons with real text are translated by the free engine; with a key Gemini also polishes their dialogue. Without a key, pages whose balloons are only pictures stay untranslated, and the job lists them. |
| Scanned PDF (page images only) | ✅ Yes | **Gemini Vision** reads every page once (one request per page). The text is kept, so translation, audiobook and Book Insights do not read it again. |
| **💡 Book Insights**: summaries and synopses, 👥 characters & terms, 📑 chapter by chapter, one chapter in detail, 🧭 the story so far, characters so far, back-cover blurb, quotes, study guide, timeline, 🕸️ relationship map, 🗂️ vocabulary, 📚 previously in the series | ✅ Yes | Each result is kept with the book and shown again without a request. *Previously in the series* may first make a synopsis of an earlier book. |
| **💬 Ρωτήστε το βιβλίο** (*Ask the book*) | ✅ Yes | One large request per question; a long book first needs one small request for search words. The same question asked again comes from the cache. |
| **📚 Ολόκληρη η σειρά** (*a whole series* in Book Insights): its summary, synopsis, characters, timeline, map, the series so far, questions | ✅ Yes | Built from each book's own results: a book that lacks one gets it first (as if asked there, kept with it), so the first time a long series takes many requests and later ones few. Summary, synopsis and the series so far: one more request; characters, timeline and map: none more (merged on the server). A question: one large request. |
| The free translation **when Google refuses** and you have a key | ✅ Only then | Gemini translates those parts instead; the finished job says which engine translated. Without a key: MyMemory, then a clear message. |
| Free translation (Google's free web service, MyMemory) | ❌ No | Free online services; MyMemory has a daily limit of its own. |
| Audiobook voices (Microsoft Edge neural voices), two voices, MP3 / M4B with chapters and cover | ❌ No | Free; they need an internet connection. |
| **🎧 Δημιουργία ήχου** of a Book Insights result | ❌ No | The same Edge voices. |
| **📊 Το βιβλίο με μια ματιά** (*The book at a glance*) | ❌ No | Counted on the server from the text. |
| **🏛️ Βιβλιοθήκη** (*the Library*): uploads, downloads, the e-reader catalogue | ❌ No | Kept as they are. A copy sent to translation or to an audiobook uses what those tabs use. |
| Genre and language detection, the Gemini request estimate | ❌ No | |
| **🔍 Τελικός αυτόματος έλεγχος ποιότητας** and the Greek typography pass | ❌ No | Corrections made on the server. |
| Glossary, its suggestions, the names of a book series, the EPUB's 👥 Characters page | ❌ No | The Characters page is built from 👥 Characters & terms you already made (that list used Gemini once). |
| **✏️ Έλεγχος & διόρθωση**, the bilingual edition, the reader, every download and export (PDF, DOCX, EPUB, TXT, MP3, M4B) | ❌ No | |
| 🔎 Search in every book, the e-reader catalogue, reading-position sync, 📲 devices, 💾 backup and restore, user accounts | ❌ No | |
| Anything already made | ❌ No | Text translated before, an insight already made, a question already asked: given again from the cache and counted as *cached*, not as a request. |

### 💳 Claude and OpenAI: Optional Paid AI Engines
Gemini is free and stays the default. If you have a key for **Claude** (Anthropic) or **OpenAI**, you can use it instead,
for every AI feature: translation with AI, Maximum quality, AI Polish, the audiobook's AI Polish for spoken audio,
reading scanned pages, Book Insights and the questions to the book.

**💳 Claude and OpenAI charge your own account for every request**: each group of pages of a translation, each Book
Insights result, each question. BookApp never switches to them by itself, and says so wherever they work.

1. Open **🔑** (the window is now called **🔑 Μηχανή AI & κλειδιά API**). At the top, under **🤖 Μηχανή AI**, choose
   **Claude (Anthropic)** or **OpenAI** (marked **💳 επί πληρωμή**).
2. Paste your key (from [Anthropic](https://console.anthropic.com/settings/keys) or
   [OpenAI](https://platform.openai.com/api-keys)) and choose the model; each one shows its price per million tokens.
   **🔍 Έλεγχος κλειδιού (δωρεάν)** asks the company whether it accepts the key, without any charge.
3. Press **💾 Αποθήκευση μηχανής AI**. A 💳 notice confirms the engine.

**💳 A monthly spending limit.** Under the engines, **Μηνιαίο όριο δαπάνης για Claude και OpenAI** takes the most a month
may cost you, in US dollars, for both engines together (empty or 0: no limit), saved with **💾 Αποθήκευση μηχανής AI**.
Next to it: what this month cost so far (*Αυτόν τον μήνα: $3.20 από $25.00.*, in red once it is reached). The
translation estimate warns when a job may not fit in what is left. Once the month reaches the limit, BookApp sends no
more paid requests until the next month or until you raise it: a job that is running stops with the reason, and Gemini
(free) still works. The few requests already on their way when the limit is reached still finish, so a month can end a
few cents above it. With user accounts, each user sets their own. It counts BookApp's requests only: a limit in your
Anthropic or OpenAI account protects you everywhere.

| Engine | Models (price per million tokens, input / output) | Default |
|---|---|---|
| Claude (Anthropic) | Opus 5.5 ($4 / $20), Sonnet 5.5 ($2 / $10), Haiku 5.5 ($0.10 / $0.50) | Opus 5.5 |
| OpenAI | GPT-6.2 Astra ($8 / $40), GPT-6.2 Sol ($2 / $10), GPT-6.1 Terra ($1 / $5), GPT-6 Luna ($0.10 / $0.50) | GPT-6.2 Astra |

Prices are as the companies published them on 1 December 2026; the **Τιμές ↗** links show the current ones. Claude
Haiku 5.5 costs more for a request whose input is above 100,000 tokens ($0.50 / $2.50), and the OpenAI models above
272,000 tokens (for example GPT-6.2 Astra $16 / $60); BookApp counts those prices when a request is that long (a whole
book sent with one question can be).

**🧪 The real cost, measured.** How many tokens a page really takes depends on the model, on Greek or English, and on
how much the model "thinks" (billed as output too), so BookApp measures it instead of guessing:
* Every real request to a paid engine (a translation, a Book Insights result, a question) adds what it sent and what
  it was billed to the measurements of that model. Only totals are kept (characters, tokens, dollars), never the text.
* **🧪 Δοκιμή πραγματικού κόστους** (under each paid engine in 🔑) sends **one real request**: a page of a novel,
  translated into Greek with your key and model. It first asks you, with its price (a few cents with Opus 5.5 or
  GPT-6.2 Astra, a fraction of a cent with Haiku 5.5 or GPT-6 Luna), then shows what it really cost (for example
  *✅ Real cost: $0.0213 for 1 request (2,100 input tokens, 2,400 output). Translating 100 pages: about $8.10–$11.40.*).
  Save the key and the model first.
* Under the model, **📏** says what 100 pages cost: *📏 Μετρημένο* (measured, with the number of real requests) or
  *📏 Πρόχειρα* (rough, before any request of that model was measured).
* The estimate above Start uses the measurements: it ends with *📏 Από N πραγματικά αιτήματα* (from N real requests),
  or *📏 Πρόχειρη εκτίμηση* (a rough estimate, with a wider range) until there are some. A sample translation of a few
  pages also measures, so the whole book's estimate after it is close to what it will cost.

**What you see while a paid engine is picked:**
* The top bar shows **💳 Claude Opus 5.5** (or the engine you picked) instead of the Gemini keys' state.
* A 💳 note next to the translation's Start, the audiobook, Book Insights and **💬 Ρωτήστε το βιβλίο** says which engine
  runs and that each request is charged.
* The estimate above Start gives the requests and **the cost in dollars**, from the measured real cost when there is one (a narrower range) or a rough one before (see 🧪 above).
* When a job ends, or stops, a 💳 notice gives its requests, tokens and cost; Book Insights results show it in their
  details. **👤** shows today's spend (and the administrators see each user's in **👥**).
* Answers already made come from the cache, free, as with Gemini.

**Good to know:**
* **Comics always use Gemini** (it marks where each balloon is on the page). With a paid engine picked, comics use your
  Gemini key, or the free engine for balloons with real text.
* The free translation (Google, MyMemory) never switches to a paid engine.
* **The batch queue keeps the engine each document was queued with.** Documents queued while Gemini was picked stay on
  Gemini (and wait for its daily limit to renew) even if you pick Claude or OpenAI afterwards, so a queue you filled
  earlier is never charged. A document queued with a paid engine runs on it only if that engine is still picked when
  its turn comes: switching back to **✨ Gemini** also stops the charges for what is still waiting in the queue. To move
  a queued document to the paid engine, add it to the queue again after picking the engine.
* With user accounts, the engine, the keys and the model are **yours alone**, like the Gemini keys, and are deleted with
  the account. Nobody else sees them, not even masked.
* If the company refuses the key, your account has no credit, or a spending or request limit is reached, the job stops
  with a message that says what happened and what to do (for example *💳 Your Anthropic account has no credit left…*).
  It is not retried by itself, since each retry would cost.
* To go back, choose **✨ Gemini** and save. Emptying a paid key's field and saving removes the key.

---

### 🆕 New AI Models and Voices, by Themselves
Once a day BookApp looks for new Gemini models and new Microsoft voices, and keeps itself current:
* A **newer Gemini model** that answers with your keys is used first, for translations, Book Insights and comics.
* **New Microsoft voices** of the eight languages appear in the voice choice of their language, after they have read a test sentence.
* **Failed or obsolete ones are dropped:** a model Google no longer offers or that keeps failing, a voice Microsoft withdrew or that refuses to speak. A voice you had chosen is then read by another voice of its language; the last voice of a language always stays.

A banner at the top, **🆕 Τα μοντέλα AI και οι φωνές ενημερώθηκαν**, lists what changed until you close it with **✕**. Model changes are shown to administrators (to everyone without user accounts). Nothing to set up.

## 2. Operating Modes: Basic Mode vs Advanced Mode

Directly above the main tabs is the global mode switcher:

```text
[ ⚡ Basic Mode (1-Click AI) ]   [ ⚙️ Advanced Mode (Full Control) ]
```

Your selection is saved automatically in browser `localStorage` and persists across sessions.

### ⚡ Basic Mode (Default — 1-Click AI)
Designed for maximum ease of use and zero cognitive load:
* **AI Enabled by Default:** Both Translation and Audiobook generation have AI Polish automatically enabled for literary fluidity and natural phrasing.
* **1-Click Translation:**
  * Drop your file (PDF, DOCX, EPUB, Comic). Its language is recognised: an English, French, German, Spanish, Italian, Portuguese or Russian book is translated into Greek, a Greek one into English.
  * **Automatic Output Format Matching:** The output format is automatically matched to your input document (`.pdf` ➔ PDF, `.docx` ➔ DOCX, `.epub` ➔ EPUB, `.cbz/.cbr` ➔ Comic).
  * **Auto-Genre Detection & Application:** The engine analyzes the text and automatically applies the optimal style (e.g. Literary fiction with dialogue dashes `—`), immediately showing `✓ Auto-applied` without requiring any manual clicks.
  * Click **`✨ Translate Book with AI (1-Click)`**.
* **1-Click Audiobook:**
  * Automatically preselects the natural Greek voice **Nestoras Neural** at the ideal literary pacing (-12% speed).
  * Click **`🎧 Generate Audiobook with AI (1-Click)`**.
* **1-Click Insights:** the summary, the synopsis and **💬 Ρωτήστε το βιβλίο**; the other Book Insights are in Advanced Mode.
* **Clean Interface:** Granular options (format pickers, layout selectors, speed/pitch fine-tune sliders, multi-voice grids) are hidden to maintain focus.

### ⚙️ Advanced Mode (Full Control)
For users who require granular configuration over every parameter:
* Language direction: the language of the book and of the translation, from the languages you turned on (**🌍 Γλώσσες**).
* Manual export format selection (PDF, DOCX, EPUB, CBZ, CBR, TXT).
* Document layout styles (Standard, Literature/E-Reader, Comic/Graphic Novel).
* Manga reading direction (Right-to-Left / RTL).
* Book cover image upload, preview, and removal.
* Gemini quota exhaustion routing choice (Wait for Reset with live timer vs Auto-Fallback to Free model).
* Full neural voice grid, narration style dropdown, speed sliders (-30% to +30%), and pitch sliders (-4Hz to +4Hz).
* Multi-Voice Dramatization with separate narrator and dialogue voices.

---

## 3. Document Translation

### Supported File Formats
* 📄 **PDF** (`.pdf`) — Digital PDF documents and Graphic Novels / Scanned PDFs
* 📘 **Word** (`.docx`) — Modern Microsoft Word documents
* 📗 **EPUB** (`.epub`) — Reflowable and Fixed-Layout E-books
* 🎨 **CBZ / CBR / ZIP** (`.cbz`, `.cbr`, `.zip`) — Digital Comic Books and Manga
* 📝 **TXT** (`.txt`) — Plain text files

*(Note: Legacy `.doc` files should first be opened in Microsoft Word and saved as `.docx`).*

### 🌍 Languages: French, German, Spanish, Italian, Portuguese, Russian
Besides English and Greek, BookApp translates from and into **French, German, Spanish, Italian, Portuguese and Russian**,
in any direction (French → Greek, Spanish → French, Portuguese → Russian…), and makes audiobooks in all eight.

**Turning languages on.** The language choices show only the languages you turned on: English and Greek until you choose,
so nothing changes until you want it to. Press **🌍 Γλώσσες** (next to *Κατεύθυνση μετάφρασης* and next to *Γλώσσα ήχου*),
tick the languages you want (at least two) and press **💾 Αποθήκευση**. The choice is kept on the server: with user
accounts it is yours alone and follows you to every device; without accounts it is the server's one setting.

**Recognised on upload.** A book's language is recognised when you upload it, in every tab (Book Insights too):
* **A book in a language BookApp does not support** (Dutch, Polish, Swedish, Turkish, Ukrainian, Bulgarian, Arabic,
  Chinese…) **is not loaded**: a message says so, and nothing of it stays on the server (in a batch, such files are
  listed under the queue with the others not loaded). BookApp refuses a book only on clear evidence (another alphabet,
  another language's most frequent words or letters); a PDF whose text cannot be read properly is still loaded (the AI
  translation reads such pages from their image). Languages very close to Spanish, Portuguese, Italian or French
  (Galician, Occitan, Corsican, Asturian…) may not be recognised as foreign.
* **A book in one of the eight languages that you have not turned on** asks: *Το «…» είναι στα Γαλλικά, που δεν είναι
  ενεργοποιημένα στις γλώσσες σας. Να ενεργοποιηθούν τα Γαλλικά και να φορτωθεί το βιβλίο;* **OK** turns the language
  on (as in 🌍) and loads the book; **Cancel** does not load it. In a batch you are asked once per language.
* A language you turn off is no longer kept chosen anywhere: a translation target that was in it goes back to Greek
  (English for a Greek book).
* Basic Mode: a book in any of the languages is translated into **Greek** (a Greek book into English).
* Advanced Mode: the book's language becomes the source and the translation language you chose stays (French → English
  if English was chosen). Choosing the same language on both sides swaps them, as **⇄** does.
* **An audiobook is read in its text's language.** The audio language chooses which text is read: the translation's
  language reads the translation, the original's language the original. If another language is chosen (one left over
  from an earlier book), BookApp does not start: it says which language the text is in and switches the choice to it,
  so that you pick a voice and press create again.

**Translation.** Everything works as for English ⇄ Greek: AI translation with AI Polish, **🏆 Maximum quality**, the
**🧪 sample**, the free engine without a key, **✨ AI Polish** of a translation (which keeps the text in its language),
the batch queue, **✏️ Review & Edit**, the files (PDF, DOCX, EPUB, TXT; DOCX → DOCX and EPUB → EPUB in place) and the
**🔀 bilingual edition**. The AI follows each language's book conventions: French « guillemets » and spaces before
; : ! ?, German „Anführungszeichen“, Spanish and Russian dialogue dashes, Russian «ёлочки». Portuguese is European
Portuguese unless the book is Brazilian. BookApp checks that each part came back in the target language (and alphabet);
a part left in the original language is translated again, and the message at the end lists pages that still carry it.
A **short line** left in the original language (a heading, a caption, a copyright line of a few words) is found at the
end and translated again in one small AI request, in every direction, English ⇄ Greek too; a line that should stay as
it is (a name, the original title of a work, a Latin motto) is kept. Two conventions are also made sure of after the AI: in **French** a no-break space before ; : ! ? and
inside « » (so a line never begins with the mark), and in **Russian** «ёлочки» quotation marks (with „лапки“ inside them)
in place of "…" and “…”. Times, web addresses and code are left as they are.
An EPUB says its language (e-readers hyphenate and pick fonts by it), and so does the e-reader catalogue.

**Audiobooks.** Voices of every language (see [Available Neural Voices](#available-neural-voices--live-auditions)),
with **🔊 Preview** in their own language and two voices for narrator and dialogue.

**Names of a series, in every language.** In a 📚 series, each book is translated with the names its earlier books
used in the **same direction** (a French series into Greek: the French → Greek books before it), with your corrections
from **✏️ Review & Edit**: write a name another way everywhere in the editor, and the book and the next books of the
series keep the new spelling. The names are told to the AI, which writes them in the case each sentence needs; the
finished text is never changed word for word. A book's names are kept when the AI made a register of them, that is for
books of about 18,000 characters (some 8 pages) and more, as for English ⇄ Greek.

**English ⇄ Greek only** (made for those two languages):
* The **Glossary** and what it learns from your translations and edits (its suggestions). A French or Russian
  translation neither uses nor teaches it; its names go on in the series instead (above).
* The EPUB's **👥 Characters** page and the **✍️ Greek editorial typography** (Greek text only).
* **Book Insights** read books in all eight languages. In Advanced Mode they write in Greek or English, as you choose;
  in Basic Mode in the book's own language (a French book's summary in French).


### 🎨 Graphic Novels, Comics & Manga (RTL)
The application includes a specialized pipeline for illustrated publications:
1. **100% Preserved Artwork:** The engine translates **strictly the text inside speech balloons**, keeping all original artwork completely intact.
2. **Two-Pass Inpainting & Rendering:** Original English dialogue is cleanly erased and infilled with the balloon's authentic background color across two passes (all backgrounds filled first, then all centered text drawn on top, preventing overlapping balloons from obscuring neighboring text).
   - On scanned pages the app finds each balloon's outline. The English is erased in the balloon's own shape and colour, every letter of it even where Gemini's box was too small, and the outline and the artwork around it stay untouched (no white rectangles).
   - The Greek follows the balloon's shape: an oval gets shorter lines at the top and bottom, centred where the original text was.
   - Text sizes follow the original lettering, so a short line is no longer lettered twice as big as its neighbours.
   - Text written straight on the artwork, without a balloon, still gets a rectangle behind it, as does text too long for a very small balloon, so it stays readable.
3. **Smart Fit-to-Box (Zero Blank Balloons) & Natural Page Sorting:** Because Greek text takes ~20% more space, the engine deterministically computes the ideal font size (down to `3.0pt` with whole-word wrapping, fallback to `Arial Narrow`, and subtle bounding box expansion where necessary) — ensuring **no balloon is ever left blank**. For `.cbz`/`.zip` archives, pages are sorted using **natural numeric order** (`page_1`, `page_2`, ..., `page_10`) with Zip Slip security checks. The dialogue sanitizer standardizes comic uppercase Greek (`Ϊ`/`Ϋ`), elision apostrophes (`Σ'`, `ΓΙ'`), and Greek question marks (`;`).
4. **Japanese Manga Support (Right-to-Left — RTL):**
   - Select **Manga (Right-to-Left ⬅️)** under Reading Direction.
   - Speech balloon detection and translation ordering are sorted top-to-bottom and **right-to-left**.
   - Fixed-Layout EPUB exports embed the standard `page-progression-direction="rtl"` directive so e-readers flip pages from right to left naturally.
5. **Permitted Comic Export Formats:**
   - **PDF**, **CBZ** (Comic Book Zip), **CBR** (Comic Book RAR, a real RAR archive), and **EPUB** (Fixed-Layout).
   - Plain text formats (TXT and DOCX) are automatically disabled for comics to protect users from artwork loss.
6. **Checks on scanned pages:**
   - A page that comes back in Latin letters (Greeklish, such as `KALIMERA`) or with mixed alphabets goes to the next Gemini model. Greeklish is never kept.
   - A page that comes back empty is checked by a second model, so a page full of balloons is not skipped.
   - **A name is spelled one way through the whole book.** Each page is told how the earlier pages wrote the names, and before the PDF is drawn every name gets the spelling most pages used. To choose a spelling yourself, add the name to the **Glossary** (for example `Kowalsky` → `Κοβάλσκι`): the glossary always wins. Greek case endings (`ΔΙΟΙΚΗΤΑ` / `ΔΙΟΙΚΗΤΗΣ`) are left as they are.
   - When the job finishes, the progress card lists the pages left untranslated, with the reason, and the scanned pages where no text was found (see the FAQ below).

### 📑 Scanned PDFs (Page Images Only)
A scanned PDF can be translated as it is, **without OCR**. On upload the app sees that the pages are pictures with almost no text, and the card asks **🖨️ Σκαναρισμένο PDF. Τι περιέχει;** with two choices. One is already selected by a guess: pages of print on light paper suggest a book, coloured panels or large dark areas suggest a comic, and a comic word in the file name (comic, manga…) decides for a comic. Change it if the guess is wrong.

* **📖 Βιβλίο (Book):** Gemini Vision first reads the text of every page, then the text is translated like a digital book, in any layout and format (PDF, DOCX, EPUB, TXT).
  - Each page is one request, sent first to the light Flash-Lite models: reading print is easy for them and their daily allowance is large (about 1,500 a day per key), which leaves the best model's small allowance for the translation itself. A page with real text of its own (a digital title page) is not sent.
  - The progress card shows `📖 Ανάγνωση σκαναρισμένων σελίδων (Gemini Vision): σελίδα 12 από 300…`, then the translation as usual.
  - The text read is kept with the uploaded file. Later jobs on the same file (another translation, an **audiobook**, **Book Insights**, the original in **✏️ Review & Edit**) use it without reading again. An audiobook or Book Insights of a scanned book that has not been read yet reads it first, by itself.
  - A page Gemini refuses stays empty; a page that fails for another reason (a timeout) stops the job with a message naming it, and **Start** again reads only the pages still missing. Every page read is also cached, so nothing is ever paid for twice.
* **🎨 Κόμικ (Comic):** the translation is drawn onto the page images, in the balloons, as described in the section above (PDF, CBZ, CBR or Fixed-Layout EPUB).
* Both need a Gemini key. Without one, a book stops with a message, and the estimate above the Start button says so before you start.
* In the **Smart Batch Queue**, each scanned PDF keeps the choice guessed on upload.

### 📊 Gemini Request Estimate
Above the Start button, a line says about how many Gemini requests the translation needs with the settings chosen, and what your keys allow a day. It changes as you change AI Polish, Maximum quality, the layout, the format, the Book / Comic choice or the sample pages. For example:

`📊 Εκτίμηση: ~214 αιτήματα Gemini (~120 ανάγνωση σελίδων · ~47 μετάφραση · ~47 2ο πέρασμα). Τα κλειδιά σας (3) δίνουν ~60 την ημέρα στο καλύτερο μοντέλο· το 2ο πέρασμα δουλεύει μόνο με πλήρη μοντέλα: ~2 μέρες. Δείγμα 1–10: ~13 αιτήματα.`

* **Reading the pages** (a scanned book): one request per page not read yet.
* **Translation:** the AI translation sends about 3 pages (up to ~5,500 characters) per request, plus one request for the names and terms of a long book. DOCX → DOCX and EPUB → EPUB with AI send their paragraphs in parts of about 4,000 characters. A comic sends one request per page.
* **2nd pass** (Maximum quality): about as many as the translation.
* **What your keys allow:** the best model's daily allowance per key (for example 20 requests for `gemini-3.5-flash`) times your keys. If the translation needs more, it continues the same day on a lighter model. The 2nd pass uses full models only, so the line says how many days it needs. When Google reports a different limit for a model, the estimate uses Google's number from then on.
* Without AI Polish the free engine translates and needs no Gemini requests, unless Google refuses (then Gemini translates in batches).
* It is an estimate: retries of a failed answer, and answers already cached, change the real count a little. When the job finishes, a notification gives the real number of requests.

### 🧪 Sample First: Translate a Few Pages
Under the estimate, **🧪 Δείγμα πρώτα: σελίδες [1] έως [10] · 🧪 Μετάφραση δείγματος** translates only those pages (chapters, for an EPUB), with all the settings of the card, so you can judge the style and quality before spending hours and quota on the whole book.
* The AI translation works on whole requests of about 3 pages, so a sample may begin a page or two before the first page you chose and end a page or two after the last (pages 3–4 of a short story became 1–5). The card then says which pages were done.
* The result card says `🧪 Αυτό είναι δείγμα (1–11)…`, with a **🌐 Μετάφραση ολόκληρου του βιβλίου** button. Download, Read Now, Review & Edit and the audiobook all work on the sample. Its files download with `_sample_p1-11` in the name.
* **Nothing is translated twice:** with AI Polish on a page-based translation (PDF, TXT, or a DOCX / EPUB to another format), the whole book reuses the sample's requests, as long as the languages and style stay the same. The free engine and comics reuse them through the cache. Two exceptions: DOCX → DOCX and EPUB → EPUB with AI translate the sample page by page but the whole book in place (to keep its formatting), and a scanned book's sample is translated before the rest of the book has been read. In both, the sample's translation requests are spent once more for the whole book.
* A scanned book's sample reads only its own pages (and two more). The rest are read when the whole book is translated; the pages already read are not read again.
* A sample stopped by the daily limit resumes as the same sample.
* Maximum quality also works on a sample, for judging the 2nd pass.

### 💡 Auto-Genre & Document Style Detection
Upon uploading a document, the system automatically analyzes the opening pages:
* Detects whether the file is **Literature**, **Poetry**, **Technical Documentation**, **Formal / Administrative**, or a **Graphic Novel**.
* Displays an informative badge (e.g. `💡 Detected genre: Literature (85% confidence)`).
* If the book describes itself as poetry or fiction (the subject saved in the EPUB, PDF or Word file), BookApp follows that instead of judging from the text. A book *about* poetry ("… history and criticism") is still judged from its text.
* In Advanced Mode, clicking **"Apply Recommended"** automatically aligns the layout style, AI Polish prompt, and glossary category. In Basic Mode, the recommendation is **automatically applied immediately** (`✓ Auto-applied`).

### ✍️ Automatic Greek Editorial Typography & Scripted Sanitization Pass
All translated text passes automatically through the built-in publishing typography and scripted editorial engine (`backend/typography.py`):
* **Cross-Lingual Script Bleed & Tokenizer Glitch Remediation:** Automatically catches and corrects subword tokenizer leakages: Polish past-tense suffixes (`μπορούσłεś` ➔ `μπορούσες`, `αναζητούłεś` ➔ `αναζητούσες`), micro sign characters (`µ` ➔ `μ`), Hebrew glyphs (`ד`/`ט`/`ם`), Armenian letters (`ի`/`տ`), Arabic, Ge'ez, Devanagari, Vietnamese words, and Latin homoglyphs in Greek words (`k` ➔ `κ`, `pt` ➔ `πτ`, `an` ➔ `αν`, `for` ➔ `φορ`, `ti` ➔ `τι`, `Ta` ➔ `Τα`), while strictly shielding scientific & SI units (`10μm`, `Δt`, `50μg`, `Ωm`).
* **Code Leaks & Foreign Word Purge:** Strips programming artifacts like `iterrows` ➔ `ίσως`, and corrects foreign words that leak into Greek sentences (`podría` ➔ `μπορούσε`, `στην hull του` ➔ `στο κύτος του`, `Το riven φουσκωτό` ➔ `Το σχισμένο φουσκωτό`, `Gang` ➔ `Συμμορία`, `Major` ➔ `Ταγματάρχη`, `αδοσυμεντεδ` ➔ `μη καταγεγραμμένων`).
* **Comedic Machine Translation Calques & False Friends:** Automatically fixes glaring literal machine translation idioms:
  - `«κατινιάσει τα πέταλα»` ➔ `«τινάξει τα πέταλα»` *(kicked the bucket)*
  - `«άλωσε το πληκτρολόγιο»` ➔ `«άρπαξε το πληκτρολόγιο»` *(took up the keyboard)*
  - `«αλόγους της Παναγίας»` ➔ `«αλογάκι της Παναγίας»` *(praying mantis)*
  - `«το σκιασμένο πάνθηρα»` ➔ `«το σκιασμένο πλαίσιο»` *(shaded panel)*
  - `«για ζήση»` ➔ `«για βιοπορισμό»` *(for a living)*
  - `«να το λείψω»` ➔ `«να ζήσω χωρίς αυτό»` *(do without it)*
  - `«ανθρωπάκια της κάψουλας»` ➔ `«άνθρωποι των λοβών»` *(pod people)*
  - `«Είναι μια παρθένη, Σουζ»` ➔ `«Είναι μια παραίσθηση, Σουζ»` *(form constant / hallucination)*
  - `«σπερματική παρατήρηση»` ➔ `«θεμελιώδης παρατήρηση»` *(seminal observation)*
  - `«κουζίνα προμήθειες»` ➔ `«προμήθειες της κουζίνας»` *(galley supplies)*
* **Double Accent & Orthography Normalization:** Eliminates OCR or MT double tones (`σκύλί` ➔ `σκυλί`, `βαθύνόμενο` ➔ `βαθαινόμενο`, `κύλούσαν` ➔ `κυλούσαν`) while strictly preserving legitimate Greek grammatical enclitics (`το όνομά μου`, `κάνοντάς τα`, `εκτοξεύοντάς τα`) and stripping orphan enclitics on proparoxytone words when clitics are dropped.
* **Machine Translation Stutter Elimination:** Removes accidental repeated word stutters (`ο Σπίντελ ο Σπίντελ` ➔ `ο Σπίντελ`, `μια διασπασμένη μια διασπασμένη` ➔ `μια διασπασμένη`, `Παραπομπές\n\nΠαραπομπές` ➔ `Παραπομπές`).
* **URL Protection & Restoration:** Restores web paths erroneously translated into Greek (e.g. `.../βαμπίρ.htm` ➔ `.../vampires.htm`), and shields URL tokens from subword alterations.
* **Final "ν" Grammatical Rule:** Enforces correct modern Greek usage of `δε/δεν` and `μη/μην`. It protects the conjunctive particle **«δε»** in literary and legal contexts (e.g. *«εάν δε προκύψει»*, *«ο δε υπουργός»*) without corrupting it into the negation «δεν». Verbal «μην» retains «ν» before vowels and stops/affricates (`μην έρθεις`, `μην πας`) and drops it before continuants (`μη λες`, `μη χάνεις`), while privative **«μη»** strictly drops the «ν» before adjectives, participles, nouns, and adverbs (e.g. `μη απαραίτητα`, `μη επανδρωμένος`, `μη επεμβατικές`, `Μη Εμπορική Χρήση`).
* **Hyphenated Line Breaks & Elision Apostrophes:** Automatically rejoins words broken across line wraps (`υποσχέ- θηκαν` ➔ `υποσχέθηκαν`) without joining interrupted dialogue (`Περίμενε- μην`), and restores elision apostrophes (`Σ ΑΥΤΗΝ` ➔ `Σ' ΑΥΤΗΝ`, `ΓΙ ΑΥΤΟ` ➔ `ΓΙ' ΑΥΤΟ`).
* **Greek Quotation Marks & Emphasis:** Replaces straight double quotes `"` with publishing guillemets `«...»` (preserving code blocks in ` ``` `), and converts `*italics*` and `**bold**` into native italic/bold typography (Georgia Italic in PDF, `italic` runs in DOCX, `<em>` in EPUB).
* **Dialogue Dashes, URLs & Punctuation:** Hyphens at line starts turn into standard dialogue em-dashes (`—`) without altering numbered lists, and English question marks (`?`, `?!`, `??!!`) turn into Greek question marks (`;`, `;!`, `;;!!`) while strictly protecting URLs and relative paths (`../`).

### Step-by-Step Translation Guide
1. **Upload Document(s) (1 file or up to 20 files in Smart Batch Queue):**
   - Drag and drop **1 or multiple files (up to 20 files, max 250 MB per file)** onto the **"Drop your document(s) here"** upload card, or click to browse files.
   - **While a file uploads**, a bar under its name shows the percent and the MB sent (`⬆️ Ανέβασμα 45% (5.5 / 12.3 MB)`), then `⏳ Ανέβηκε· επεξεργασία αρχείου…` while the server counts the pages and checks whether it is a comic (a few seconds for a large comic). Removing the file meanwhile stops the upload. When several files go to the queue, a line above the queue shows which file is uploading and the total progress; if any file fails, the line stays and lists each one with the reason.
   - **Very long file names** (downloaded books often have 200+ characters with authors, ISBN and a code) are shortened to their first 100 characters when stored, because longer names no longer fit the disk paths of the output files. The extension stays.
   - For **1 file**: Displays the filename, size, estimated pages (e.g. `~340 pages · PDF · Ready`) and an **➕ Add More** button next to `✕` to seamlessly add more files.
   - For **2+ files**: The **Smart Batch Queue** view opens immediately inside the upload card (allowing you to add more files, enable **⚡ Auto-Start**, or remove individual items).
   - **⚡ Auto-Start starts the queue as soon as files are added.** It is locked when the queue mixes books with comics or graphic novels, so you check the settings and press **▶️ Start Batch Translation** yourself. A note under the switch says so. Each file still keeps the settings of its kind: comics always get the Comic layout, and a scanned comic always gets AI Polish.
   - *(Validation check: empty 0-byte files or corrupted archives are rejected immediately with clear error alerts).*
2. **Translation Direction:**
   - Default: **🇬🇧 English ➔ 🇬🇷 Greek**; an uploaded book's language is recognised and set as the source.
   - Choose the language of the original and of the translation from the languages you turned on (**🌍 Γλώσσες**, see
     [Languages](#-languages-french-german-spanish-italian-portuguese-russian)). Click **⇄** to swap them.
3. **Output Format Selection & Automatic Matching:**
   - **Automatic Output Format Matching:** When uploading any document, the application automatically matches the default output format to your input document (`.pdf` ➔ PDF, `.docx` ➔ DOCX, `.epub` ➔ EPUB, `.cbz/.cbr` ➔ Comic).
   - In Advanced Mode, you can manually override the export format:
     - 📕 **PDF:** Formatted PDF with custom headers and complete Greek Unicode glyph support (zero missing-glyph tofu boxes `□`).
     - 📘 **DOCX:** Microsoft Word document with full preservation of fonts, tables, headings, and styles.
     - 📗 **EPUB:** E-book formatted with chapters, navigation, and HTML/CSS styling.
     - 🎨 **CBZ / CBR:** Digital comic archive with speech balloons translated (CBZ is a ZIP archive, CBR a RAR archive).
     - 📄 **TXT:** Clean plain text.
   - **Instant On-Demand Conversion:** Even after translation completes in one format, you can download any of the other formats (PDF, DOCX, EPUB, TXT) instantly via the 1-click download pills on the result card.
4. **Document Layout Styles:**
   - 📄 **Standard / Office (A4):** Preserves classic document styling, A4 pagination, and exact paragraph spacing. Ideal for legal papers, technical reports, and corporate documents.
   - 📚 **Literature / E-Reader:** Tailored for novels, fiction, and e-readers:
     - **Strips Running Headers & Footers:** Automatically removes page numbers, author names, and book titles repeating at page margins.
     - **Isolated Chapter Titles:** Detects chapter markers (*Chapter 1*, *Prologue*, *IV*) and isolates them on their own line with larger styling.
     - **Epigraph Isolation:** Separates quotes and source attributions (e.g. «—Ted Bundy») from main narrative blocks.
     - **Cross-Page Sentence Continuation:** Smoothly merges sentences broken by page breaks in the source file.
     - **Scene Breaks:** Centers and standardizes divider marks (e.g. `* * *`).
     - **Table of Contents:** a contents page is recognised and shown as a clean list under "Περιεχόμενα". The original edition's page numbers are replaced by this PDF's own page numbers, and the titles it lists (parts or named sections) start on a new page, as in the printed book.
     - **Bookmarks:** the PDF has a bookmark for every chapter, so a reader app's sidebar jumps straight to it.

5. **🎨 Book Cover Image Management:**
   - **Auto-Detection & Extraction:** When uploading a PDF, EPUB, or DOCX, the first page is analyzed. If full-page artwork is detected, it is extracted immediately, a thumbnail is displayed, and the badge turns green:  
     `✔ Cover active (Automatically embedded on page 1 of PDF, EPUB & DOCX)`.
   - **Manual Cover Upload:** Click **📷 Upload Cover** to select any custom image file (`.jpg`, `.png`, `.webp`).
   - **Cover Removal:** Click **✕ Remove** to export the document cleanly without cover artwork.
   - **Final Placement:** Active covers are embedded as:
     - Full-bleed unpaginated page 1 in **PDF**.
     - Official e-book cover metadata in **EPUB**.
     - Document title page in **DOCX**.
   - **Exception:** a DOCX or EPUB translated in its original format, and every comic, keeps its own artwork and formatting. A custom cover is not inserted into those files (the app tells you); it is used for the other formats you download.

6. **⚡ Gemini Quota Handling Choice & Automatic Resumption:**
   - Choose how the system behaves if the Google Gemini API daily limit is exceeded:
     * **⏳ Wait for Reset & Auto-Resume (Default with API Key):** Pauses safely at disk checkpoint (`.direct_ai_checkpoint.json` or `.comic_vision_checkpoint.json`). Displays a live countdown timer and **automatically resumes translation, audiobook generation, and queued batch items the moment the cooldown timer reaches zero or when a new key is added**, without requiring manual user intervention. **Preserves 100% Gemini literary quality and artwork**.
       - **Gemini not answering for a while** (every key at its per-minute limit, the model overloaded, a dropped connection) is not the daily limit: the job shows `⏳ Gemini is not answering right now … asking again in 30 s. Nothing is given to the free engine.` and asks again after growing pauses (30 s, 1, 2, 4, 8 minutes, then every 10 minutes). Only if Gemini stays silent for about 6 hours does the job stop, with a message that none of its text went to the free engine; **▶️ Resume** continues from where it stopped (the batches already done are kept). The same holds when Gemini Vision reads a scanned book's pages before the translation (before, the book stopped after two quick tries and a queue moved on) and a scanned comic's balloons (before, such a page stayed untranslated).
       - The only text the free engine (Google) may still translate in this mode is a rare passage Gemini cannot translate at all (an answer cut short, blocked or incomplete even after asking for it in smaller pieces), and the finished book says so (see *The finished book says what the free engine translated* below).
     * **🔄 Auto-Fallback to Free Model (Explicit Opt-In Only):** Routes remaining batches to the free translation engine and Edge-TTS without stopping (only used if explicitly selected by the user). A batch Gemini cannot answer right now is asked again twice (after 15 and 45 seconds) before the free engine takes it. The free engine has limits of its own: Google sometimes refuses, and MyMemory takes only a little text a day.
   - **The finished book says what the free engine translated:** when Google's free engine translated any part of an AI translation (Auto-Fallback, or a passage Gemini could not translate), the job ends with a ⚠️ note such as `The free engine (Google), not Gemini, translated 6.3% of the text (12 passages). Gemini was not answering (per-minute limit, overload or connection).` The note stays on the book's line in **Session History** and in the **batch queue**, so you see it even when the queue went on to the next book. Without a note, Gemini translated all of it. A comic's note counts its balloons that kept the free engine's draft unpolished.
   - **A second chance before you see the result:** before an AI translation is shown, the pages (PDF, TXT, …) or passages (EPUB → EPUB, DOCX → DOCX) the free engine translated, and the pages that still carry prose in the original language, are asked of Gemini once more, one page (or a few passages) at a time, as a second attempt. The job shows `🔁 Asking Gemini again for N page(s) left in the original language or translated by the free engine...`. A good translation replaces them in the finished book, and the ⚠️ note then counts only what is left. Pages left after the daily limit are not asked again, and if Gemini is not answering at that moment the second chance stops at once (the pages stay as they were, and the note says so).
   - **Wait for Reset is selected every time the page opens** (whenever an API key exists), in both the Translate and the Audiobook tab. Choosing Auto-Fallback applies only until the page is reloaded, so a one-time choice never becomes the new default. Opening a job from Session History shows the choice that job was run with.
   - **🆓 Free Mode Default:** When no Gemini API key is configured anywhere in the pool, BookApp automatically operates in **Free Mode** (indicated by the `🆓 Free Mode` pill in the navbar). Translation, typography rules, and neural audiobooks run 100% free with zero keys or subscriptions.

7. **Starting Translation:**
   - Click **🌐 Start Translation** (for a single file) or **▶️ Start Batch Translation** (for multiple files).
   - The live progress bar reflects exact completion metrics (e.g. `Completed 12 of 103 AI batches (45 / 340 pages)`).

8. **Downloading Result & Copying Text:**
   - Click **⬇️ Download [FORMAT]** to save your translated book.
   - The **📄 PDF · 📝 DOCX · 📱 EPUB · 📃 TXT** buttons next to it download another format, and that format becomes the chosen one: the main button then says, for example, **⬇️ Download DOCX** and downloads DOCX.
   - **📋 1-Click Copy Text:** Copies all translated text directly to your clipboard with visual confirmation (`✅ Copied!`).
   - **🔔 Completion Chime & Notification:** Plays a gentle synthesizer chime and delivers an OS desktop notification when long tasks finish in the background.

### ⚡ Instant On-Demand Export Without Retranslating
You never need to re-translate a document to obtain another file format:
* **1-Click Multi-Format Download Pills:** Direct download buttons for each supported format are embedded right into the Translation Result Card:
  * 📄 **PDF** — Standard or Literature layout with embedded cover art and zero tofu glyph boxes.
  * 📝 **DOCX** — Formatted Word document preserving headers, fonts, and styles.
  * 📱 **EPUB** — E-reader publication with spine and chapter formatting.
  * 📃 **TXT** — Clean UTF-8 plain text for quick reading or scripts.
* Clicking any format generates and downloads the file **instantaneously (< 1 second)** on-demand from the cached translation text without re-translating or consuming quota.

### 🔀 Bilingual Edition
On the result card, **🔀 Δίγλωσσο** downloads the original and the translation together, paragraph by paragraph: each passage of the original, smaller and in grey italics, followed by its translation. It suits learners and checking a translation.
* It comes in the chosen format if that is **PDF**, **DOCX** or **EPUB** (otherwise as PDF). Files are named `<book>_bilingual.<ext>`.
* Passages are matched page by page and then paragraph by paragraph. Where the translation joined two paragraphs into one (dialogue, for example), or split one, they are matched by their lengths, so a passage never drifts away from its translation.
* It is made from the current translation, so edits in Review & Edit appear in it. A sample gives a bilingual sample.
* Comics have no bilingual edition: their text is part of the pictures.

### 📖 Distraction-Free "Read Now" Reader View
Read your translated book directly inside the application:
1. Click **📖 Read Now (Reader)** on the result card.
2. A clean reading modal opens with:
   * **3 Themes:** **📄 Paper**, **📜 Sepia**, **🌙 Dark Night**.
   * **Font Size Zoom (A- / A+):** Easily adjustable text scaling.
   * **View Modes:** **📄 Single Column** (for distraction-free reading) or **↔️ Side-by-Side** (for bilingual English ↔ Greek sentence comparison).
3. Close it with **✕** (top right), Esc or a click outside. On a phone the reader fills the screen: the title and **✕** are on the first line, the controls on the line below (swipe them sideways if they do not fit).

### 📌 Smart Resume Banner
If a translation or audiobook generation is interrupted (due to quota pause, computer restart, or accidental browser closure):
* Reopening `http://localhost:8000` displays a banner at the top:
  > 📌 **Interrupted Job Checkpoint:** "*Book Title*" *(X/Y chunks · Z% complete)*.
* Click **▶️ Resume NOW** to immediately continue execution from the saved disk checkpoint without searching through history.

### ⏱️ Live ETA, Speed & Hybrid Engine Badge
The active progress card displays real-time telemetry:
* **⏳ Time left:** the estimated time to completion (`~1 hour 53 minutes`) and the current speed (`2.0 pages/min`, or `parts/min` for audiobooks and documents translated in place). It is measured over the last few minutes, so it settles about a minute after the page opens, also when you reload the page or resume a job. It hides while nothing moves (for example while waiting for the Gemini limits to renew) and starts measuring again afterwards.
  * With **Maximum quality** it shows `+ the 2nd AI pass afterwards`: the time is for the translation; the revision then shows its own time left in the progress line.
* **🏷️ Engine Badge:** Live indicator of the active processing provider:
  * `✨ Gemini Flash` when translating with your configured Gemini API key.
  * `⚡ Free Engine` when using the free fallback translation engine.
  * `⚡ Edge-TTS Neural` during audiobook narration synthesis.

### ✏️ In-Browser Review & Edit
1. Click **✏️ Review & Edit** on the result card.
2. The split-screen editor provides:
   * **Split View:** Original source text on the left, editable translation on the right with synchronized scrolling.
   * **Full Screen:** Expands the editor to focus purely on text polishing.
   * **🔍 Find & Replace:** Single and document-wide replacements (Replace All).
   * **Live Word & Character Counters.**
3. Click **💾 Save & Update Files** to instantly update all output files (Word, PDF, EPUB, TXT) and audiobook source text with your edits.
   * **DOCX→DOCX / EPUB→EPUB:** edits are made inside the document, keeping styles, tables, images and bold/italic. Replaced text takes the style of the words it replaced. Table-of-contents entries and hyperlink text don't change in the document.
   * **Paragraph breaks:** leave an empty line between paragraphs. A single line break stays in the same paragraph.
   * **Graphic Novels:** only the text is saved. Pictures and balloons don't change.
   * **If an edit can't be applied safely** (or the file is open in Word), you get a message and no file is changed.

### ✨ Gemini AI Polish & Proofreading
For publications requiring professional editorial tone:
1. Click **✨ AI Polish (Gemini)**.
2. Select from 5 tailored editorial styles:
   * 📚 **Literature, Fiction & Sci-Fi:** Preserves dramatic pacing, standardizes Greek guillemets (`«...»`), accurately translates genre terms (scramblers, fireflies), and maintains character gender consistency.
   * 🎧 **Audiobook Narration Script:** Prepares text for TTS voice synthesis. Phonetically transcribes foreign names and acronyms into Greek characters (`Keeton` ➔ `Κίτον`, `DNA` ➔ `Ντι-Εν-Έι`), spells out all numbers and years in full Greek words (`2006` ➔ `δύο χιλιάδες έξι`), and eliminates non-spoken markers.
   * 🏛️ **Formal & Administrative:** Tailored for public administration, legal briefings, and contracts.
   * 💻 **Technical & Precise:** Tailored for software guides, engineering manuals, and academic papers.
   * 📖 **Fluent & Natural:** Tailored for essays, journalism, and non-fiction articles.
3. **🎯 Source-Anchored Verification:** Compares the translated draft against original English paragraphs page-by-page to resolve false friends and translation omissions.
4. **🧠 Whole-Book Stratified Entity Consistency Dossier:** Scans the entire manuscript across 9 stratified excerpts to extract 35–60 recurring entities with explicit grammatical gender (`ο/η/το`).
5. **🔄 Rolling Context & Boundary Deduplication:** Feeds preceding sentences into `<PREVIOUS_CONTEXT_DO_NOT_REPEAT>` and cleans overlapping boundaries so paragraphs are never duplicated.
6. **What it could not polish is said:** a part Gemini does not answer (asked once more after a short pause) or answers unusably stays as it was, and instead of *AI Polish complete* the result says how much, e.g. `⚠️ AI Polish left 25% of the text as it was, because Gemini was not answering.` (also in Session History). Press AI Polish again later for those parts.

#### What AI Polish now pays attention to
With **AI Polish** on, the translation is written for a demanding reader:
* **Faithful to the original:** nothing left out, nothing added, no "decorated" wording. The author's voice and sentence rhythm are kept.
* **Natural Greek:** it avoids the typical signs of a translated text, such as needless "αυτός/αυτή", a "του/της" after every noun, chains of "ο οποίος", and literal idioms and false friends ("makes sense" is not "κάνει νόημα").
* **Correct typography:** chapter titles in Greek capitalisation ("Κεφάλαιο τρίτο: Το γράμμα…"), Greek punctuation, and «» quotation marks.
* **Nothing left in English:** the AI sometimes hands a passage back untranslated (often a violent or crude scene). BookApp refuses such an answer, splits the page into smaller pieces and asks again (an EPUB → EPUB or DOCX → DOCX translation too: a paragraph handed back in English is asked again, never kept as its translation). If a page still stays in English, BookApp asks Gemini for it once more on its own before the result is shown (see *A second chance before you see the result*). Only a page Gemini keeps again, often on purpose (an epigraph, verse the text discusses for its metre), is listed in the final message ("N page(s) still contain text in the original language…, also after asking Gemini again"); check those pages.
* **Clean Greek letters:** a word with stray letters of another alphabet inside it (Cyrillic, Hebrew, Arabic, Chinese) is corrected at the end with one small extra AI request; any left over are named in the final message. Old-style polytonic accents (ῥ, ῶ, ἴ) become modern monotonic ones, unless the original itself is written in polytonic Greek.
* **One dialogue style:** when a part of the book comes back with dash dialogue (— …) although the original uses quotation marks, it is asked again, so the whole book uses «…».
* **Consistent across the whole book:** names, genders, how characters address each other (εσύ/εσείς), and narrative tense, using a register built from the whole book before translation starts.
* **Translations into English** now get English editing rules.

#### 🏆 Maximum quality (Advanced Mode)
Under **AI Polish** you can tick **🏆 Μέγιστη ποιότητα**. After the AI translation, a second AI "reviser" compares every sentence with the original, as a second editor at a publishing house would. It corrects mistakes of meaning, anything left out or added, grammatical agreement, inexact words and literally translated idioms. Anything already correct stays as it is.
* 🐢 **It is very slow:** count on about **3–8 seconds per page** on top of the AI translation (for example 15–40 minutes for a 300-page book). The warning that appears when you tick the box gives the estimate for your document, and while the revision runs the progress line shows the time left.
* ⚠️ **It costs more:** about **1.5×** the Gemini tokens of the AI translation. It sends about one Gemini request per 3 pages; a free key may allow only 20 requests a day per model, so on a long book the revision can stop early and you keep the first-pass translation.
* It needs AI Polish and a Gemini key; ticking it switches AI Polish on automatically.
* It always uses the full Gemini models. If those are unavailable (for example, their daily limit is used up), the revision is skipped and you keep the normal AI translation. The translation never fails because of this step.
* A notification at the end tells you how many lines were corrected.
* The revision is applied page by page. If a few pages come back unusable (missing, duplicated or cut short), only those pages keep the first-pass translation, and the notification and the job's final message say how many. If the revision doesn't complete at all, the final message says so, so you know you got only the first pass.
* **It does not apply when the formatting is kept:** an EPUB translated into EPUB or a DOCX into DOCX keeps its own formatting (fonts, styles, chapters), and that path has no 2nd pass; the job's message says so. For the 2nd pass choose another output format (for example PDF). The warning under the box says this too.
* **In the Smart Batch Queue** it is kept **per book**: a book queued with the box ticked gets the 2nd pass, one queued without it does not. Ticking or unticking it before **▶️ Start / Συνέχιση ουράς** applies it to every book still queued. Each book's line shows **🏆 2ο πέρασμα AI**, or **🏆 όχι σε EPUB→EPUB** (DOCX→DOCX) when it will not run. A restart keeps it: after an update the queue comes back paused with the box ticked as its first book was queued. Comics never get it.
* Switching to Basic Mode turns it off for the next translation.

### 🔑 Gemini Multi-Key API Pool & Auto-Failover
* **Connect up to 8 Free Gemini API Keys:** Enter keys in Slots 1 through 8 (Slot 1 Primary + Slots 2–8 Backups) from different Google accounts. Slots 5–8 are under **➕ Κλειδιά 5–8** and open by themselves once one of them holds a key.
* **Free daily allowance, per model:** Google gives each free key a daily allowance for each Gemini model, and it can be small (for example 20 requests a day for `gemini-3.5-flash`). Every key from another Google account adds its own allowance. BookApp uses the best model on **all** your keys before it falls back to a weaker one: with 4 keys that is 80 requests of the best model a day instead of 20. Google AI Studio shows your current limits.
* **All keys work together:** requests take the keys in turn (Slot 1, 2, 3, … then 1 again), so the batches that run at the same time use every key's per-minute pace and daily allowance. Every usable key therefore shows **🟢 Active**; none waits on standby.
* **Instant Automatic Failover:** when a key or one of its models reaches its limit (HTTP 429), the request moves **at once** to another key that still has it, without pausing or losing progress.
* **With user accounts, the keys are yours alone:** every user has their own up to 8 keys. Only you see them, only your jobs use them (also the documents you put in the batch queue), and when they reach their limit only your jobs wait. A note in the window (👤) reminds you of this.
* **Keys stay on the server:** keys are stored only on the server (`config/settings.json`; with user accounts, each user's in `data/auth.db`) and shown masked in the page (e.g. `AIzaSy...4f2D`). The browser keeps no copy; keys saved in the browser by older versions are moved to the server once. Saving the window without typing a new key keeps your existing keys, so they're never accidentally wiped or duplicated when you switch tabs or refresh.
* **Keeping your key safe:** with user accounts, no other user sees or uses your keys, and no page of the app shows them to an administrator either; error messages blank them out, and the app's backups never include them. Whoever runs the server itself (its files, a copy of `data/auth.db`) could read them: the server must hold a key to call Google. So:
  * Use a key from a separate Google account **without billing**: the worst that can happen is that someone uses its free daily allowance.
  * In Google Cloud Console (*APIs & Services → Credentials*, the key), restrict it to the **Generative Language API**, and, if the server has a fixed public address, to **that IP address** only: a copied key then works nowhere else.
  * Watch its use in Google AI Studio; if anything looks wrong, delete the key there, make a new one and put it in BookApp. Deleting your BookApp account deletes your keys.
  * For Claude or OpenAI, also set a monthly spending limit in their own console (BookApp has its own limit too).
* **Auto-Resume on Save:** If a translation was waiting on quota, clicking **«💾 Save Pool»** with new keys immediately resumes the job automatically without requiring a manual resume click!
* **A spent or rejected key is shown in red, with a message:**
  * **Daily limit used up:** the key's slot turns red, `⏳ Όριο (10:00)`, with the time it works again. The window lists every such key (*The key in slot 3 has used up its daily limit — available again at 10:00 (in 2 hours)*), and a red notice pops up the moment it happens, also with the window closed (the page checks every 30 seconds; every 5 seconds while the window is open). The other keys go on working.
  * **When a key counts as used up:** Google limits each model separately, so a key's models reach their limits one by one (the slot shows `🟡 Active · 3 models at their limit` meanwhile). Once no model of the key is left for the day (each reached its limit, or Google does not offer it to the key), the key is used up and turns red until its first model is renewed; until then it is not asked again. A job set to **wait** stops at its checkpoint (*⚠️ Stopped: the Gemini API daily limit is used up*) and is listed in the window as waiting for the renewal; one set to continue with the free engine goes on with it.
  * A key that renews does not clear the others: a key still used up, or one Google rejected, stays red.
  * **Rejected by Google** (not valid, expired, or not allowed to use the Gemini API): the slot shows `❌ Μη έγκυρο κλειδί` in red, with Google's reason (for example *API key not valid*). Waiting does not help: put a valid key in that slot and press **💾 Save Pool**. A job that met the rejected key says so (*❌ Google rejected the Gemini key (…). Put a valid key in 🔑 AI engine & API keys and try again*) instead of Google's raw answer. When every key you have was rejected, the home page and the top bar say so (no countdown), and your waiting jobs and queued documents continue as soon as you save a valid key.
  * Once nothing is spent or rejected any more, the colours go back to green.
* **Navbar Pool Status Indicator:**
  * `🟢 4/4 Keys`: All configured keys are active and available.
  * `🟡 2/4 Keys`: Some keys are cooling down, but backup keys remain available.
  * `⏳ Cooldown` (red): All configured keys have temporarily exhausted their daily quota; while it counts down, `⚠️ Quota (59:43)`.
  * `❌ Μη έγκυρο κλειδί` (red): Google rejected all your keys.
  * `🆓 Free Mode`: Operating with free models without API keys.

### ⚙️ Categorized Custom Glossary

*The Glossary is for English ⇄ Greek translations: translations from or into the other languages neither use it nor add suggestions to it.*

Click **⚙️ Glossary** in the top navigation to configure persistent domain terms:
* Out-of-the-box expanded library of **3,366+ specialized terms**:
  * 💻 **Technical (`technical`):** 1,130 terms (AI, LLMs, Machine Learning, Cloud, DevOps, Networks, Cybersecurity, Databases, Robotics, Hardware, Hard Sci-Fi).
  * 📚 **Literary (`literary`):** 1,032 terms (Poetics, Rhetoric, Narrative Structure, Character Tropes, Classical Drama, Genres, Versification).
  * ⚙️ **General (`general`):** 1,204 terms (Publishing, Typography, Legal, Economics, Public Policy, Environment, Medicine, Daily Idioms).
* Add and edit custom translation pairs across all 3 categories with live search and filtering.
* **Domain Isolation:** When translating literature, poetry, or comics, technical IT/DevOps terms (e.g. `pod`, `sandbox`) are automatically ignored to prevent awkward translations in fiction.
* **Terms inside a Greek sentence:** in a finished Greek translation, an English term that was left inside a Greek sentence stays and gets its Greek translation once, in parentheses (for example `το kernel (πυρήνας)`), because a Greek noun cannot replace it without the right case and gender. A term alone on its line is replaced.
* **The AI's own list of names follows the Glossary:** for a long book the AI first makes a list of its names and how to write them; wherever the Glossary (or the book's series) writes a name another way, the list is corrected before the translation starts, so the AI is never given two spellings for one name.

### 💡 The Glossary Learns From Your Translations
After each translation, the names it used (people, places, ships, invented terms) are offered for the Glossary, so your next books write them the same way. They appear at the top of the Glossary window, under **💡 Προτάσεις από τις μεταφράσεις σας**:
* **✓** puts one in the Glossary (General category), **✕** dismisses it (it is not offered again with the same spelling). **✅ Αποδοχή όλων** adds all of them except the marked ones below; **✕ Απόρριψη όλων** dismisses every suggestion shown, after asking you (none goes into the Glossary, and none is offered again with the same spelling).
* **✏️ Your corrections come first:** when you write a name another way everywhere in **✏️ Review & Edit** (for example with Find & Replace → Replace All, `Κίτον` → `Κήτον`), the new spelling is offered, in its nominative even if you changed `του Θησέα` and `ο Θησέας`. A name changed in one place only is taken for a local fix and not offered.
* **⚠️ also an ordinary word:** a one-word name that the book also uses as a plain English word (*Will*, *Hope*, *Mark*). A Glossary rule would apply to the word too, so decide for yourself.
* **↔️ the Glossary writes it another way:** shows the Glossary's spelling. Accepting replaces it.
* **🤔 the Greek looks wrong:** after each translation, its new suggestions are checked by Gemini in one small request
  (a light model, with your Gemini key, never a paid engine; without a Gemini key nothing is checked). A form that is no
  real Greek word (*Perverseness* → *Περνερσότητα*), is misspelt or wrongly accented, or cannot render the English gets
  🤔 with the reason in words and, when there is one, a better form (a learned or older form, *Πλούτων* beside
  *Πλούτωνας*, counts as right). The better form is the AI's proposal, made without the book's context, so check
  it: click **✓** with the better form next to it to put that in the Glossary instead, or the row's **✓** to keep
  the suggestion's own form. Your own corrections from the editor are never
  questioned, and neither is the Greek of a Greek original. A suggestion appears at once; its check follows a few
  seconds after the translation ends (reopen the Glossary window to see it).
* Only names are offered (people, places, ships: every word capitalised but small ones like *of* or *the*), and only those the finished translation really writes, in any Greek case: not a name the AI was told but did not use, nor one the original does not have. Phrases and everyday objects in the AI's own list (*In the cold rain*, *lantern*, also when written *Lantern*: the translation writes it *φανάρι*, not as a name) are never offered. A place written with a lowercase word (*Greywater lighthouse*) is not offered either: add it yourself if you want it. A translation into English offers its pairs the Glossary's way round (*Nick* → *Νίκος*).
* Nothing goes into the Glossary unless you accept it: the Glossary serves every book (and, with user accounts, every user). With user accounts, each user sees the suggestions from their own books.
* Graphic novels offer their names too, as prose writes them (*FRODO* → *Frodo*); a name lettered only in capitals, which has lost its accents, is not offered.

### 📚 Book Series: the Same Names in Every Book
Link the books of a series, and each one is translated with the names the books before it used: as their translations wrote them, with your corrections in the editor, and the Greek names of their **👥 Πρόσωπα & όροι**. Your Glossary still comes first.
* **Under the file, in the Translation tab:** **📚 Σειρά βιβλίων** puts the book in a series (**➕ Νέα σειρά…** makes one) and **Βιβλίο #** sets its place. The line next to it says how many names come from the earlier books. Do this **before you translate** the book.
* **📚 Σειρές** (in Session History, or **⚙️ Σειρές** next to the series) lists your series: rename or delete one (its books stay), move books up and down (**↑ ↓**), take one out (**✕**) or add one (**➕ Προσθήκη βιβλίου…**), also books you uploaded together for the batch queue.
* The **🏛️ Library** uses the same series: its books can be in them too (see [The Library](#-the-library-βιβλιοθήκη)). Deleting a series leaves its Library books in the Library, in no series.
* The book nearest before wins: if you corrected a name in book 2, book 3 uses your spelling, not book 1's.
* Session History shows the series and the book's place, for example **📚 The Expanse #3**.
* **Book Insights:** for a book that is not the first, **📚 Πριν από αυτό το βιβλίο** (Advanced Mode, below **🧭 Η ιστορία ως τώρα**) shows the summary of each earlier book, to remember what happened before. An earlier book without a summary has **📄 Άνοιγμα**, which opens it in Book Insights to make one.
* Graphic novels work the same way: volume 2 writes each name as volume 1 did.

### 👥 A "Characters" Page in the EPUB
The translated EPUB can start with a page listing the book's people and key terms, for long novels with many names:
1. In Book Insights, make **👥 Πρόσωπα & όροι** in the language of the translation (Greek for a translation into Greek).
2. After the translation, under the download buttons, tick **👥 Σελίδα «Πρόσωπα» στην αρχή του EPUB**. The line next to it says how many people and terms it will list.
* It works for every translated EPUB, also a book translated in place that keeps its own layout (an older EPUB 2 book gets a page in the older format that its e-readers expect). The page comes after the cover, the title page and the table of contents, before chapter 1, and is in the table of contents as **Πρόσωπα** (*Characters*). Each name is written as the translation writes it (with your corrections), with the original name, and what the reader learns where the person first appears: nothing the story reveals later. (A list made before this feature has no first description; it shows the person's role, which may say more: make the list again for one without spoilers.)
* The bilingual EPUB has it too, and so do EPUBs from the e-reader catalogue. It is a copy: the EPUB itself is not changed, and unticking the box gives the book without the page.

### In-Place Layout & Style Preservation
### In-Place Layout & Style Preservation
* **Word Documents (`.docx`):** Preserves font sizes, font families (Times New Roman, Arial, Calibri), **Bold**, *Italics*, underline, tables, and nested drawings. Bullet points from Wingdings/Symbol are converted to clean standard Unicode bullets (`•`).
* **Front Matter Preservation:** Line-level header/footer cleaning preserves prologues, epigraphs, and tables of contents on the opening pages.
* **EPUB (`.epub`):** Retains CSS stylesheets, chapter hierarchies (`<h1>`–`<h6>`), and embedded images.
* **PDF (`.pdf`):** Formats headings, validates all characters against font glyph sets to eliminate missing tofu boxes (`□□`), and wraps long URLs cleanly within page margins.
* **With AI Polish too:** DOCX→DOCX and EPUB→EPUB keep their original formatting, so headings, bold/italic, tables, images and the EPUB layout stay exactly as they were. Gemini translates the text inside the document piece by piece, with surrounding context.

---

### 🔍 Automatic Final Quality Check (Final Output Refinement)

Every translation and every audiobook goes through one more automatic step at the very end: a **final quality check**. You don't need to do anything. You'll briefly see *"🔍 Τελικός έλεγχος ποιότητας…"* in the progress bar.

**What it does for translations**
* Fixes only mistakes that are certainly wrong: doubled words (`και και` → `και`, `the the` → `the`), accents on one-syllable words (`γιά` → `για`), the final-ν rule (`δε μπορώ` → `δεν μπορώ`), words split by a hyphen at a line break, spaces before punctuation, excessive blank lines, and a few clear literal translations (`για σίγουρα` → `σίγουρα`).
* Phrases that *might* be fine are **reported, not changed**, so the meaning of your book never changes. Examples are `κάνει νόημα` (which can also mean "signals") and deliberate repetition such as `Όχι όχι` or `σιγά σιγά`.
* It also warns you about possible problems: an empty translated page, a paragraph that seems untranslated, missing page numbers, or unbalanced quotes.
* Poetry layouts keep their spacing, and French punctuation spacing is respected.
* If your document kept its original formatting (Word/EPUB → same format, or comics), the check only **reports**. The file is never rebuilt, so your styles, images and artwork stay exactly as they were.

**What it does for audiobooks**
* Checks that the audio file is complete, playable and in the right order.
* If a part of the narration failed (for example after a short network outage), it automatically **tries that part again** and rebuilds the audiobook. Your original audio is replaced only if the rebuilt one is verified to be better.

**When finished**, a short notification tells you what was corrected. If something serious was found (e.g. audio parts still missing), you'll see a ⚠️ warning so you can check the result.

**Turning it on/off (Advanced Mode):** the check is always on by default. Its checkbox **🔍 Τελικός Αυτόματος Έλεγχος Ποιότητας** is shown only in **⚙️ Advanced Mode** (Translation or Audiobook panel; one setting for both). When it is off, the application works exactly as before. The check runs on your computer and **never uses your Gemini quota**.

---

## 4. Audiobook Generation

Convert any document into high-fidelity MP3 and M4B audiobooks with embedded chapter metadata and cover art.

The audiobook reads the document's text. For a scanned PDF (pictures of pages only), Gemini Vision first reads the text of its pages, unless it was read already for a translation (see [Scanned PDFs](#-scanned-pdfs-page-images-only)). This needs a Gemini key.

### Available Neural Voices & Live Auditions
* **Greek Neural Voices (🇬🇷):**
  * 👨 **Nestoras (Male)** (`el-GR-NestorasNeural`) — exceptional pronunciation and acronym handling. It is the only Greek voice: Microsoft's Athina voice was removed because it returned cut-off audio for most parts in tests. Audiobooks saved with Athina are read by Nestoras.
* **English Neural Voices (🇬🇧 / 🇺🇸):**
  * 👩 Aria, Jenny, Emma
  * 👨 Guy, Brian, Ryan
* **French (🇫🇷):** 👩 Denise, Eloise, Vivienne · 👨 Henri, Remy
* **German (🇩🇪):** 👩 Tanja · 👨 Christoph
* **Spanish (🇪🇸, 🇲🇽):** 👩 Elvira, Ximena, Dalia (Mexico) · 👨 Alvaro, Jorge (Mexico)
* **Italian (🇮🇹):** 👩 Elsa, Isabella · 👨 Diego, Giuseppe
* **Portuguese (🇵🇹, 🇧🇷):** 👩 Raquel, Francisca (Brazil) · 👨 Duarte, Antonio (Brazil)
* **Russian (🇷🇺):** 👩 Svetlana · 👨 Dmitry
* The voices of a language appear when it is chosen in *Γλώσσα ήχου* (the languages you turned on with **🌍 Γλώσσες**, and
  the book's own). A voice that Microsoft's service refuses for a part is replaced by another voice of the same language.
* 🔊 **Live Voice Audition:** Click **«🔊 Preview»** next to any voice card to hear a 2–3 second sample before generating your audiobook. **🔊 Δοκιμή Φωνής** reads your own phrase (or the start of the book) with the selected voice.
* ⏹️ **Stopping a sample:** while a sample plays, a **⏹️ Διακοπή** button appears next to *Δοκιμή Φωνής*. It stops the sound at once, without waiting for the passage to finish, and disappears when the sample ends.

### 🎭 Multi-Voice Dramatization
Create a theatrical audio experience:
1. Enable **🎭 Multi-Voice Dramatization**.
2. Select your primary voice for **Narrator** (e.g. Guy) and secondary voice for **Dialogue** (e.g. Jenny). Greek has one voice, so this option appears for English books only.
3. The system automatically detects quotes (`«...»`) and dialogue dashes (`—`), routing character speech to the dialogue voice and descriptive prose to the narrator voice.

### 📦 M4B Export & Embedded Cover Art
* Every audiobook exports with complete metadata tags (Title, Artist, Album, Genre="Audiobook").
* Active cover art is embedded directly into the audio file container (**Embedded APIC Cover Art**), rendering natively in Apple Books, Android players, and car dashboards.
* **Streamed Audio Assembly:** Audio chunks are assembled in 64KB streams, ensuring 10+ hour audiobooks render without high RAM usage.
* **Chapters:** chapter headings in the book become chapters in the M4B, so your player can skip between them.
* **FFmpeg:** M4B needs it; it is installed with BookApp's requirements (and is in the Docker image). If it is missing, the app tells you and the MP3 stays available.

### Step-by-Step Audiobook Guide
1. Navigate to the **🎧 Generate Audiobook** tab.
2. Upload your file (or use previously translated text). The upload card displays the **estimated listening time** (e.g. `⏱️ ~1h 45m listening` based on ~2 minutes per page).
3. Select the **Audio Language** (Greek or English).
4. Choose your preferred voice (e.g. **Nestoras ♂**).
5. Click **🎧 Generate Audiobook**.
6. When complete, click **⬇️ Download Audiobook (MP3)** or **📦 Download M4B (Audiobook)**.

### Direct Conversion: Send to Audiobook
Immediately after translating an English document to Greek, click:  
**`🎧 Convert to Greek Audiobook`**  
The application smoothly navigates to the Audiobook tab with Greek language and Nestoras voice preselected and *"Use previously translated text"* enabled.

### 🎚️ Narration Styles, Speed & Pitch Tuning
* 📖 **Literature Flow (-12% speed):** Recommended for fiction and novels. Natural breathing cadence.
* 🪶 **Poetry & Recitation (-20% speed):** Tailored for poetry and dramatic recitation, honoring meter and verse pauses.
* 🐢 **Calm & Expressive (-18% speed):** Relaxed cadence for bedtime stories and language learning.
* 🎙️ **Conversational (+0% speed / 1.0x):** Natural human speaking rate for essays and biographies.
* ⚡ **Brisk Non-Fiction (+15% speed):** Faster playback for podcasts and technical manuals.
* **Speed Slider (-30% to +30%):** Fine-tune playback rate to exact percentages.
* **Pitch Slider (-4Hz to +4Hz):** Adjust vocal tone (`-2Hz` or `-3Hz` for a deep dramatic baritone; `-1Hz` for warm book narration).

### ✨ AI Polish for Spoken Audio
Enable **✨ AI Polish for Spoken Audio (Gemini)** to optimize scripts for speech synthesis:
* Phonetically spells foreign names and acronyms in Greek characters (`Keeton` ➔ `Κίτον`, `DNA` ➔ `Ντι-Εν-Έι`).
* Fully writes out numbers and years (`2006` ➔ `δύο χιλιάδες έξι`, `50%` ➔ `πενήντα τοις εκατό`).
* Cleans footnote markers (`[1]`), page headers, and URLs.

**What changed for listeners:**
* The script is no longer rephrased; only what is needed for correct speech is changed.
* Numbers are read in the right grammatical case ("ήταν τριάντα οκτώ βαθμοί", "στους σαράντα βαθμούς").
* Roman numerals, times and ordinals are read correctly ("Κεφάλαιο τέταρτο", "δέκα και μισή", "Λουδοβίκος ο δέκατος τέταρτος").
* Words written in CAPITALS for emphasis are no longer spelled out letter by letter.
* In long books, every foreign name is pronounced the same way from start to finish.

**When Gemini does not answer:** with **⏳ Wait** the audiobook waits for Gemini (per-minute limits, overload, a dropped connection) and asks again after growing pauses, as a translation does; after about 6 hours it stops, resumable. With **🔄 Auto-Fallback** it goes on with the text as written. Whatever is read as written ends the job with a note such as `⚠️ Audiobook ready! 6.3% of the text is read as written, without AI Polish for spoken audio, because Gemini was not answering.` (also in Session History), and so does AI Polish ticked without a Gemini key.

### 🎧 Built-In Pro Audiobook Player
* **In-Browser Playback:** Listen immediately without third-party media players.
* **Skip Buttons (⏪ 15s / ⏩ 15s):** Quick 15-second jumps.
* **Playback Speed Presets:** Select between `0.8x`, `1.0x`, `1.2x`, and `1.5x`.
* **Chapter Navigator:** Jump directly between book chapters.

### 📖 Reading Along
Audiobooks made with this version show **📖 Κείμενο** in the player. It opens the book's text under the player: the sentence being read is highlighted and kept in view, and a click on any sentence plays from there. Untick **Ακολουθεί την αφήγηση** to scroll freely while it plays.
* Each part of the recording (about a minute) is timed exactly; within a part, a sentence's time follows its length, so the highlight can run a second or two ahead or behind in long sentences.
* Audiobooks made before this feature have no timing; make the audiobook again to read along.

### Understanding Progress: "Audio Parts" vs "Pages"
The progress indicator displays:  
`Generating audio part 2 of 5...`
* To prevent connection timeouts with speech synthesis servers, text is synthesized in ~1,200 character paragraphs.
* When all parts reach 100%, they are concatenated into a **single seamless MP3/M4B file**.

---

## 5. Book Insights: Summaries, Synopses & Audio
*Book Insights read books in any of BookApp's eight languages: in Advanced Mode they write in Greek or English, as you choose; in Basic Mode in the book's own language.*


Open the **💡 Book Insights** tab. Upload a PDF, DOCX or EPUB (or press **📎 Use the document you already uploaded** to reuse the book from the Translate or Audiobook tab). The app shows how much readable text it found (words, estimated pages, language).

> A **Google Gemini API key** is required (the same free key used for AI Polish). Without one, the buttons stay disabled and a message explains how to add a key.

### ⚡ Basic Mode
* **📝 1-Click Summary** — a short summary (about 150–300 words) of the main ideas or plot.
* **📚 1-Click Synopsis** — a structured synopsis (about 800–1,200 words): subject, structure, themes, key developments, ending/conclusions.
* The text is written automatically in the **language of the book**.
* **💬 Ρωτήστε το βιβλίο** is in Basic Mode too (see [Ask the Book](#-ask-the-book)).
* The other kinds (characters, chapter by chapter, the story so far, blurb, quotes, study guide, timeline) each need a choice or two, so they are in Advanced Mode. A line under the two buttons says so, and its **⚙️ Προχωρημένη Λειτουργία** button switches there.

### ⚙️ Advanced Mode
| Summary types | Synopsis types |
|---|---|
| One sentence (20–40 words) · Short (150–300) · Extended (500–1,000) | Standard (800–1,200) · Extended (1,500–2,500) |

For each, choose the **output language** (Greek or English) and the **output format**: on screen, PDF, DOC/DOCX or TXT. The result is always shown on screen as well, and you can download it later in any format with the ⬇️ buttons.

**Word counts are guidelines.** For short documents the length is reduced automatically, so the text never contains padding or information that is not in the book.

### 📏 Minimum length
* **Synopsis:** needs at least **~1.5 pages of real text** (about 375 words). The app counts only meaningful text and ignores page numbers, repeated headers and links, so page counts of PDFs do not matter. For shorter documents the synopsis buttons are disabled, with an explanation.
* **Summary:** needs at least about 80 words.
* Scanned books (images only) have no text of their own. The panel says `📖 Σκαναρισμένο PDF: πρώτα διαβάζονται N σελίδες με Gemini Vision`, and the summary or synopsis reads them first (one request per page, shown in the progress), then checks the length and the language. Pages read for a translation or an audiobook are not read again. A scanned PDF uploaded as a comic is not summarised.

### ✅ Quality check before you see anything
Every text is checked automatically before it is displayed:
* correct language;
* the right length (one sentence for the one-sentence summary);
* headings for synopses;
* no names or numbers that do not appear in the book. A Greek name counts as the book's in any of its forms (Νίκος, του Νίκου, τον Νίκο), and 1.200, 1,200 and 1 200 are the same number. A long text may hold a few more names and numbers the check can't match;
* real condensation;
* a synopsis that genuinely differs from the summary.

Greek texts also get a proofreading pass. If a check fails, the text is regenerated once. If it still fails, you see an error instead of an unreliable text, with an **Αιτία:** line under it that says which check failed (for example *Το κείμενο βγήκε πολύ σύντομο: 820 λέξεις αντί για 1500–2500.*). Minor notes (e.g. length slightly outside the guideline) are shown above the result.

### 🎧 Listening
Press **🎧 Create audio** under any result. The final text is narrated exactly as written, with a Greek or English neural voice matching the text's language. Play it in the page or **⬇️ Download MP3**.

### 📊 The Book at a Glance
As soon as a book opens in Book Insights (in both modes), the **📊 Το βιβλίο με μια ματιά** card shows figures counted from its text on the server, **with no Gemini request** and no key needed:

| Tile | What it shows |
|---|---|
| **Λέξεις** | The words of the book's own text, and how many pages hold text (an EPUB: its sections). |
| **Ανάγνωση** | About how long it takes to read, at 230 words a minute. |
| **Ακρόαση** | About how long its audiobook lasts, at the narration's normal pace (about 155 words a minute). |
| **Διάλογος** | The share of the text that is dialogue: lines that open with a dash and text in quotation marks. |
| **Διαφορετικές λέξεις** | How many different words the book uses. |
| **Δυσκολία** | A rough level (Εύκολο, Μέτριο, Απαιτητικό) from the length of its sentences and words; for an English book its Flesch reading ease (higher is easier: 80 and more is easy, below 50 difficult). It measures sentences and syllables, not ideas: *Blindsight* reads as Μέτριο. Greek has no standard formula, so only the lengths count there. |

Below them: **the names that come back most often** (words written with a capital in the middle of a sentence and never in lower case; a Greek name's forms, *Ελένη* and *Ελένης*, are counted as one) and, under **Μήκος κεφαλαίων**, a bar for each chapter with its number of words (the chapters of **📑 Ανά κεφάλαιο**; a book without chapters is shown in equal parts). The figures are guides, not exact counts: a scanned PDF shows them once its pages have been read.

### 🔎 More About the Book
The **🔎 Περισσότερα για το βιβλίο** card (Advanced Mode) makes eight more kinds of text. Choose the **text language** first: the book's own, Greek or English. Like the summaries, each result shows on screen, downloads as PDF, DOCX or TXT, can be narrated, and is kept with the book: asking again gives the stored result at once, with no new Gemini requests. Each is checked before you see it (right language, nothing the book does not contain); a result that fails is not shown (the recap, blurb and study guide are first written once more).

| Button | What you get | How it is checked |
|---|---|---|
| **👥 Πρόσωπα & όροι** | The people (role, relations to others) and, for non-fiction or invented worlds, the key terms with a one-line definition, each with the page where it first appears. | A name or term the book does not contain is left out; the first page is found in the book itself. Only the work's own pages are read: not the title page, contents, acknowledgments, notes or licence, and not the names under epigraphs, so the author and quoted writers are not listed; in a book without chapter headings, its title page and a copyright or licence page before the story are left out too (so a free e-book's maker is not listed either). A named animal that takes part in the story (a pet, a horse) is one of the people. A Greek spelling with a Latin letter in it (*Gατος*) is not kept: the name shows as the book writes it and does not go to the Glossary. A person the book never names (*my wife*) may be listed, but never goes to the Glossary. A short form (“Szpindel”) joins its full name (“Isaac Szpindel”) and still goes to the Glossary; a ship, planet or place is a term, not a person. A description written in the wrong language is left out (the notes say how many), the name stays. |
| **📑 Ανά κεφάλαιο** | Two to four sentences for every chapter, under its title, with its pages. | Chapters come from the EPUB's chapters, or else from the PDF's bookmarks, the table of contents (even without page numbers) and chapter headings; a book without any is cut into equal parts. A very long part (a novel in a few long parts) comes in pieces of about 30 pages, shown as “(2/4)”, so its middle is summarised too. Acknowledgments, licences, contents and indexes are left out. A chapter the answer left out is asked again. |
| **📖 Ένα κεφάλαιο → 📖 Αναλυτικά** | One chapter you choose from the list (the same chapters, and pieces of long parts, as **📑 Ανά κεφάλαιο**), in detail: what happens, who appears, its key moments and how it ends, about 250–450 words with its pages. The button is a switch: pressed again, it hides the account (it stays lit while its chapter is shown); with another chapter or language chosen, it fetches that one. | Only that chapter is sent, so nothing after it can leak in. One request (and the Greek proofreading); a chapter asked again is shown without a request. |
| **🧭 Η ιστορία ως τώρα, έως σελίδα N** | A recap of everything up to the page (EPUB: chapter) you have reached, to pick a book up again. | Only the pages up to N are sent, so nothing later can leak in. |
| **📣 Οπισθόφυλλο** | An 80–130-word back-cover text that sets up the premise and stops before the ending or the twists. | Length and language. It also becomes the book's description in the e-reader catalogue (📲 Συσκευές). |
| **❝ Αποσπάσματα** | Up to 12 memorable passages, spread over the book, each with its page and a line on why it matters. | Every passage is searched for word for word in the book; one that is not found exactly is left out (the notes say how many), and a wrong page is corrected. Passages stay in the book's own language. |
| **🎓 Οδηγός μελέτης** | Themes, 8–10 discussion questions, an 8-question quiz and its answers. On screen each answer stays hidden under its question until you press **Απάντηση**, and **👁️ Όλες οι απαντήσεις** shows them all (the downloads keep the whole text). | It must have its four sections. |
| **💡 Βασικές ιδέες** | For non-fiction (an essay, science, history, business, a manual): the main thesis, 6–10 key ideas each with the book's evidence (examples, cases, data) and its page, up to 10 key terms, and 4–6 takeaways. A novel gets its central themes instead. | It must have its four sections; only what the book says. |
| **🕰️ Χρονολόγιο** | Up to 40 main events in the order they happen in the story (dates, years or seasons where the book states them), each with its page. | Page numbers must exist in the book. If putting them in story order fails, they stay in the order the book tells them, and the notes say so. |

**Where the result appears.** The progress bar, any message and the result appear below this card, and the page scrolls down to them on its own; **✕** at the top of a result closes it.

**Pages open the book.** A page cited in a result or an answer, such as `(σ. 42)`, `(p. 11–36)` or `(κεφ. 3)`, is a link: press the number and the book opens in the reader at that page (a translated book: its original next to the translation). A series recap's pages are the earlier books' and stay plain text.

**👥 → 📚 Glossary.** When the characters list is in Greek and the book is not, **➕ Ονόματα στο Γλωσσάρι** adds every name and term with its Greek spelling to the Glossary (General category), so a translation of the book writes them the same way everywhere.

**Requests:** a short book is one request for each of these. A long book is read in parts of about 45,000 characters (about one request per part), plus one more for the chronological order of the timeline; the blurb, the recap and the study guide use the same section notes as the summaries. With several Gemini keys the parts are read at the same time, two per key (up to six): the same requests and the same result, in much less time (Blindsight's characters: 15 parts in 36 seconds with 6 keys).

The same card also has **🕸️ Χάρτης σχέσεων** and **🗂️ Λεξιλόγιο** (below), **👥 Πρόσωπα ως εκεί** and **🕸️ Σχέσεις ως εκεί** in the row of the story so far, and **📚 Τα προηγούμενα της σειράς** for a book in a series.

### 🛡️ No Spoilers: Only What You Have Read
Write the page (EPUB: chapter) you have reached in the **🧭 Η ιστορία ως τώρα, έως** row, or press **📍 Από τη θέση ανάγνωσης** when KOReader or Readest has synced your position. Next to **🧭 Ανακεφαλαίωση**:
* **👥 Πρόσωπα ως εκεί** — the people and terms as you know them at that page: who they are and how they are related **so far**. Only the pages up to there are sent to the AI, so a later death, betrayal or twist cannot show. It is kept apart from the whole book's **👥 Πρόσωπα & όροι**, which the Glossary, the EPUB's Characters page and the series keep using.
* **🕸️ Σχέσεις ως εκεί** — the relationship map (below) of those people.

In **💬 Ρωτήστε το βιβλίο**, tick **🛡️ Χωρίς spoilers: μόνο από όσα έχω διαβάσει, ως** and write the page (it is filled in from your reading position when there is one). The answer comes only from the pages up to there; when it would lie further on, it says the book has not told it yet. A long book's chapter overview goes along only for the chapters that end by then. Such an answer shows **🛡️ ως τη σελίδα N** next to the question; the same question asked of the whole book is kept as a separate answer, and **🗑️** deletes only the one you press. A page before the book's text begins (a PDF's cover and blank pages; an EPUB counts chapters) is refused with where the text begins, e.g. *Το κείμενο του βιβλίου αρχίζει από τη σελίδα 4: διαλέξτε αυτή ή μεγαλύτερη σελίδα.*; the same goes for **Η ιστορία ως τώρα**, the characters so far and a whole series' questions.

### 🕸️ The Relationship Map
**🕸️ Χάρτης σχέσεων** draws the people of the book as points and their relations as lines, labelled (*αδελφή*, *συνεργάτης*, *αντίπαλος*…). It is made from **👥 Πρόσωπα & όροι**: when that list does not exist yet it is made first (and kept), then **one small request** reads the relations its descriptions state. A map needs at least two named people: for a book with fewer (a story whose narrator and his wife have no names) it says so plainly instead of offering to try again. Only links between two people of the list are kept, one per pair; a label in another language is left out (the notes say how many), the link stays. Bigger points have more relations.
* **Press a person** (or Tab to it and press Enter) to show only their relations; press again for all.
* The list of relations is under the map, so it can be read, copied, exported and narrated like every result.
* A crowded map (more than 25 relations) keeps the labels for when you point at a line.
* **🕸️ Σχέσεις ως εκεί** draws the map of **👥 Πρόσωπα ως εκεί** instead: only what you have read.

### 🗂️ Vocabulary and Anki Cards
**🗂️ Λεξιλόγιο** lists the book's hard words and expressions (rare, literary, idiomatic: for a learner of the book's language at an intermediate level), each with its meaning in the **text language** you chose, the sentence of the book it comes in, and its page. In the book's own language, the meaning is a short definition.
* **Every word is looked for in the book**: one that is not there is left out, a wrong page is corrected, a word written only with a capital (a name) is left out, and a meaning in the wrong language is left out (the notes say how many). Each dictionary form comes once; at most 200 words, spread over the whole book.
* **The book's own translation:** when the book has been translated into the text language, its translation goes along page by page, and the meaning given is the word the translation used. The notes say how many meanings are words of the translation.
* **⬇️ Anki (CSV)** downloads the words as a CSV file (UTF-8, comma-separated, no header row): the word (with its dictionary form), its meaning, the sentence, the page. In Anki: *File → Import*, choose the file, then map the fields to the front and back of your cards. Other flash-card apps and spreadsheets open it too.
* Requests: one per part of about 45,000 characters (24,000 when the translation goes along).

### 📚 Previously in the Series
For a book placed in a series (**📚 Σειρές**), the **📚 Πριν από αυτό το βιβλίο** box has **📚 Τα προηγούμενα της σειράς**: one text with a section for each earlier book, in order, on what happens in it (its ending included), and a last section on where the story stands now. Use it before starting the next book.
* It is written from what Book Insights already keeps of each earlier book: an extended or standard synopsis first, else its chapter by chapter, else a summary. So it is usually **one request**.
* An earlier book with none of these first gets a **synopsis of its own** (a short summary when it is short), made and kept with that book exactly as if you had asked for it there; it then also shows in the box. A comic or a book without readable text is left out (the notes say which).
* It is kept with this book and given again without requests until the series or the earlier books' texts change.
* It is offered for every book of a series after the first, even one too short to be summarised itself: it reads the earlier books, not this one.

### 💬 Ask the Book
Type a question in **💬 Ρωτήστε το βιβλίο** and press Enter or **💬 Ερώτηση**.
* The answer comes only from the book's text, with the pages it rests on, for example `(σ. 42)`. When the book does not answer the question, it says so instead of guessing.
* The box has a card of its own, in both modes.
* It is written in the language of the question (in Advanced Mode, or in the text language you chose in the card above).
* A Greek answer about a book in another language may quote the book's own words, or keep a name the way the book writes it (for example *Siri Keeton*): it is still shown. Only an answer in the wrong language is asked again and, if it stays so, not shown.
* A book of up to about 350,000 characters (about 200 pages) is sent whole. For a longer one, a small request to a light model first turns the question into search words in the book's own language (a Greek question about an English book shares no word with it), and the pages that hold them are sent, with the pages next to them. When none matches, pages spread over the whole book are sent. A **📑 Ανά κεφάλαιο** made earlier goes along as an overview, which helps questions about the whole story or its ending.
* Each question is **one large Gemini request**. The same question asked again is answered from the cache.
* **🛡️ Χωρίς spoilers:** tick it and write the page you have read up to: the answer comes only from those pages (see [No Spoilers](#-no-spoilers-only-what-you-have-read)).
* **↪ A follow-up question:** press **↪** on an answer, then ask (*"And what did he do then?"*). A line above the box shows which question you are following up (**✕** cancels it). The AI reads that question and its answer first (and the ones it followed, up to three), so *he* or *then* mean what they meant there; the answer still comes from the book. With **🛡️ Χωρίς spoilers**, an earlier answer is used only when it was asked up to the same page or an earlier one: one from further on is never read, and the question is answered on its own.
* **Pages open the book:** each page of an answer, such as `(σ. 42)`, opens the reader at that page.
* The last 30 questions and answers are kept with the book and shown under the box.
* **🗑️** next to a question deletes it and its answer. With two answers or more, **🗑️ Διαγραφή όλων** above them deletes them all (after you confirm). A deleted question can be asked again; it is answered from the cache without a new request.

### 📚 A Whole Series
Book Insights can take **all the books of one of your series together** (series are made in **📚 Σειρές**, in the Session History or the Translation tab).
* **Choose it:** under the upload, **📚 Ή μια ολόκληρη σειρά** lists your series that have books; choose one. Or, in a book of a series, press **📚 Όλη η σειρά μαζί** in its series box (now shown for the first book of a series too). The series takes the book's place: its name, how many books and words, its language; **✕** leaves it.
* **The card 📚 Ολόκληρη η σειρά** (both modes) lists the books in order (each with **📄 Άνοιγμα** to open it on its own; a comic or a book without text is listed as *εκτός* and left out) and has:
  * **📝 Περίληψη της σειράς**: the whole series in a few paragraphs.
  * **📚 Βιβλίο προς βιβλίο**: a section for each book (what happens in it, its ending included), then the series as a whole.
  * **👥 Πρόσωπα & όροι**: who is who across the series. A name met again in a later book is one entry (described as the latest book has them, spelt as the first book wrote them); a short form (*Siri*) joins the full name (*Siri Keeton*). Each says the books it is in and where it first appears, *(Βιβλίο 1, σ. 12)*. **➕ Ονόματα στο Γλωσσάρι** works as for a book.
  * **🕰️ Χρονολόγιο**: each book's events, in the series' order.
  * **🕸️ Χάρτης σχέσεων**: one map of the people of every book, each relation with the books it is in.
  * **🧭 Η σειρά ως τώρα, έως βιβλίο … σελίδα …**: the earlier books, then the book you are reading up to its page; with no page, up to the end of that book. Nothing from what follows.
  * In Advanced Mode, **Γλώσσα κειμένου** (the series' language: its first book's).
* **What it costs:** each of these is built from what Book Insights keeps of each book (its synopsis, its characters, timeline or map). A book that has none of it gets it first, made and kept **with that book**, exactly as if you had asked for it there, so a first run over a long series takes many Gemini requests, and every later one is quick. Characters, timeline and map are then merged without a request; the summary, the synopsis and the series so far take one more.
* **Ask the series:** with a series chosen, **💬 Ρωτήστε τη σειρά** answers from all its books, citing the book and its pages, *(Βιβλίο 2, σ. 45)*; press a page to open that book there. Books that fit (about 350,000 characters together) go whole; a longer series goes by the pages related to the question, with the synopsis of each book you have read in full. **🛡️ Χωρίς spoilers** asks for the book you are reading and, if you like, its page: only the books up to there, and that book up to its page, are read (no page: the whole of that book). **↪** follow-ups, **🗑️** and **🗑️ Διαγραφή όλων** work as for a book; the questions are kept with the series.
* **📊** shows the series at a glance: books, words, reading and listening time, dialogue, recurring names, each book's length.
* Each result is kept with the series (PDF, DOCX, TXT and 🎧 audio as for a book) and shown again when you choose the series; deleting the series deletes them (its books and their own insights stay).

### ⚠️ Messages you may see
| Message | What to do |
|---|---|
| Document too short / not enough text | Use a longer document. A scanned PDF uploaded as a comic is not read as text. |
| Language not detected | Choose the output language in Advanced Mode. |
| Gemini key required / key rejected | Add or correct your key with **🔑 Μηχανή AI & κλειδιά API**. |
| Strange characters (such as ``7^WYS`f7Taa]e``) from a PDF's title page or logo in the translation, the audiobook or a search | The PDF draws that text in a font BookApp cannot read as letters; such text is now left out. With AI (a Gemini key, AI Polish on), BookApp first reads those pages from their picture (Gemini Vision, one light request per page, step *📖 Reading pages with an unreadable font*), so their words are kept; the estimate counts these pages. Only pages where that text matters are read so: a title page, a logo, a page mostly in that font (a running header in it is no reason). Upload the PDF again and translate it. |
| Daily Gemini limit reached / too many requests | Wait, or add another key to the pool. |
| Connection problem | Check your internet connection and that the app is running. |
| Quality check failed | Press the button again; the AI will write a new version. |
| Audio or file export failed | Try again or choose another format. |

Generating the same text twice reuses the saved result (no extra API usage). Pressing a button again while a generation is running does not start a duplicate.

---

## 6. Session History & Task Management

The **Session History** panel at the bottom of the page tracks all jobs (with user accounts: your own jobs; administrators can choose whose jobs to see):
* **Each job** shows its kind and state in the interface's language (*Μετάφραση · ✅ Ολοκληρώθηκε*, *Audiobook · ❌ Σφάλμα · 98%*; in English *Translation · ✅ Complete*), and **⬇️ Έτοιμο** when its file is there to download.
* **Pages of 10:** the newest jobs first, 10 to a page. Under the list, **‹ Προηγούμενη** and **Επόμενη ›** go through the pages, with *Σελίδα 1 από 3 · 27 εργασίες* between them (on a phone, above them). The page you are on stays when the list refreshes during work; after you delete jobs it shows the last page still there. An administrator who chooses whose jobs to see starts again from the newest.
* **🙈 Απόκρυψη ιστορικού / 👁️ Εμφάνιση ιστορικού:** the history is shown by default; **🙈 Απόκρυψη ιστορικού** hides the list, its pages and **🗑️ Clear All** (the title and the 🔎, 📚 and 💾 buttons stay), and **👁️ Εμφάνιση ιστορικού** shows it again. The choice is kept in this browser, also after a reload.
* **Reload & Full Settings Restoration:** Clicking any history entry restores the document, output format, layout style, language direction, and page metrics.
* **It opens in the tab you are on:** in the 🏛️ Library it goes into the Library (its original or its translation, see [The Library](#-the-library-βιβλιοθήκη)); on the Translation tab a book opens there, also a translation you later made into an audiobook (showing its translation); on the Audiobook tab it opens there, with its audiobook if it has one, else ready to narrate. A book that was only narrated opens in the Translation tab ready to translate. On the Book Insights tab it becomes the document for the insights.
* **Interrupted Job Resumption:** If an AI translation was paused, clicking **Start Translation** continues from the saved checkpoint (`.direct_ai_checkpoint.json`).
* **Deleting Individual Jobs:** Click **✕** on any history item to remove it from database, queue, and disk.
* **Clearing All History:** Click **🗑️ Clear All** (with confirmation) to delete all jobs, books and results while preserving the translation cache. This can't be undone. A backup you made is kept (its file stays ready to download), and your series stay, without the deleted books.
* **Your work is kept until you delete it:** restarting BookApp never removes jobs, books or results, whatever their age or file name. As history only shrinks when you delete, remove what you no longer need to free disk space.
* **📚 and 📍 on a book:** its series and place in it, and how far your reading apps have got (see [Reading-Position Sync](#-reading-position-sync-koreader-readest)).

### 🏛️ The Library (Βιβλιοθήκη)
The **🏛️ Βιβλιοθήκη** tab keeps your own e-books **exactly as they are**, in any language, to download and to read on your e-reader. Nothing in it is translated or narrated unless you ask.
* **Upload:** drop books on the tab, or click to choose them (several at once): **EPUB, PDF, MOBI, AZW3/AZW, FB2, CBZ, CBR, DJVU, DOCX, RTF, TXT**, up to 250 MB each. Any language is accepted (a Dutch or Japanese book too): the Library does not read the text. The title, the author and the language come from the file where it states them (EPUB, PDF, DOCX, FB2), else the title from its name. The same file twice in your Library is refused; another format is a file of its own.
* **Each book** shows its format, size, language and date (*από μετάφραση* for a translation you put in), with:
  * **⬇️ Λήψη**: the file as you put it in.
  * **🌐 Αποστολή για μετάφραση**: a copy is uploaded to the Translation tab, as a file you chose there would be. That tab's checks apply then: a language BookApp does not translate is refused there with its message (the book stays in the Library), a language you have turned off is asked about. For PDF, DOCX, EPUB, CBZ and CBR.
  * **🎧 Δημιουργία audiobook**: a copy is uploaded to the Audiobook tab, the same way. For PDF, DOCX and EPUB.
  * **✏️ Στοιχεία**: a form for the title, the author, the **series** (one of yours, **➕ Νέα σειρά…** for a new one by its name, or **— Καμία σειρά —**) and the book's **number** in it (*3*, or *2,5* for a book between two; empty: no number), as the e-reader apps show them.
  * **🗑️ Διαγραφή**: after you confirm; it cannot be undone.
  * The buttons a format does not allow are greyed out (a MOBI is kept and downloaded, not translated).
* **From Session History:** with the Library open, click a book in Session History: a panel in the Library offers **📄 Το πρωτότυπο** (the file you uploaded, as it is) and, when the book has a finished translation, **🌐 Η μετάφραση** in the format you choose (EPUB, PDF, DOCX or TXT; a comic: PDF, CBZ or EPUB). The click never takes you to another tab while the Library is open; from the other tabs it opens the book there, as before.
* **From the Translation tab:** the book you have loaded there has **🏛️ Στη Βιβλιοθήκη** next to **➕ Add More**: the file as it is (its original) goes into the Library, before or without translating it.
* **A translation goes in on request:** on a finished translation, **🏛️ Στη Βιβλιοθήκη** (next to the download buttons) puts it in the Library in the output format you chose (EPUB, PDF, DOCX or TXT, with your layout), titled *Book (Ελληνικά)*. Translations never go in by themselves.
* **📚 Series:** the Library uses the series of **📚 Σειρές** (the same names as in the Translation tab), and a book shows its series and number, for example **📚 Harry Potter #3**. As a book comes in, BookApp puts it in a series **by itself only when it is certain**:
  * a book you put in from a job (from Session History, the Translation tab's file card, or a finished translation) takes that job's series and place;
  * a file that is exactly the file you uploaded for a book of a series (same content, any name) takes that book's series and place;
  * an EPUB or FB2 that names one of your series (as Calibre and most e-book shops write it, any capitals) goes into it, with the number it states.

  When it is only likely, the book shows a **💡 Προτεινόμενη σειρά** line instead, with **✓ Ναι** (put it in) and **✕ Όχι** (forget it): an EPUB that names a series you do not have yet (**✓ Ναι** makes it, *(νέα σειρά)*), or a file name much like a book's of one of your series (*Harry_Potter_3.epub* next to *Harry Potter 3*; never another number). Another user's series are never used. Change anything with **✏️ Στοιχεία**.
* **Managing the series (new, rename, the books' order, delete):** the **📚 Σειρές** button beside the series list opens the series window (the same as in Session History and the Translation tab). Each series shows its books, and how many of them are in the Library (**🏛️ 3 βιβλία στη Βιβλιοθήκη**). **🗑️ Διαγραφή** deletes the series only: its books stay in the Library and in Session History, in no series. To delete the books themselves, use **🗑️ Διαγραφή** on each book (choose the series in the list above to see only its books).
* **🌐 / 🎧 carry the series:** with **📚 Ένα βιβλίο σειράς που στέλνεται για μετάφραση ή audiobook μπαίνει και η νέα εργασία στη σειρά του** ticked (the default), a book of a series sent to translation or to an audiobook puts the new job in the same series at its number (at the end without one), so its translation uses the names of the books before it. Untick it to send books on their own; the choice is kept in the browser.
* **Search and pages:** the box above the list finds books by title, author or file name, and the series list next to it (when your books are in series) shows **Όλα τα βιβλία**, **Χωρίς σειρά**, or one series with its books by number; the list shows **10 a page**, the newest first. Under the list, **10 / 20 / 50 / 100 ανά σελίδα** shows more or fewer a page (kept in the browser; the book at the top stays in view).
* **On a phone** a book's buttons span the card with short labels (**🌐 Μετάφραση**, **🎧 Audiobook**), and the tab bar shows the four tabs in a row (each its icon over its name), 📚 Glossary, 📲 Devices and ❓ Help under them and 🔑 with its key status in a row of its own.
* **On your e-reader:** the Library's books are in the catalogue of **📲 Συσκευές**, in the **Βιβλιοθήκη · Library** folder (the books you uploaded are on its first page too), with a folder for each series inside it, its books numbered.
* **With user accounts:** your Library is yours alone; another user never sees it. An **administrator sees every user's books** (with the owner's name; **Τα βιβλία μου** shows only their own) and can delete any; in **✏️ Στοιχεία** of another user's book they choose among that user's series, and a new series is made for that user. Each user has a **storage limit** (1,024 MB until an administrator changes it under **Όριο χώρου ανά χρήστη**); the bar shows how much you use. Administrators see the whole server's disk use in **💾 Χώρος** (see *Disk space* below). A book that does not fit is refused with the reason: delete one or ask for a larger limit. **Administrators have no limit**, nor does the one user of an app without accounts.
* The Library is in your **💾 backup** and comes back with a restore (a book already there is left out), each book in its series again by the series' name.

### 🔎 Search in Every Book
**🔎 Αναζήτηση** (in Session History) finds a word or a phrase in all your books, in the originals and in the translations.
* **Accents and capitals don't matter:** *φαρο* finds *φάρο*, *ΦΆΡΟΣ* and *Φάρου*.
* **A word also finds its longer forms:** *φάρ* finds *φάρος* and *φάρου*; *light* finds *lights* and *lighthouse*.
* **Several words:** a page must hold all of them. **"A phrase in quotes"** (also «…») is found as written, word after word.
* Results are grouped by book, the most relevant first, with how many pages of each book match, and the lines around the words with the words marked. The first 60 pages are shown.
* **Press a result** to open the book in the reader at that page, with the words marked (a page of the original opens next to its translation, **Δίπλα-δίπλα**).
* **The index:** the first search indexes your books, one after another, in the background; the window shows *⏳ Ευρετήριο: 12/40 βιβλία* and fills in the results when it is done. A book that is new, translated again or edited (Review & Edit) is indexed again at the next search; a deleted book leaves the index. Comics are not indexed (their text is part of the pictures); a scanned PDF is, once its pages have been read.
* With user accounts, you search only your own books. No Gemini request is made: the search runs on the server.

### 💾 Backup & Restore
**💾 Αντίγραφο ασφαλείας** (in Session History) puts all your books in one ZIP file: the uploaded originals, the translations and their files, Book Insights, covers, the names lists, your series, your reading positions and the Glossary. Keep it safe, or use it to move your books to another BookApp server (for example from the Ubuntu server to the Synology).
1. **Make a backup:** press **💾 Δημιουργία αντιγράφου** (tick **Μαζί και τα ηχητικά βιβλία** to include MP3 and M4B audiobooks: a much larger file). The progress shows; when it is ready, **⬇️ Λήψη αντιγράφου** downloads it. A large library takes a few minutes; the file stays ready to download for 24 hours. A book being translated at that moment is left out (the message says how many).
2. **Restore:** choose the ZIP under **📥 Επαναφορά από αντίγραφο** and press **📥 Επαναφορά**. The books are added to yours. A book that is already here stays as it is; one that another user on this server also has comes in as a copy of your own. Glossary terms are added only where the Glossary has no term for that word, so your own spellings are never replaced.
* With user accounts, a backup holds your own books (an administrator's: also the books from before accounts), and a restore adds them to the account that restores them.
* **🏛️ The Library** is in the backup too, its books as they are, each with its series (by name) and number. A restore puts them back in your Library: a book already there is left out, and with a storage limit, so is one that does not fit (the message says how many). An older BookApp cannot restore a backup with Library books (it asks to be updated first); one without them is as before.
* A backup never contains Gemini API keys, user accounts or server settings. It is checked before anything is restored: a file that is not a BookApp backup, holds paths outside a book's folders, or does not fit on the server's disk is refused with the reason. A backup from anywhere is treated with care: the books' names and settings in it are cleaned as an upload's are, so even a tampered file can only bring in books.

---

## 7. Frequently Asked Questions & Troubleshooting

#### ❓ Can I download a translated book in another format without re-translating?
* **Yes!** Simply click **PDF**, **DOCX**, **EPUB**, or **TXT** and click **⬇️ Download**. The conversion happens in less than one second without making new translation calls.

#### ❓ Can I polish text directly in the Editor without uploading a file?
* **Yes!** Open the **Direct Editor**, paste your text, and click **✨ AI Polish**. The system processes your text and lets you download it as TXT, DOCX, PDF, or EPUB.

#### ❓ How are scanned PDFs translated? Do I need OCR first?
* **No OCR is needed.** The upload analyzer detects scanned PDFs and asks whether the file is a **📖 Book** or a **🎨 Comic**, with a guess already selected.
* **Book:** Gemini Vision reads the text of every page first, then it is translated like a digital book in any format. The text read also serves audiobooks and Book Insights.
* **Comic:** the interface locks to comic-safe options. The **Gemini Vision AI** reads the speech balloons, 3 pages at a time, inpainting backgrounds and drawing translated text in comic typography while keeping 100% of the artwork intact.
* Both need a Gemini key. See [Scanned PDFs](#-scanned-pdfs-page-images-only).

#### ❓ A comic job says "page(s) left untranslated" or "No text found on page(s)". What do I do?
* **Left untranslated (with a reason in brackets):** Gemini Vision could not read those pages, for example `HTTP 429 (rate limit)`, `HTTP 503 (overloaded)` or a timeout. Translate the file again: the pages already done come from the cache, so only the listed pages are sent again.
* **No text found:** usually the cover or full-page artwork. If one of those pages has balloons, translate again: a page found empty is always asked again, never reused.
* Pages that an older version saved in Latin letters (Greeklish) are translated again automatically.

#### ❓ How does Single-Pass Direct AI Translation speed up processing?
* Enabling **✨ AI Polish** with a Gemini API key translates and polishes in **one single parallel pass** (5 concurrent workers). It is **4x–8x faster**, avoids Google Translate 429 limits, and preserves glossary terms, entity consistency dossiers, and cover art.

#### ❓ How do I use the Smart Batch Queue?
* Drop **up to 20 files** into the Upload Card. Configure your Translation Settings below and click **▶️ Start Batch Translation**. The queue runs serially with parallel internal workers, per-item retry, pause/resume, individual download buttons, and a master **📦 Download All (ZIP)** button once all jobs finish.
* **🏆 Μέγιστη ποιότητα** is kept per book (see [Maximum quality](#-maximum-quality-advanced-mode)): each book's line shows whether its 2nd pass will run. EPUB and DOCX files keep their own format in the queue unless you pick another one, and a format kept as it is gets no 2nd pass.
* **After a restart or an update** (`docker compose up -d --build`) the queue comes back **paused**, each book with its own settings: press **▶️ Συνέχιση ουράς**. A book that was halfway goes on from its checkpoint.
* If you remove files before starting until only one is left, that file goes back to the normal Upload Card, with its style recommendation (**Εφαρμογή Προτεινόμενου**), cover check and single-file buttons.

#### ❓ What do the "🔄 Refresh" and "🔑 Μηχανή AI & κλειδιά API" buttons do?
* **🔄 Refresh** (at the top right, next to ΕΛ | EN): Instantly refreshes page state, session history, and server settings.
* **🔑 Μηχανή AI & κλειδιά API** (*AI engine & API keys*): Opens the window of the AI engine and the keys (the Multi-Key Pool) with individual slot status and auto-save capabilities. With user accounts everyone sees it, and it holds that user's own keys.

#### ❓ Can I translate older Word (.doc) files?
* Please open the file in Microsoft Word and save it as `.docx` before uploading.

#### ❓ How much of my Gemini quota did a job use?
When a translation, audiobook or Book Insights result finishes, a notification shows how many Gemini requests and tokens it used. The settings window (🔑 Μηχανή AI & κλειδιά API) shows today's total (with user accounts, your own).

#### ❓ Where are my API keys stored?
Only on the computer that runs BookApp. The page shows them masked (for example `AIzaSy...4f2D`), and your browser no longer keeps a copy. To replace a key, type the new one into its slot and save. With user accounts, your keys are kept for your account only: other users, administrators included, never see or use them.

#### ❓ Do other users use my Gemini keys?
No. With user accounts every user adds their own keys, and only that user's jobs use them: translations, audiobooks, AI Polish, Book Insights and the documents that user puts in the batch queue. An administrator sees none of them, not even masked. If your keys reach their daily limit, only your jobs wait for the renewal.

#### ❓ Can I use BookApp from my phone or another computer safely?
Yes. On a server shared by several people, your administrator switches on **user accounts**: you sign in with your username and password (see [Signing In & Your Account](#-signing-in--your-account)). For a single person at home, your administrator can instead turn on **device pairing**. Then, in 🔑 Μηχανή AI & κλειδιά API → 📱 Συσκευές, create a link and open it once on the new device; after that it just works, with no password. Devices you haven't paired are refused, and you can revoke a device at any time.

#### ❓ How do I put BookApp on my iPhone or iPad home screen?
Open BookApp in Safari, tap **Share** (the square with the arrow) and then **Add to Home Screen**. The shortcut shows BookApp's icon (a stack of books) and the name **BookApp**, and opens the app in Safari. The same icon shows in the tabs of Chrome, Firefox, Safari and Edge, and on Android's home screen. A shortcut or bookmark made before the icon existed keeps its old letter: delete it and add it again. A browser may also need a reload (or a restart) to update the tab icon.

#### ❓ A downloaded file opened over the app on my iPhone and I could not go back.
On an iPhone or iPad a file opened in the page covers BookApp; in the Home Screen app (since iOS 26 every Home Screen shortcut opens as one) there is then no way back. Now, on every iPhone and iPad, in Safari or the Home Screen app, each download (a translation, an audiobook, the bilingual edition, a Book Insights PDF, DOCX, TXT or MP3, the History's links) opens the iPhone's **Share** sheet: choose **Save to Files**, **Books**, **Mail** and so on, and BookApp stays where it was. If the file took a while to prepare, a bar **✅ The file is ready** appears at the bottom: tap **📤 Save or share**. On computers and Android, files download as before.

#### ❓ Do I need to pay for an API key?
* **No.** Microsoft Edge neural voices are free, and so is a Google Gemini API key from Google AI Studio. Translation without any key uses Google's free web service and MyMemory, but Google currently refuses most automated requests, so a long book without a key may stop with a message. A free Gemini key makes translation reliable; it is also needed for AI Polish and for scanned PDFs (books and comics). A Claude or OpenAI key can be used instead of Gemini, but it is paid per request: see [Claude and OpenAI](#-claude-and-openai-optional-paid-ai-engines).

#### ❓ How long does translation or audio generation take?
* Small documents (1–5 pages): **2 to 10 seconds**.
* Medium documents (20–50 pages): **20 seconds to 1.5 minutes**.
* Full books (200–500 pages): **3 to 12 minutes** (and `0 ms` for cached chunks).
* Scanned Graphic Novels (~60 pages): **~1.5 to 3 minutes**.

#### ❓ What happens if Google Translate hits a temporary rate limit (HTTP 429)?
* BookApp waits as long as Google asks, then uses MyMemory within its daily limit and, if you saved a Gemini key, lets Gemini translate (this uses your Gemini allowance). The finished job tells you which engine translated. Without a key, a book that cannot be translated stops with a clear message; it is never handed out half translated.

#### ❓ The job says some preformatted blocks were kept untranslated. Why?
* EPUB books sometimes hold program code or tables in preformatted blocks. Translated code would be broken code, so blocks that look like code stay as they are, and the job tells you how many. Poems, verse and letters that the book itself marks as such are always translated.

#### ❓ Text I copy from an exported PDF looks odd (spaces, hyphens, Greek accents).
* PDFs exported by BookApp from 23 Nov 2026 copy and search as the book's own characters. Export older translations again (the download buttons do it in seconds). Quotations in Arabic, Hebrew or Indic scripts still copy out as glyph forms, although they look right on the page.

#### ❓ The audiobook stopped with a voice outage message.
* A short network drop is waited out in the voice you chose. If Microsoft's voice service cannot be reached for about a minute, the audiobook stops and offers **Resume**: the parts already narrated are kept and reused.
* The server checks once a day that Microsoft's voices answer. While they do not, administrators (everyone, without user accounts) see a red **🔇 Microsoft's voices do not answer** banner with **🔄 Check now**; it goes by itself when they answer again. Until then audiobooks cannot be made; the administrator updates BookApp (a newer edge-tts) if it lasts.

#### ❓ What happens if I don't enter a Gemini API Key?
* The application automatically enables **Free Mode** (indicated by the `🆓 Free Mode` badge). Translations use Google Translate, editorial typography rules are applied, and audiobooks use Edge-TTS neural voices completely free. If **✨ AI Polish** is ticked anyway (Basic mode ticks it), the finished book says that the free engine translated it because there was no Gemini key.

#### ❓ What happens if the Gemini daily quota is reached?
* The application distinguishes momentary burst limits (15 RPM) from daily exhaustion. If daily quota is reached:
  * With **Gemini Multi-Key Pool**, it automatically rotates to backup keys (Slots 2–8).
  * **The Gemini key window says what is waiting:** a box at the bottom shows whether the daily limit is used up on every key and when it renews, which models reached their limit on how many keys (for example `gemini-3.5-flash: daily limit on 2 of 3 keys — again at 10:00`), and which of your jobs wait for the renewal. Each slot badge also shows `🟡 Active · 2 models at their limit`. The times are in your own clock, and the box updates every few seconds while the window is open.
  * If all keys in the pool are exhausted:
    - By default (`quota_behavior="wait"`), translation and audiobook generation **pause cleanly at disk checkpoint** (`.direct_ai_checkpoint.json` / `.comic_vision_checkpoint.json`) and **wait for quota reset**.
    - The system displays a live countdown timer in the UI.
    - **Automatic Resumption:** The background quota monitor automatically resumes paused jobs and queued batch items the second the cooldown expires or as soon as new working keys are saved in Settings!
    - **With user accounts** the limit is per user: when your keys are used up, only your batch documents wait, and the queue goes on with the other users' documents. Yours continue by themselves when your limit renews, or at once when you save new keys.
    - It **never hands the book to** plain Google Translate or unpolished text unless you deliberately choose the `fallback` option: Gemini not answering for a while (per-minute limits, overload, connection) is waited out too, and asked again after growing pauses. A rare passage Gemini cannot translate at all is the only exception, and the finished book's ⚠️ note says so.
    - Graphic novels and comics also strictly respect this mode, pausing page-by-page rather than outputting unpolished or plain text: on a comic with real text in its balloons (a digital PDF) the free engine writes a draft of each balloon and Gemini polishes it; when Gemini is not answering for a while the page waits like a book, and a balloon whose polish came back unusable keeps the draft, which the finished comic's ⚠️ note counts.

#### ❓ Why does the reader voice stumble on foreign names?
* Use **AI Polish for Spoken Audio (style="audiobook")**, which phonetically transcribes foreign names into Greek characters (`Keeton` ➔ `Κίτον`, `DNA` ➔ `Ντι-Εν-Έι`) and spells out all numbers in full Greek words.

#### ❓ Can I ask the book a question without spoilers?
* Yes. In **💬 Ρωτήστε το βιβλίο** tick **🛡️ Χωρίς spoilers** and write the page (EPUB: chapter) you have read up to; only those pages reach the AI. **👥 Πρόσωπα ως εκεί**, **🕸️ Σχέσεις ως εκεί** and **🧭 Ανακεφαλαίωση** do the same. With KOReader or Readest synced, the page is filled in from where you stopped. See [No Spoilers](#-no-spoilers-only-what-you-have-read).

#### ❓ The search finds nothing in a book I just translated.
* The book is indexed at the first search after it changed: the window shows *⏳ Ευρετήριο* while it works and searches again when it is done. Comics are never indexed (their text is part of the pictures). A scanned PDF is indexed once its pages have been read (by a translation or by Book Insights).

#### ❓ How do I make Anki cards from a book?
* In Book Insights (Advanced Mode), choose the **Γλώσσα κειμένου** of the meanings (e.g. Ελληνικά for an English book), press **🗂️ Λεξιλόγιο**, then **⬇️ Anki (CSV)**. In Anki: *File → Import*, choose the file and map its four fields (word, meaning, sentence, page) to your note type. When the book has a Greek translation, the meanings are the words that translation used.
