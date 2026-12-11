# 🛠️ Administrator & Deployment Manual
### AI Book Companion · DocTranslate & AudioBook

This manual is intended for System Administrators, DevOps Engineers, and technical maintainers responsible for deploying, configuring, monitoring, and scaling **AI Book Companion** (DocTranslate & AudioBook) in local, on-premises, or cloud server environments.

---

## 📑 Table of Contents
1. [Technical Architecture](#1-technical-architecture)
   - [What Uses Gemini (AI Tokens) and What Does Not](#what-uses-gemini-ai-tokens-and-what-does-not)
2. [System Prerequisites](#2-system-prerequisites)
3. [Step-by-Step Installation](#3-step-by-step-installation)
   - [3.1 Ubuntu Server with Docker](#31-ubuntu-server-with-docker)
   - [3.2 Ubuntu Server without Docker (Python + systemd)](#32-ubuntu-server-without-docker-python--systemd)
   - [3.3 Synology NAS with Docker (Container Manager)](#33-synology-nas-with-docker-container-manager)
   - [3.4 Synology NAS without Docker (Python + Task Scheduler)](#34-synology-nas-without-docker-python--task-scheduler)
   - [3.5 Windows with Docker (Docker Desktop)](#35-windows-with-docker-docker-desktop)
   - [3.6 Windows without Docker (Python)](#36-windows-without-docker-python)
   - [3.7 First Sign-In (every server installation)](#37-first-sign-in-every-server-installation)
4. [Production Deployment](#4-production-deployment)
   - [Option A: Windows Service (NSSM)](#option-a-windows-service-via-nssm)
   - [Option B: Linux Systemd Service](#option-b-linux-systemd-service)
   - [Option C: Docker & Docker Compose](#option-c-docker--docker-compose)
   - [Nginx Reverse Proxy Configuration with SSE](#nginx-reverse-proxy-configuration-with-sse)
   - [User Accounts & Administrators (sign-in)](#user-accounts--administrators-sign-in)
   - [HTTPS for User Accounts (Caddy, nginx, Synology DSM)](#https-for-user-accounts-caddy-nginx-synology-dsm)
   - [Microsoft Voices: Daily Check & Updating edge-tts](#microsoft-voices-daily-check--updating-edge-tts)
   - [Gemini Models & Microsoft Voices: Kept Up to Date](#gemini-models--microsoft-voices-kept-up-to-date)
   - [Going Back to the Previous Version (Rollback)](#going-back-to-the-previous-version-rollback)
   - [Capacity: How Many Users, What Hardware](#capacity-how-many-users-what-hardware)
   - [Several Users at Once: Load Test](#several-users-at-once-load-test)
5. [Storage Layout & Data Management](#5-storage-layout--data-management)
   - [Directory Structure](#directory-structure)
   - [REST API Administration Endpoints](#rest-api-administration-endpoints)
   - [Automated Storage Housekeeping](#automated-storage-housekeeping)
6. [Automated Test Suite Execution](#6-automated-test-suite-execution)
   - [Live checks (tests/live/)](#live-checks-testslive)
   - [Tests on Linux (GitHub Actions)](#tests-on-linux-github-actions)
7. [Technical Troubleshooting](#7-technical-troubleshooting)

---

## 1. Technical Architecture

The application implements an asynchronous, event-driven API architecture:

```
┌────────────────────────────────────────────────────────┐
│                   Web Browser (Client)                 │
│         Single Page App (HTML5 / Vanilla JS / CSS)     │
└──────────────┬────────────────────────▲────────────────┘
               │ REST API (JSON/Files)  │ SSE Streaming
               ▼                        │ (/api/progress)
┌───────────────────────────────────────┴────────────────┐
│               FastAPI / Uvicorn Server                 │
│ ┌────────────────────────────────────────────────────┐ │
│ │  Job Manager (In-Memory + Disk Recovery Fallback)  │ │
│ └────────────────────────────────────────────────────┘ │
│ ┌──────────────────────┐    ┌────────────────────────┐ │
│ │  Format Preserver    │    │      TTS Engine        │ │
│ │  - python-docx       │    │  - edge-tts (Neural)   │ │
│ │  - PyMuPDF (fitz)    │    │  - Streamed MP3 Chunks │ │
│ │  - EbookLib / BS4    │    │  - Nestoras, English   │ │
│ └──────────────────────┘    └────────────────────────┘ │
└──────────────┬────────────────────────┬────────────────┘
               │ Outbound HTTPS         │ Outbound WSS/HTTPS
               ▼                        ▼
      Google Translate API     Microsoft Speech Services
      (client=gtx endpoint)     (Neural Voices: el-GR, en-US)
```

### Core Backend Components
* **FastAPI & Uvicorn:** Asynchronous, non-blocking Python ASGI web framework with connection keep-alive.
* **SQLite Persistence Layer (`data/bookapp.db`):** Persistent job state management in WAL mode (Write-Ahead Logging) with thread-safe locking. Recovers orphaned `running`/`queued` jobs on startup (`db_reset_orphaned_running_jobs`), stores complete metadata (`output_format`, `layout_mode`, `source_lang`, `target_lang`, `ai_polish`, `reading_direction`, `total_pages`, `done_pages`), and heals broken file paths (`_heal_file_path`) for zero data loss across reboots.
* **Smart Batch Queue Engine (`backend/queue_manager.py`):** Serial batch execution engine with a default limit of `MAX_QUEUE_ITEMS = 20` files per batch (max 250 MB per file). Supports dynamic setting synchronization on `POST /api/queue/start` (`apply_settings_to_queued_items`), mixed-batch comic protections (auto-disabling Auto-Start on mixed queues and preserving `layout_mode="comic"`), isolated child `asyncio.Task` per document, item retry (`POST /api/queue/{job_id}/retry`), pause/resume, and ZIP bundling (`GET /api/queue/download-all`, returning HTTP 409 while items are in progress). Automatically pauses the queue if a document encounters quota exhaustion with `quota_behavior="wait"` without failing over to plain translation. A background watchdog loop (`_quota_auto_resume_monitor` in `backend/main.py`, ticking during FastAPI lifespan) continuously monitors pool key cooldowns via `GeminiKeyPool.check_cooldowns()`, resetting the circuit breaker and automatically resuming paused jobs and queues from their disk checkpoint the instant cooldown expires or new keys are saved in settings. **🏆 Maximum quality per book:** `QueueItem.max_quality` (saved in `data/batch_queue.json`; a queue saved by an older version loads it as `False`) is set from `max_quality` of `POST /api/queue/add`, and by `POST /api/queue/start` when its body carries `max_quality` (the page sends it with the form's settings, i.e. when the user changed a setting, the box included, since the queue was loaded; otherwise no body and each book keeps its own); it is kept only for a book (never a comic) with AI Polish (`_max_quality_for`), and `_execute_queue_item` sets the job's `max_quality` from it (before, a queued job always had `False`). The translation then applies its usual rule: a format-preserved output (EPUB→EPUB, DOCX→DOCX, `ai_in_place`) records `revision_report = {"status": "skipped", "reason": "format_preserved_output"}`; the page's queue line says so in advance (**🏆 όχι σε EPUB→EPUB**) and the box's warning tells to choose another format. A restart restores the queue paused (`restore_queue`), each item with its own settings, and the page refills the form from the first pending item (the box too).
* **Security, Upload Validation & Path Hygiene Guard (`backend/main.py` & `job_manager.py`):** Enforces universal path-traversal validation via `_validate_job_id()` / `is_valid_job_id()` across all endpoints (`/polish`, `/download`, `/cover`, `/jobs/*`, `/preview`, `/debug/extract`). Streaming upload parser validates the 250 MB size limit (`HTTP 413`) without OOM, sanitizes Windows-reserved filenames (`CON`, `NUL`, `<>:"|?*`), caps a name's stem at 100 characters at a word boundary (`_MAX_STEM_CHARS`; outputs add `_translated_greek.pdf`, `.revision-tmp` and so on, Windows paths stop at 260 characters and Linux names at 255 bytes, so 200-character download names used to fail with `OSError`), writes the upload to `temp/uploads/tmp/<uuid><ext>` without the name, turns a storage `OSError` (disk full, permissions) into an HTTP 500 with a readable message (the browser's upload progress comes from `XMLHttpRequest` in `frontend/app.js` `uploadWithProgress`, since `fetch` reports none; its 401/403 answers go through the same sign-in redirect as `fetch`, `window.__bookappAuthRedirect` in `auth.js`), checks file magic headers (`PK`, `%PDF`), prevents **Zip Slip** vulnerabilities in CBZ extractions (`_safe_extract_zip`), and validates voice IDs and prosody bounds.
* **Semantic Cache Layer (v5):** SHA-256 content-hash caching (`data/bookapp.db`, table `translation_cache`) for the free engine's texts (`google`, keyed `google_v2`), AI-polished batches (`gemini_polish_v5` hashing the entire `system_prompt` so styles and languages never collide), Claude and OpenAI (`paid_v1:<engine>:<model>`), and comic Vision detections (`gemini_comic_vision_v2`). Rejects corrupted or MyMemory error payloads before caching; refused answers are never stored. Each entry records `last_used` (every reuse moves it on). Telemetry via `GET /api/cache/stats`. **Kept within bounds** once a day (`backend/housekeeping.py`, [below](#automated-storage-housekeeping)): the entries of older versions go (their keys are never computed again: `CACHE_ENGINES_IN_USE` in `database.py` lists what the code reads, and `test_database_and_cache` checks the code against it), entries unused for `cache_max_days` (default 180) go, above `cache_max_mb` (default 500) the least recently used go down to 90 %, and `VACUUM` gives the room back to the disk.
* **Storage Auto-Cleanup Garbage Collector (`backend/storage_cleaner.py`):** Removes scratch files older than the retention window (loose audio chunks, `temp/previews/`, partial uploads in `temp/uploads/tmp/`, extractions) and true orphans: upload folders with neither a job record nor outputs, and output folders older than 7 days with neither a job record nor user files. It never removes a recorded job at any age, and removes no job folder if the database can't be read (`POST /api/admin/cleanup`, default 48 h).
* **Graphic Novel & Manga (RTL) Comic Engine (`backend/comic_translator.py`, `backend/exporter.py`):** Prioritizes full Gemini Flash Vision models, supports Japanese Manga RTL reading progression, clamps `box_2d` to `[0..1000]`, sanitizes Greek uppercase dialytika (`ΐ`/`ΰ` ➔ `Ϊ`/`Ϋ`), renders balloons via a two-pass non-blank layout engine down to `3.0pt` with `Arial Narrow` fallback, sorts CBZ pages naturally (`page_1`, `page_2`, ..., `page_10`), and serializes concurrent vision checkpoints via `asyncio.Lock` and UUID temporary files.
  * **Vision quality gate (`_comic_items_problem`, used by `_take` in `_detect_comic_balloons_vision_async`):** an answer in Latin letters (Greeklish: three or more Latin words the original balloon doesn't have, outweighing the Greek letters) or with mixed scripts goes to the next model. Greeklish is never kept; mixed scripts stay the last resort. An empty answer is checked by a second model, and accepted only if no model saw text. Cache and checkpoint entries that fail the gate are asked again (the new answer replaces the cached one); empty pages are never checkpointed.
  * **One spelling per name:** Vision returns a `names` map per balloon (`{"NAME IN THE ORIGINAL": "NAME IN THE TRANSLATION"}`). Each page's prompt lists the names already used (`known_names`, up to 60). Before rendering, `_harmonize_comic_names` gives each name one spelling on copies of the answers: the glossary's (`load_glossary(style="comic")`), otherwise the one most pages used. Spellings that differ only in their last two letters are Greek cases and stay.
  * **Notes and log:** the job notes give the untranslated pages with the most common Vision error, and the scanned pages where no text was found. The log names each failed page: `Page N left untranslated: Vision AI failed (…)`.
  * **Balloon shapes (`_find_balloon`, `_plan_in_balloon`, `_paint_balloon`):** before drawing, the page is rendered once at 2× (`_BALLOON_ZOOM`). For each Vision box the commonest colour in the box is the paper; a scanline flood (`_flood`, Pillow and `bytes.find` only, no numpy) fills the paper from the box's middle up to the outline, widening the window twice when the paper reaches its edges. Spots the flood can't reach inside the balloon are the letters, giving the true lettering extent and its size (line height ÷ 0.73). The cover is a PNG in the paper colour, masked to the balloon (outline and artwork stay). A balloon holding one text lays it out line by line in the balloon's width at each height; two texts in one balloon keep their own boxes. Size caps: 1.12 × the larger of the text's own lettering and the page's median (at least 4.5pt, at most 13pt). No balloon found (text on the artwork, paper under 35% of the box, flood leaking past the largest window): the old rectangle. Text too long for its balloon falls back to `_plan_balloon_layout` with a backdrop in the paper colour where it leaves the balloon.
* **Greek Editorial Typography & Scripted Sanitization Pass (`backend/typography.py`):** 1.25M words/sec publishing engine that performs automated multi-stage editorial remediation: cross-lingual tokenizer bleed & foreign script removal (Polish `-łεś`, Hebrew, Armenian, Arabic, Ge'ez, Devanagari, Vietnamese words, Latin homoglyphs `k` ➔ `κ`, `pt` ➔ `πτ`, `an` ➔ `αν`, `for` ➔ `φορ`, `ti` ➔ `τι`, `Ta` ➔ `Τα`), code leak purge (`iterrows` ➔ `ίσως`), foreign word elimination (`podría` ➔ `μπορούσε`, `στην hull του` ➔ `στο κύτος του`, `Gang` ➔ `Συμμορία`), comedic calque & false friend fixes (`κατινιάσει τα πέταλα` ➔ `τινάξει τα πέταλα`, `άλωσε το πληκτρολόγιο` ➔ `άρπαξε το πληκτρολόγιο`, `αλόγους της Παναγίας` ➔ `αλογάκι της Παναγίας`, `το σκιασμένο πάνθηρα` ➔ `το σκιασμένο πλαίσιο`, `για ζήση` ➔ `για βιοπορισμό`, `να το λείψω` ➔ `να ζήσω χωρίς αυτό`, `ανθρωπάκια της κάψουλας` ➔ `άνθρωποι των λοβών`, `Είναι μια παρθένη, Σουζ` ➔ `Είναι μια παραίσθηση, Σουζ`), OCR/MT double accent cleanup (`σκύλί` ➔ `σκυλί`) while strictly preserving legitimate Greek enclitics (`το όνομά μου`, `κάνοντάς τα`), machine translation stutter elimination (`ο Σπίντελ ο Σπίντελ` ➔ `ο Σπίντελ`), translated URL restoration, standard Greek publishing quotes (`«...»`), dialogue em-dashes (`—`), and the modern Greek Rule of Final 'ν' (`δε/δεν`, `μη/μην`).
* **Final Output Refinement & Quality-Control Stage (`backend/output_refiner.py`):** Independent, local-only (no API calls) stage invoked as the last step of `main._run_translation()` (after export, before `status="done"`) and `tts_engine.generate_audiobook()` (after assembly, before the `tts_tmp_*` chunk directory is removed). Each hook is wrapped in its own `try/except`: a failure is logged with traceback and the original output is kept; the job still completes. **Translations:** `refine_text_content()` applies conservative deterministic fixes (function-word stutters, accented monosyllables, final-ν, hyphenation, punctuation spacing, blank lines, three unambiguous calques). Ambiguous patterns are reported only. Layout-aware: `poetry`, `preserve` and `comic` skip whitespace changes; French-family targets keep the space before `; : ! ?`. Safety guards revert on page-marker change, paragraph-count change or >10% length drift. `refine_translation_output()` writes via `mkstemp` + `os.replace` (staging names end in `.refine-tmp`, never `.txt`). It re-exports PDF/DOCX/EPUB into a staging directory first, swaps the document after the text, and rolls the text back if the document swap fails. Flows that preserve formatting (comic, in-place DOCX/EPUB) pass `allow_reexport=False` and are inspection-only (`status="inspected"`). **Audiobooks:** `refine_audiobook_output_async()` checks the header (MP3-in-M4B fallback without ffmpeg accepted), mutagen duration, truncation (final size ≥ Σ chunk sizes) and section continuity against `expected_indices` (segments whose cleaned text is empty are excluded). It re-synthesises up to `MAX_AUDIO_HEAL_CHUNKS = 25` failed sections through the existing `_tts_chunk_with_retry`, re-assembles with the existing concat/M4B exporter into a staging file, validates it, then atomically replaces the original. ID3 tags are written only when `TIT2` is missing. **Configuration:** setting `final_refinement_enabled` (default `true`, `GET/POST /api/settings`), env var `FINAL_REFINEMENT_ENABLED` (takes precedence over the setting), and per-request `final_refinement` on `/api/translate`, `/api/audiobook` and `/api/polish`. Queue items follow the global setting. The UI shows the toggle only in Advanced Mode; the stage stays active by default in Basic Mode. **Result:** a compact `refinement_report` (status, corrections, issues, missing sections) is persisted in the job metadata and exposed via `GET /api/status/{job_id}` and SSE.

* **Book Insights (`backend/book_insights.py`):** Summaries, synopses and their audio, built only on existing services.
  * **Reused services:** `parsers.parse_document` for extraction (cached per path and mtime, run with `asyncio.to_thread`); `ai_polisher._call_gemini_api` for generation (key pool rotation, `GeminiRateLimiter`, quota circuit breaker, SQLite `gemini_polish_v4` cache, `sanitize_ai_output`); `output_refiner.refine_text_content` to post-edit Greek; `exporter.export_text` for PDF/TXT, plus python-docx headings and bullets for DOCX; the `tts_engine` chunk helpers for audio (`split_into_chunks`, `_tts_chunk_with_retry`, `_concatenate_mp3s`, `tag_audiobook_file`), validated by `output_refiner.inspect_audiobook_quality`.
  * **Job isolation:** `generate_audiobook()` is deliberately **not** used because it updates job state. Results are stored under `temp/outputs/<job_id>/insights/` (`<type>_<lang>.json` plus exports and MP3), a sub-folder the translation download fallback and the queue ZIP bundler never read. Deleting a job removes its insights.
  * **Eligibility:** meaningful words exclude page-number lines, URLs and short repeated non-sentence lines (running headers). `WORDS_PER_PAGE = 250`, `MIN_SYNOPSIS_WORDS = 375` (1.5 pages), `MIN_SUMMARY_WORDS = 80`. Ineligible requests are rejected with HTTP 422 before any API call.
  * **Targets:** 20–40, 150–300, 500–1,000, 800–1,200 and 1,500–2,500 words, capped by a source-length ratio (0.35/0.5/0.6/0.85) for short documents.
  * **Language:** `detect_language()` returns `greek` / `english` / `other` / `None`. Basic Mode writes in the source language (`other` makes the model write in the source language; `None` returns HTTP 422).
  * **Long documents:** above `SINGLE_PASS_CHARS = 90,000` characters the text is split into ~45k-character sections. Each section is condensed into notes in the source language (2 concurrent calls, cached and shared across types and languages). The notes are condensed again above 120k characters.
  * **Quality gate (`validate_output`):** critical checks cover:
    * wrong language, or more than 4% Latin-script words in Greek outside «quotes»;
    * leaked prompt text;
    * a one-sentence summary that isn't exactly one sentence of 15–50 words;
    * length below 60% or above 180% of the target, or above 90% of the source;
    * unknown numbers of three or more digits: more than `unmatched_numbers_allowed(words)` (1 up to 1,599 words, then one more per 600 words: 2 at 2,000). A number matches in any thousands style (`1,200`, Greek `1.200`, `1'200`, a no-break, figure, thin or narrow space, and a plain space as typeset books print it: `1 200`). In a book that uses plain spaces, `1 200` can't be told from `1` and `200`, so both count as its own;
    * capitalised names absent from the source (same-language outputs only): more than `unmatched_names_allowed(words)` (3, then one per 400 words: 5 at 2,000; the other kinds in `insights_more.py` use the same limit). A name matches without accents and without its Greek case ending (`_name_key`: Νίκος, Νίκου and Νίκο are one name) or an English `’s`;
    * shingle similarity above 0.6 with the paired summary or synopsis.

    One regeneration is made with the rejection reasons and `bypass_cache=True`. Output that still fails is never stored or shown (`ai_output_rejected`). The task's error then also carries `reasons`: one Greek sentence per failed check (`rejection_reasons()`, also for the other kinds' messages; details it doesn't know are left out), shown under the message as **Αιτία:** and paired in `i18n.js` for the English screen. `test_insights_quality_gate.py` reads every check's message from the code and fails when one has no reason or no English. Greek output also gets one proofreading call (temperature 0.1), kept only if heading count and length (±15%) are preserved.
  * **Tasks:** in-memory background tasks. Identical in-flight requests (job, action, type, language) return the same `task_id` (`duplicate: true`). At most 2 generations run at once. Stored results are reused when the source hash and `INSIGHTS_VERSION` match. Errors carry a stable `code` and a Greek user message: `insufficient_text`, `too_short`, `unsupported_format`, `extraction_failed`, `language_detection_failed`, `no_api_key`, `quota_exhausted`, `rate_limited`, `auth_failed`, `network_error`, `ai_failed`, `ai_output_rejected`, `audio_failed`, `export_failed`.
  * **Audio:** narrates `speech_text(final_text)`, which only strips Markdown markers. Any failed chunk fails the task, so the audio never silently skips text. The MP3 is invalidated when the text is regenerated.
* **Prompt library (`backend/translation_prompts.py`, `PROMPT_VERSION = "2026.11-q2"`):** single source for every Gemini text prompt.
  * **Shared blocks:** `GREEK_QUALITY_RULES` (fidelity and anti-embellishment; the English→Greek fault checklist covering pro-drop subjects, possessives, indefinite article, `ο οποίος`/participle chains, passive voice, false friends, idioms and tense; Greek typography with sentence-case titles, unaccented ALL-CAPS, `;` `·` `…` and «» with nested “”; book-wide consistency) and `ENGLISH_QUALITY_RULES`.
  * **`STYLE_PROMPTS`:** re-exported by `ai_polisher` for compatibility. Contains the literature/natural/formal/technical polish prompts (source text is the authority; minimal necessary intervention), `audiobook` (no paraphrasing; spoken forms in the correct case; Roman numerals, times, ordinals, symbols; ALL-CAPS emphasis lowered; follows the pronunciation register) and `poetry`.
  * **`build_polish_prompt(style, target_lang)`:** English targets get `ENGLISH_POLISH_PROMPT`.
  * **`build_direct_translation_prompt(source, target, style)`:** a dedicated translate-from-source prompt with a genre layer. It replaces the former polish-prompt wrapper.
  * **`build_dossier_prompt(target, mode)`:** `translation` returns the name/term register plus a **style sheet** (genre/tone, narrative person and tense, register, εσύ/εσείς per character pair, recurring phrases), target-aware. `pronunciation` returns a fixed phonetic register, used by `polish_text_with_gemini` for Greek `audiobook`/`poetry` scripts longer than 18k characters that contain Latin-script words. `dossier_header()` gives the matching injection headers.
* **Single-pass translation checkpoint:** `.direct_ai_checkpoint.json` now stores `sig = sha256(PROMPT_VERSION, style, languages, source length, first 2,000 chars)`. A checkpoint with a different signature is discarded, so a run interrupted and restarted with another language or style no longer mixes stale batches in. Unsigned legacy checkpoints are still resumed.
* **Output hygiene:** `sanitize_ai_output()` applies Unicode NFC (polytonic-block or decomposed accents become monotonic code points). Stage 1 of the output refiner restores accents dropped from about 50 high-frequency capitalised words (`Ηταν` → `Ήταν`, `Οταν` → `Όταν`) and applies final-ν to the article/pronoun `τη(ν)`/`στη(ν)` before vowels and κ π τ ξ ψ μπ ντ γκ τσ τζ. The unaccented forms aren't valid words, and ALL-CAPS text is left alone.
* **Maximum-quality revision (`ai_polisher.revise_translation_against_source`, `translation_prompts.build_revision_prompt`):** optional second pass for AI translations.
  * **Enabling:** `TranslateRequest.max_quality`, stored as `Job.max_quality`. Queue items always use `false`; the UI sends it only from Advanced Mode, after a cost warning.
  * **When it runs:** in `main._run_translation`, inside the AI-translation branch (`ai_polish` and a key), after `translate_and_polish_direct_with_gemini` and **before export**, via `_run_max_quality_revision()`. Otherwise `revision_report = {"status": "skipped", "reason": "requires_ai_polish_and_key"}`.
  * **How:** it reuses `polish_text_with_gemini` (page-aligned source anchoring with `<stem>_original.txt`, dossier, checkpoints, per-batch quality gates, bisection) through the new `system_prompt_override` and `temperature_override` (0.15) parameters, with the reviser prompt.
  * **Models:** `_FULL_MODELS_ONLY` (a `contextvars.ContextVar`) restricts `_call_gemini_api` to non-Lite, non-Gemma Flash/Pro models, and adds a `:full` suffix to the cache key. If no full model is available, a `DailyQuotaExhaustedError` is raised and recorded as `reason="quota_exhausted"`.
  * **Acceptance, page by page (`merge_revised_pages`):** a page takes its revision when the revision returned that page exactly once and plausibly (0.6–1.6× the length for pages of 200+ characters, and no truncation or language change per `_answer_problem`); any other page keeps the first pass. Formerly any difference in the page markers (such as an empty duplicate marker left at a split page's seam) threw the whole revision away as `page_markers_changed`. If no page qualifies, `reason="revision_unusable"`. The merged text must then keep a length ratio of 0.8–1.25; whitespace-only differences count as `verified_clean`; the file is replaced atomically via a `.revision-tmp` file.
  * **Report:** `revision_report = {status: revised|verified_clean|skipped|error, reason, changed_lines, similarity, duration_s, kept_pages, kept_page_list}`, persisted in job metadata and exposed via `GET /api/status/{job_id}` and SSE. An error or kept pages also go into the job's final message (`main._revision_notes`), not only into the end-of-job notification.
  * **Duration:** very slow, about 3–8 s per page on top of the first pass (batches of ≤3 pages / 5,500 characters, 5 at a time, full models only). The UI warning (`onMaxQualityToggle`, `revisionMinutes`) estimates it from the page count and names the request count when it exceeds a free key's daily allowance (~20 per model). While it runs, `current_step` shows the parts done and the time left from the pace so far (`main._revision_time_left`; on resume the parts restored from the checkpoint are not counted as speed). The progress card's own time left (`estimateTimeLeft` in `app.js`) uses the pace over the last 5 minutes from what the page first sees, and only says `+ the 2nd AI pass afterwards` (the live updates carry `max_quality`).
* **Format-preserving AI translation (`backend/ai_segment_translator.py` + `format_preserver`):** when AI Polish and a key are used for DOCX→DOCX or EPUB→EPUB, `format_preserver` collects units in document order. Units are paragraphs, or individual runs for mixed bold/italic paragraphs (DOCX), or text nodes (EPUB). Gemini translates them in numbered batches (`⟦n⟧ text`, ~4,000 characters / 60 segments) with the direct-translation prompt, dossier (>18k characters) and glossary, and the result is written back in place. Missing or duplicated segments are retried in halves, then fall back to the free engine individually. A quota error falls back or propagates per `quota_behavior`. Maximum quality is not applied to these outputs (`revision_report.reason = format_preserved_output`).
* **User accounts (`backend/auth.py`, `backend/request_context.py`, `backend/api/auth.py`):** optional (`BOOKAPP_AUTH=1`). The `account_login_guard` middleware resolves the session cookie, redirects pages to `/login` or `/setup`, refuses administrator-only endpoints to users and answers 404 for another user's job id in a URL. Besides the sign-in pages, only `auth.OPEN_PATHS` is reachable without a session: health, the auth API, and the app's icons and manifest (`/favicon.ico`, `/icon.svg`, `/icon-32.png`, `/icon-192.png`, `/icon-512.png`, `/apple-touch-icon.png`, `/manifest.json`), so the sign-in tab and a phone's home-screen shortcut show the icon. Jobs carry an `owner` (stored in the job metadata; empty = administrators' jobs from before accounts); `get_job()` and `list_jobs()` hide other users' jobs, so endpoints taking a `job_id` in the body answer 404 too. The batch queue processor runs in a fresh context (it serves every user) and acts as each item's owner while running it. Gemini usage is also counted per user (`get_daily_gemini_usage_by_user()`). See [User Accounts & Administrators](#user-accounts--administrators-sign-in).
* **Gemini usage accounting:** `ai_polisher.track_gemini_usage()` opens a context-scoped accumulator around each job, Book Insights task and standalone polish. `record_gemini_usage()` adds `usageMetadata` (and cache hits) per call, including comic Vision calls. The result is stored in `Job.gemini_usage` and exposed via status/SSE; the daily total is in `GET /api/gemini/status` (`usage_today`; with user accounts the requester's own, counted for the key owner).
* **Book Insights: pages, study guide, follow-ups, key ideas (`frontend/insights.js`, `backend/insights_more.py`):** a page cited in a result or an answer (`(σ. 42)`, `(p. 11–36)`, `(κεφ. 3)`) is a link (`linkInsightPages`; not in a series recap, whose pages are the earlier books') that opens the reader at that page of the original (`openReaderModal(job, {page, kind: 'original'})`, the parsers' page numbers, as `extract_pages`). The study guide is drawn with each quiz answer in a closed `<details>` under its question and all of them in one more (`renderStudyGuide`, when the guide ends with its quiz and the answers to the same numbers; otherwise as before; the text and the downloads unchanged). `key_ideas` (non-fiction: main thesis, key ideas with their evidence and pages, key terms, takeaways; four sections checked) is one more of the `EXTRA_TYPES`. `POST /api/insights/ask` takes `follow_up_of` (and `follow_up_until`): `earlier_exchange()` finds that stored question and the ones it followed (up to 3, oldest first), which the AI reads in `<EARLIER>` before the book text, and a long book is searched with those questions too; a question limited to a page never reads an answer without a limit or with a later one (no spoilers), so it stands alone. The answer keeps `follow_up_of`. `extract_pages`' cache also follows the pages read from their picture (`<file>.glyphtext.json`).
* **Session History (`frontend/app.js`):** `/api/jobs` lists the jobs newest first; `renderHistory()` keeps them all (`_historyJobs`) and draws one page of `HISTORY_PAGE_SIZE` (10), with `renderHistoryPager()` under the list (`#history-pager`: previous, *Σελίδα n από m · N εργασίες*, next; hidden for one page). The page (`_historyPage`) stays across refreshes and is brought within the pages there are (a deletion on the last page shows the new last one); `onHistoryOwnerFilterChange()` calls `resetHistoryPage()`. **🙈 / 👁️** (`toggleHistory()`) sets the class `history-collapsed` on `#history-section`, which hides the list, the pages and Clear All with CSS; shown by default, hidden is kept as `bookapp_history_hidden` in `localStorage` and applied at start-up (`applyHistoryVisibility()`) and on every refresh. The history still refreshes while hidden (Smart Resume reads it).
* **Translation and audiobook languages (`backend/languages.py`, `frontend/languages.js`):** one registry of the eight languages (English, Greek, French, German, Spanish, Italian, Portuguese, Russian: key, ISO code, names, alphabet, the book conventions a translation into it follows) used by the server, the prompts, the voices and the page. `reads_as()` decides that an answer is still in the source language only when clearly so (60 words, the source's common words at least 4 % and twice the target's: no correct translation refused on 6,000 passages of The Black Cat, also Spanish / Portuguese / Italian), for the AI's answers, format-preserved segments and the free engine's stand-in. `detect()` tells a text's language: Greek and Russian by their alphabets, the Latin-script ones by their most frequent words (English unless another one is clearly ahead, so short or mixed texts stay English as always); the upload (`_document_languages`), AI Polish's language (`_text_language`, live finding: a French translation was polished as English), the EPUB's language and contents title use it. **A book in a language BookApp does not support is not loaded** (the user's
choice: in every tab, Book Insights too). `unsupported_reason()` judges the document's first 12,000 characters, read
once with the detected language (`main._document_languages`), right after the file is stored: on clear evidence
(`CLEAR_EVIDENCE`: "script", "cyrillic", "words", "letters") the job and its files are deleted at once (`purge_job`)
and the upload answers 422 with `unsupported_language: true` and a message naming the file; the page shows it (a
batch lists it under the queue with the other files not loaded). The weakest kind ("prose": almost none of the
eight's frequent words) is also what a PDF with an unreadable text layer looks like, or English made of short phrases:
such a book is loaded as before. **A book in one of the eight that the user has not turned on** gets
`language_disabled` in the upload's answer; the page (`languages.confirmBookLanguage`) asks whether to turn it on and
keep the book (the language is added to the user's `enabled_languages`) or not (`DELETE /api/jobs/{id}`), once per
language in a batch. The evidence: another alphabet (Arabic, Hebrew, Chinese, Japanese, Korean, Devanagari…); Cyrillic with letters Russian
does not write (і ї є ґ ў ј љ њ ћ ђ џ…, unless the pre-1918 ѣ shows it is old Russian) or Bulgarian's ъ without ы;
Latin letters none of the eight writes (ą ł ś č ř ğ ı ș ț ő å ø ā ė ð đ ơ ư…: 1.5 % of the letters, with the eight's
frequent words under 10 %); another language's frequent words (`_OTHER_STOPWORDS`, 26 languages; at least 4 different
ones, 8 % and twice the closest of the eight's, or 4.5 % and half of it); or prose (a sentence mark every 40 words) with
almost none of the eight's frequent words (under 3 %, which is also the case of a PDF whose text is unreadable: not
refused). Measured on the Universal Declaration of Human Rights in 300 languages and the European Parliament's
proceedings: never said of a text in the eight (0 of 4,100 passages of 1,000 to 12,000 characters, also English full of Polish names,
program code, a parts list with "DIN" and Russian before 1918); said of 51 of 59 major other languages (not
Galician, Occitan, Corsican, Asturian, Sardinian, Friulian, Walloon, Breton: too close to the eight) and for Danish,
Dutch, Finnish and Swedish in 198 of 200 passages of 1,000 characters. English and Greek keep every prompt byte for byte (`test_languages.py` holds their fingerprint); a new language on either side gets prompts of its own (`translation_prompts._new_quality_rules`: fidelity, natural target syntax, its book typography; narration and poetry scripts kept in their language; the reviser). The translation's language pair is a context variable of its task (`ai_polisher.set_language_pair`): with a new language the checks know its alphabet (a Russian answer is neither a cut nor stray Cyrillic) and refuse an answer in another alphabet or, with the same alphabet (English → French), one `detect()` finds in the source language; unset or English ⇄ Greek, every check is as before (only the repair of short lines left in the original language, below, now serves every direction). The Glossary and its suggestions (`glossary_learning`) and the EPUB's Characters page (`epub_extras.entries`) stay English ⇄ Greek (`languages.glossary_pair`). A series' names go on in every direction: a translation from or into a new language keeps the names it used in its `book_names.json` with the language pair (`book_names.refresh`, matched for any alphabet by `book_names.fits`; English ⇄ Greek keeps `_script_fits`), the editor's corrections too (`book_names.learn_from_edit`, no Glossary suggestion), and the next book of the series gets the names of the earlier books translated in the **same direction** (`series.series_names`; `series.series_terms` and the Glossary for English ⇄ Greek, as before). They are a context variable of the run (`book_names.use_series_names`): the AI's register is brought in line (`align_with_series`) and the names the book has are listed in its prompt (`series_names_block`, up to 80); the finished text is never changed word for word (cases of Russian, German, Greek). Comics in a new direction harmonise their names with the series' instead of the English → Greek Glossary, which a French → Greek comic no longer loads. The free engine knows the six codes (`translator.LANG_CODES`) and names them to its Gemini stand-in. Voices: `tts_engine.VOICES` (the voices Microsoft offers, checked with `edge_tts.list_voices()`), substitutes within each language (`_FALLBACK_VOICES`), a preview phrase per language (`_PREVIEW_TEXTS`); a Russian voice reads Cyrillic (`_readable_chars`; live finding: its parts were skipped as unreadable). Files: the EPUB's `dc:language`, the bilingual edition and the OPDS catalogue (`bilingual._lang_code`), format-preserved EPUBs. **Which languages the page offers is each user's** (`GET/POST /api/settings`: `languages`, `enabled_languages`, at least two, for every user, not only administrators): with accounts the `user_languages` table of `data/auth.db` (deleted with the account), without accounts `enabled_languages` in `config/settings.json`; English and Greek until the user chooses. The page fills its language choices from them (`languages.js`), adds the loaded book's own language, and keeps the audiobook's choice limited to the document's language when it is. **A language turned off is never kept chosen** (`refreshLanguageChoice`; the user's report: Russian, turned off while it was the translation's target, stayed chosen, and the audiobook of that translation was read by a Russian voice): the target goes back to Greek (English for a Greek book), the source and the audiobook's choice keep only the loaded book's language, and a removed book leaves none behind. **An audiobook is read in its text's language:** `POST /api/audiobook` compares the chosen language with the language of the text it will read (the translation, or the original: `_narrated_text_language`, on 6,000 characters, a text of 800 letters or more) and answers 409 with `text_language` when they differ; the page then switches its choice to that language for the user to pick a voice (`startAudiobook`). Before, a voice of the chosen language read any text, and an audiobook "of the translation" in a language without one took the newest translation in any language.
* **Short lines left in the original language (every direction), French and Russian typography (new languages):** the batch checks catch passages of 25 words and more; a heading or caption of a few words slipped through (live finding: a German copyright heading left in English). `ai_polisher.find_copied_lines()` finds the lines of a finished translation that are mostly a line of the original left as it was (4 to 40 words, without names or numbers; 70 % of the line, in the original's order, so Spanish → Portuguese words in common are no copy), and `repair_copied_lines()` / `retranslate_lines()` translate them again in one small request (50 lines each, up to 150) and put them back; a line the AI keeps (a name, an original title) stays. DOCX/EPUB in place: `copied_segment()` per segment, asked again in one request after the batches. In every direction, English ⇄ Greek too (first made for the new languages, extended at the user's request): the repair runs before the Glossary and the typography, so a repaired line gets them as well. The request names what stays as it is: a name, a title, code, an address, a reference, a motto or quotation in a third language (a Latin epigraph in an English book). `typography.format_target_typography()` then makes sure of what never needs judgement: French no-break spaces (U+00A0, in every font) before ; : ! ? and inside « » (not inside 10:30, http://, a=b;c, (!) or :)), Russian «» quotation marks with „“ inside them where a line pairs "…" or “…” unambiguously; it runs where Greek typography runs (the AI translation, AI Polish and the 2nd pass, DOCX/EPUB in place, comic balloons, the free engine).
* **Optional paid AI engines (`backend/ai_engines.py`, `anthropic_engine.py`, `openai_engine.py`, `frontend/ai_engine.js`):** each user (with accounts off: the one shared setting) picks the AI engine in the 🔑 window: Gemini (free, the default), Claude (Anthropic) or OpenAI, with an own key and model (Claude Opus 5.5 / Sonnet 5.5 / Haiku 5.5, default Opus 5.5; GPT-6.2 Astra / GPT-6.2 Sol / GPT-6.1 Terra / GPT-6 Luna, default GPT-6.2 Astra; prices in `ai_engines.ENGINES`, as published on `PRICES_AS_OF`). A paid engine runs only when picked with its key; nothing switches to it by itself. `resolve_gemini_api_key()` then returns a marker (`@engine:anthropic`), never the key, so every "is there a key" check and every pipeline works unchanged, and `ai_polisher._call_gemini_api` hands a marker to `_call_paid_engine` → `ai_engines.generate`: the same answer checks and translation cache, in cache entries of its own per engine and model (`paid_v1:<engine>:<model>`). Comics (`comic_translator`) and the free engine's stand-in (`translator._failover_key`) call it with `gemini_only=True` and stay on Gemini. The batch queue records the engine picked when a document was queued (`QueueItem.engine`, saved in `batch_queue.json`; items saved before it, or re-created after a restart, are `gemini`); `main._execute_queue_item` sets `ai_engines.set_gemini_only()` (a context variable, so only that document's task) unless that same engine is still picked, and the queue's quota checks (`_owner_has_quota` / `_owner_out_of_quota`) take the item's engine, so a document queued for Gemini waits for Gemini's renewal and is never charged because a paid engine was picked later. Claude goes through Anthropic's official SDK (`anthropic`): instructions in a cached `system` block, adaptive thinking with `output_config.effort` (low for light work, medium for translation and Book Insights, high for Maximum quality), no sampling parameters, streamed, `max_tokens` 32,000, server-side refusal fallbacks (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`) on Opus and Sonnet 5.5; an answer from a fallback model is priced and measured at that model's own price (`ENGINES["anthropic"]["price_only"]`: Claude Opus 5 and Opus 4.8 $5 / $25, Sonnet 5 $2 / $10), which are never offered for picking. At most four requests per engine run at once, per event loop (`_semaphore`). OpenAI goes through its official SDK (`openai`, Responses API): `instructions`, `input`, `store=False`, `reasoning.effort` only for light and best-quality work, `max_output_tokens` 32,000. Each request is counted with its cost (`record_paid_usage`: per job in the usage accumulator's `paid`, today per user), a declined or cut-off answer too; the long-prompt prices (Claude Haiku 5.5 above 100,000 input tokens, OpenAI above 272,000) apply per request (`_prices`), and a dated model name in an answer (`gpt-6-luna-2026-…`) is priced as its model (`known_model`). Real cost, measured: every text request adds its totals (characters and tokens in, the instructions included, per script; visible characters and tokens out, thinking included; the input's cost after the prompt cache) per engine and model to `data/ai_cost_measurements.json` (`record_measurement`; no text, no keys; halved every 400 requests so recent ones weigh more), and `estimate_cost` uses them (basis `measured`, range ±15–20 %) once an answer of 600 characters in the target's script is measured, else rough sizes and list prices (basis `rough`, a wider range). `POST /api/ai/cost-test` (🧪) sends one real request, a page of a novel into Greek, with the user's key and model, and returns its cost and the cost of 100 pages (`per_100_pages`). Errors: a rejected key, no credit (Anthropic 402 or "credit balance", OpenAI `insufficient_quota`), a request or spending limit after the SDK's retries, a model not available, a missing package: `PaidEngineError` (a `PermissionError`, so every pipeline stops with its message), never a Gemini quota stop (no automatic retry: each would cost) and never rewritten as a Gemini message; overloads and connection errors: passing failures. Keys reach the page only masked.
* **Own Gemini keys per user (`backend/user_keys.py`, user accounts mode):** `GeminiKeyPool.get_keys()` returns the keys of `request_context.key_owner_id()`: the signed-in user, or in the batch queue the user who queued the document (`QueueItem.queued_by`, else the book's owner; `main._execute_queue_item` sets it with `set_key_owner`). Nobody's keys (`''`) means no keys, and `resolve_gemini_api_key` never falls back to `config/settings.json` or `GEMINI_API_KEY`. Rotation (`_RR_INDEX` per owner), the daily circuit breaker (`ai_polisher._QUOTA_UNTIL_BY_OWNER`, persisted as `gemini_quota_exhausted_until_by_user`), `reset_quota`, `reset_gemini_quota_exhaustion` and the cooldown pruning act per owner, so one user's used-up quota never stops another's work. `check_cooldowns()` (the quota monitor, no user) drops expired cooldowns of all keys and resets the breaker of each user who has a usable key again. In the queue, a document whose user's quota is used up is set to `waiting_quota` without being started, and the queue goes on (`queue_manager._hold_for_quota`); `resume_quota_waiting_items` puts a user's documents back in line when that user's quota renews (checked at most every `QUOTA_RETRY_SECONDS` per user) or when that user saves keys; a restart does not pause the queue for them. `migrate_legacy_keys()` moves the shared pool to the first administrator (at startup and on `GET /api/settings`). With accounts off none of this is used.
* **Slow-model memory:** a model that times out is moved to the end of the candidate list for `SLOW_MODEL_PENALTY_S = 600` seconds; a success clears it.
* **M4B chapters:** `tts_engine.compute_chapter_marks()` derives chapter start times from the synthesised parts (exporter heading detector; proportional placement inside a part; size-based duration fallback). They're written next to the output as `<name>.chapters.json` and passed to ffmpeg as an FFMETADATA file (`-map_metadata` / `-map_chapters`), both during generation and for on-demand MP3→M4B downloads. The ffmpeg timeout is `300 s + 4 s/MB`. Output is staged and swapped atomically; an unreadable cover is skipped, and any other failure is an error (never MP3 data named `.m4b`).
* **Shared Gemini call (`ai_polisher._call_gemini_api`):** size-aware per-request timeout `45 + len(content)/120` seconds (clamped 45–180; previously a fixed 25 s that pushed long batches onto Lite models), rate-limiter token estimate `≈ (prompt + content chars) / 2` (clamped 500–60,000; previously a constant 1,500), and an optional `cache_gate(output) -> bool` predicate. Without a gate, only outputs passing `detect_greek_output_issues` are cached (unchanged); Book Insights and the dossier extraction pass a non-empty gate so English and short outputs are cached too.
* **What an AI book translation may not leave behind (`ai_polisher`):**
  * **Echoed source prose:** `_answer_problem(..., translating=True)` refuses an answer that copies a run of 25+ plain, mostly lower-case source words unchanged (`_copied_source_prose`; reference lists, names and short quotations stay out). The batch is then split by pages and paragraphs (`_bisect_direct`), and a piece that still fails goes to the free engine. Such answers are never cached. Formerly an echoed page passed after one retry and stayed in English.
  * **Dialogue style:** `detect_greek_output_issues` reports `dialogue_dashes(n)` when an answer writes 3+ dialogue lines with dashes where the source uses quotation marks. The retry is told so (`_quality_retry_hint`, shared with the polish path).
  * **Other alphabets:** `_EXOTIC_SCRIPT_RE` also covers the Hebrew/Arabic presentation forms (U+FB1D–FDFF, U+FE70–FEFC). Greek words still carrying such letters after the batch retries are corrected at the end with one validated request (`repair_mixed_script_words`: only a whole Greek word of similar length replaces a corrupted one). Polytonic letters become monotonic in `sanitize_ai_output` (`to_monotonic`) unless the source is polytonic.
  * **Seams:** an empty `=== PAGE N ===` directly followed by the same marker is dropped (`collapse_empty_duplicate_markers`).
  * **Final message:** after the AI translation (and revision), `main._leftover_notes` → `translation_leftover_notes` lists the pages that still carry source prose (`find_untranslated_pages`, compared with `<stem>_original.txt`) and the words with letters of another alphabet.
* **Interface language (`frontend/i18n.js`, the ΕΛ | EN switch; each switched text remembers its pair, or the parts of a text joined from several known sentences, so it switches back and forth):** loaded in the `<head>` of `index.html` and `login.html` (and open before sign-in). `I18N_PAIRS` lists every interface phrase as `[Greek, English, ...other wordings found in the pages]`; `{name}` marks a changing part and `{#name}` a number-only one (`'▶️ Start Batch Translation ({n} files)'`). A `MutationObserver` switches text nodes and the `title`/`placeholder`/`aria-label`/`alt`/`label` attributes as they appear, so text set later by `app.js` (buttons, toasts, queue rows, `document.title`) needs no code changes; `alert`/`confirm`/`prompt` messages are switched too. Each node remembers its phrase, so a switch back is exact even when two phrases share a wording. Content stays inside `translate="no"` (file names, reader, editor, glossary table, Book Insights result). The choice is kept in `localStorage` (`bookapp_ui_lang`); the default follows the browser language. The server's own messages (`current_step` progress steps, end-of-job notes, job errors, `HTTPException` details) are listed too, so the server stays language-neutral and each viewer sees their language. A placeholder first matches within one sentence; a line of several joined notes (`⚠️ note. note.`, audiobook notices joined by `; `) is then split into sentences and switched piece by piece, only when every piece is known (a `;` there becomes `·` in Greek); only after that may a placeholder span sentences. **New interface or server text needs a pair:** `test_frontend_contracts_and_ui.py` fails on any Greek word or English phrase in the pages without one.
* **Help window (`#help-modal` in `index.html`):** the guide and FAQ are written twice, in a `<section class="help-lang" lang="el" translate="no">` and a `lang="en"` one; `style.css` shows the one matching `html[lang]` (set by `i18n.js`), so long prose needs no phrase pairs. Keep both blocks with the same questions (`test_14` checks the counts).
* **Requests in flight (`gemini_key_pool.parallel_requests(base, cap, api_key)`):** two per usable pool key, never fewer than a task's own `base` nor more than its `cap`; a key from outside the pool (not rotated) or `base` 1 keeps `base`. Requests take the pool's keys in turn (`next_key`) and each key is paced by `GeminiRateLimiter`, so what is sent does not change, only the waiting: AI translation and polish batches (5, up to 10; batches are independent, the continuity context is the previous batch's source), Book Insights section notes and the passes of `insights_more` (2, up to 6), comic Vision pages (3, up to 6) and scanned-page reading (`READ_WORKERS` 3, up to 6). With 6 keys: 10 translation batches and 6 sections at once.
* **Downloads on an iPhone / iPad (`saveFile()` in `app.js`):** every download (result buttons, `downloadOutput`, `downloadBilingual`, Book Insights `exportInsight`, and plain `/api/download/…` or `/api/insights/{id}/files/…` links through one capturing click listener; links with their own `onclick` call `saveFile` themselves) goes through `saveFile(url, name)`. When `filesTrapTheApp()` (every iPhone and iPad, iPadOS's Mac user agent with touch included: since iOS 26 every Home Screen shortcut opens standalone whatever the manifest's `display: browser`, and `navigator.standalone` / `display-mode` do not tell it reliably), the app fetches the file with its own session cookie (a new window would not share it) and calls `navigator.share({files})`; if the tap's activation expired while the file was made (`NotAllowedError`), the `#file-ready-bar` offers **📤 Save or share** for a fresh tap; without file sharing it falls back to navigating. Elsewhere: an `<a download>` click or `location.href`, as before.
* **Theme (`frontend/theme.js`, loaded in the `<head>` of both pages and open before sign-in):** light between sunrise and sunset, dark otherwise, from the standard solar equations for the date (Athens for `Europe/Athens`, Nicosia for Cyprus, elsewhere the longitude of the standard time offset). The theme button stores `{theme, until}` in `localStorage` (`bookapp_theme_choice`) until the next sunrise or sunset; the former lasting `bookapp_theme` is removed. It re-checks every minute and when the tab becomes visible.
* **Pages in an unreadable font (`backend/scan_reader.py`, `parsers.glyph_coded_pages`):** a digital PDF's text in a font without its character map (glyph numbers) is left out by the parser. `glyph_coded_pages()` finds the pages where it matters: 4 characters or more of it that are a tenth of the page's text or more, or a page with less than 300 readable characters (a title page, a logo, a page all in that font); a running header or page number in such a font over readable prose is no reason to read every page from its picture (looked for once per file and remembered in `<upload>.glyphtext.json`, with the file's size and the rule `GLYPH_RULE`: a file looked at by an older rule is looked at again, its pages read stay); when the work uses AI (a translation or audiobook with AI Polish, Book Insights), `read_unreadable_pages()` has Gemini Vision read those pages from their picture first (the scanned books' prompt and Flash-Lite models, answers cached by picture), and `parse_pdf` gives that text for those pages only. A page that cannot be read keeps its readable text; a used-up quota stops the reading, never the job; without AI nothing changes. The estimate counts these pages under `read`. A scanned PDF keeps its own reading.
* **Microsoft voices check (`backend/voice_health.py`):** see [Microsoft Voices](#microsoft-voices-daily-check--updating-edge-tts).
* **Scanned books (`backend/scan_reader.py`):** a scanned PDF (`detect_is_graphic_novel` → `is_scanned`) is a book or a comic.
  * **Choice:** on upload `guess_scanned_book()` renders up to 6 interior pages at 40 dpi; pages of print (mean saturation < 0.2, > 55% light pixels, < 10% dark) on 60% of them, and no comic word in the file name, make a book. `/api/upload` returns `scan_kind: "book" | "comic" | ""` (and `is_comic: false` for a book) and stores `Job.scanned` and `Job.read_scanned_text`. The card's Book / Comic choice is sent as `TranslateRequest.read_scanned_text`; the Comic layout always wins. Queue items read the text when `is_scanned` and not `is_comic`.
  * **Reading:** `read_scanned_text()` sends every page whose image covers the page (`comic_translator._is_image_page`) to `ai_polisher._call_gemini_api` with the page as an inline JPEG (`image=`, ~1,600 px long side) and `prefer_models=LIGHT_MODELS_FIRST` (Flash-Lite first: easy work, large daily allowance). 3 pages at a time; the answer gets `clean_transcription()` only (code fences and special tokens), not the translation sanitiser; `[NO TEXT]` means an empty page. A page with real text keeps its own text. Answers are cached by the image's SHA-256, so a page never costs twice.
  * **Storage:** `<upload>.scantext.json` next to the uploaded file (`{version, source_size, total, pages, complete, blocked}`, written atomically every 10 pages / 15 s and at the end; ignored when the file's size differs). `parsers.parse_pdf` yields these pages whenever any were read, so translation, audiobooks, Book Insights, the editor's original and the estimate need no changes of their own. Deleting the job removes it with the upload folder.
  * **Where it runs:** `main._read_scanned_book()` before the translation of a scanned book (only the sample's pages plus two for a sample), before an audiobook of a scanned PDF that is not fully read, and inside the Book Insights generate task (`needs_scan_reading` and `scan_pages` in `/analysis`; the length and language checks run after the reading). A refused page (`_ContentBlockedError`) stays empty and is listed in `blocked`; other failures raise `ScanReadError` naming the pages, after the others are saved; quota and auth errors propagate like any Gemini work (Wait for Reset, resume).
* **Sample translations (`TranslateRequest.page_from` / `page_to`, `Job.sample_range`):** `_requested_sample()` validates the range against the document's page count (HTTP 400 past the end or reversed). The AI path (`translate_and_polish_direct_with_gemini(page_range=)`) groups the whole book into its usual batches and translates only those holding the chosen pages, with the whole book's dossier and glossary, and keeps `.direct_ai_checkpoint.json`, so the whole book later skips those batches (same signature). The free engine (`translate_document(page_range=)`) and comics (`translate_comic_document(page_range=)`, only those pages in the PDF, page numbers kept) reuse through the caches. A sample never takes the in-place DOCX/EPUB paths. `sample_range` is then the pages actually done; `total_pages` returns to the document's count when the job ends; the final step ends with `· 🧪 Sample: pages a–b`; downloads are named `<name>_sample_pa-b.<ext>`. A plain start (no range) clears it; the UI's Resume repeats the sample.
* **Request estimate (`GET /api/translate/estimate/{job_id}`, `main._estimate_requests`):** query `ai_polish`, `max_quality`, `layout_mode`, `output_format`, `read_scanned_text`, `page_from`, `page_to`. Returns `requests: {read, translate, revise}`, `total`, `pages`, `sample`, `comic`, `scanned`, `has_key`, `keys`, `best_model`, `best_per_day`, `light_per_day`, `best_days`. Translation batches follow the AI path's grouping (≤3 pages / 5,500 characters, from `_page_lengths()`, cached per file version), +1 for the dossier of texts over 18,000 characters; in-place DOCX/EPUB count ~3,800 characters per request; comics one request per page; unread scanned pages count 1,800 characters. `best_per_day` = keys × the best model's daily limit (`gemini_key_pool.model_daily_limit`): the defaults in `DEFAULT_MODEL_RPD`, replaced by the `quotaValue` of Google's 429 answers (`record_model_daily_limit`, from `_call_gemini_api` and the comic Vision calls).
* **More Book Insights (`backend/insights_more.py`):** twelve more kinds (the eight below, and since then characters so far, the relationship map, the vocabulary and previously in the series) next to the summaries and synopses of `book_insights.py`, whose types, prompts and checks are unchanged. `EXTRA_TYPES`: `characters`, `chapter_summaries`, `chapter` (with `chapter`: one chapter in detail, its number in `detect_chapters`, which the analysis lists as `chapters: [{n, title, first, last, piece}]`), `recap` (with `until`), `blurb`, `quotes`, `study_guide`, `timeline`; `POST /api/insights/generate` sends them to `generate_extra()` before the summary path. They reuse its Gemini access (`_ai`, cache gate), section notes (`build_source_material`), Greek proofreading, records (`insights/<type>_<lang>.json`, now with `data`, `unit`, `until`, `chapter`; one chapter and the recap keep their latest), export and narration. Sections and chapter groups go through `_each()`: as many at once as `gemini_key_pool.parallel_requests(SECTION_PARALLEL=2, SECTION_PARALLEL_MAX=6)` allows, answers merged in the book's order (the same result as one by one), an unreadable answer skipped where the kind allows it, any other error cancelling the requests still running (`gather_or_cancel`).
  * **Pages:** `extract_pages()` keeps the parsers' page numbers (EPUB: chapters, `unit="chapter"`), cleaned by `meaningful_text` across the whole book; prompts mark them `[[N]]` and texts cite them as `σ./p. N` (`κεφ./ch.`).
  * **Checks:** JSON answers (`parse_json`, one retry without the cache); names and terms kept only when found in the book (`_occurs`), first pages found by search (`_first_page`), both on `story_pages()` (the chapters' pages without notes/references, `_NOT_STORY_RE`, and without epigraph attributions, `is_attribution`; the whole book when those hold less than half of it); short forms folded into the one fullest name holding their words (`_fold_short_names`, kept as `aka` for `glossary_items`); a name given as person and term kept as a term; descriptions off the output language blanked worst first (names kept, a warning) instead of rejecting the list, whose cached section answers would fail again; before that, when sections are merged a description in the output language wins over a longer one in another language (`_better`; Latin names inside do not count against it), and in Greek output the names a Greek description left in Latin letters are written with the list's own Greek spelling, word by word from its people (`_greek_spellings` / `_greek_names`; a word with letters of another script, as a model's `Τζิม`, is never copied). Live finding, Blindsight up to page 40: one section came back in English and the next in Greek with Latin names, and every description was blanked; `KIND_VERSIONS` / `record_version()` version one kind's stored results (characters, characters so far and relations `1.2-c3`: c2 the work's own pages; c3 a book without headings without its front matter, descriptions in the output language, named animals among the people, no spelling with a Latin letter); in a book without headings `front_matter_pages()` leaves out its first page when that is a title page (< 300 characters) and the notices after it (`_NOTICE_RE`: copyright, public domain, ISBN, e-book, first published…, Greek too), at most `FRONT_MATTER_MAX_PAGES` (5) and never the whole book, before the equal parts are cut (live finding: The Black Cat from Elegant Ebooks listed Edgar Allan Poe and the PDF's maker as its people); the people's task asks for role, relations and definitions in the output language, leaves out names of the title, copyright or credits pages and counts a named animal that takes part as one of the people; a Greek `name_out` / `term_out` with a word of Latin and Greek letters (`mixed_script`, "Ο Μαύρος Gατος") is blanked, and `glossary_items` never takes one, nor a person's name without a capital letter ("my wife"); one chapter in detail keeps only its title as a heading; a relations map with fewer than two people is `too_few_people` (HTTP 422, said plainly, not "try again"); a page limit before the book's first page with text (`until`: a question, the story so far, the characters so far, a relations map, a whole series' question) is `before_text` (HTTP 400) with the page, or for an EPUB the chapter, where the text begins (`book_insights.page_limit_error`; a book with no text at all: `insufficient_text`), instead of a bare "invalid choice"; quotes kept only when found word for word (`verify_quote`, quotes/dashes/spaces folded, across page breaks), with the page they are really on; chapters (`detect_chapters`) from EPUB items, else from the PDF's bookmarks (`pdf_outline`, as deep as they stay ≤ 80 entries; a bookmarked page without its title line opens the chapter at its top), a contents list without page numbers (`_listed_titles`: ≥ 3 short lines of an early page that come back later as lines of their own, spread over a third of the book) and `_is_chapter_heading` lines (none on the contents page), or equal parts; front and back matter dropped (`_NOT_A_CHAPTER_RE`: acknowledgments, licence, contents, index...); a chapter over `CHAPTER_MAX_CHARS` (110,000) cut where pages end into pieces of about `PIECE_CHARS` (60,000), titled `(k/m)` with one title for all its pieces; up to `CHAPTER_BATCH_CHARS` (120,000) per request; a chapter left out asked once more; the recap built only from pages ≤ `until`; the timeline put in story order by one more request, kept in the told order when that loses its events; texts (recap, blurb, study guide) checked for language, length, leaked prompts and unknown names, and written once more on failure.
  * **Ask the book:** `POST /api/insights/ask {job_id, question, language?}` → a task; `ask_book()` sends the whole book up to `ASK_FULL_CHARS` (350,000 characters), else `relevant_pages()` (pages sharing the most words with the question and with `search_terms()`, the question's words in the book's own language from one light-model request, with their neighbours, in book order; no shared word: `_spread()`, pages spread over the book). A stored `chapter_summaries` record goes along as `<OVERVIEW>` (≤ 35,000 characters). Cited pages: every number of a citation (`σ. 179, 209`, `p. 11–36`). Answers cite pages; the last 30 are kept in `insights/qa.json` (`GET /api/insights/{job_id}/questions`). `DELETE /api/insights/{job_id}/questions?question=<text>` deletes one (by its exact text) and `?all=true` every one (the file is removed); neither is a 400, so a request missing its question never deletes all. `delete_questions()` reads and writes with no await in between, so an answer arriving at the same moment is not lost.
  * **Glossary:** `POST /api/insights/glossary {job_id, language, sources?}` adds the Greek spellings of a characters record (`glossary_items`) with `glossary.set_term(..., "general")`.
  * **Catalogue:** a book's `blurb` record (translation language first) is its `<content>` in the OPDS feed.
  * `GET /api/insights/{job_id}/analysis` also returns `first_page`, `last_page` and `unit` for the recap input.
  * **No spoilers (`UNTIL_TYPES`):** `characters_so_far` (with `until`, required) runs `_characters` on the pages ≤ `until` only and is stored as `characters_so_far_<lang>.json`, apart from the whole book's `characters` record (which `glossary_items`, the EPUB's Characters page and `series.series_terms` keep reading). `ask_book(..., until=N)` (`POST /api/insights/ask {..., until?}`) filters the pages the same way, tells the model the reader has read only up to page N, and sends as `<OVERVIEW>` only the `chapter_summaries` rows whose `last` ≤ N. Its record carries `until`; `qa.json` keeps one answer per (question, until); the task key is `<lang>@<until>`. `DELETE …/questions?question=<text>` deletes the whole-book answer (the only kind before this change, so the call means what it meant) and `&until=N` the one asked up to N (`delete_questions(..., until=ANY_LIMIT)` in Python deletes every answer with that text).
  * **Relationship map (`relations`, `until` optional):** `generate_extra` first gets the characters record it is drawn from (`characters`, or `characters_so_far` with `until`), stored or made now and kept, then `_relations()` sends its people (`[{id, name, role, relations}]`) in **one** JSON request for `links: [{a, b, label}]`. Kept: both ends in the list, `a ≠ b`, one link per unordered pair, at most `MAX_LINKS` (60); a label off the output language is blanked (a warning). `data = {nodes: [{id, name, source, role, first, degree}], links, base}`; the text is the list of relations (export and narration as usual). Its `source_hash` includes the base record's type and `text_hash`, so a new characters list makes a new map. The page draws it as SVG with a force layout (`insights.js renderRelationsMap`, deterministic: the same list gives the same picture).
  * **Vocabulary (`vocabulary`):** per section (`SECTION_CHARS`, or `VOCAB_SECTION_CHARS` 24,000 with a translation) one JSON request for `words: [{word, lemma, meaning, page}]` (B1–B2 learner of the book's language; meaning in the output language). The API passes `translations={lang: <stem>_translated_<lang>.txt}` (`_translation_files`, not while the job runs); the pages of the one in the output language (`translation_pages`, its `=== PAGE N ===` markers) go along in `<TRANSLATION>` and the model is asked for the words that translation uses. Kept only when the word is on the cited page or another page of its section (folded, word boundaries; the page corrected), not written only with a capital (a name), its meaning in the output language, once per dictionary form; at most `MAX_WORDS` (200), spread over the book. Each gets `example` (`sentence_with`: its sentence, ≤ 300 characters) and `in_translation` (`in_translation`: one of the meaning's forms is a word of that page's translation, accents aside). Its `source_hash` includes the translation's pages. `POST /api/insights/export {…, format: "csv"}` (vocabulary only, else 400) writes `insights/<title>_vocabulary_<lang>.csv` with `export_vocabulary_csv` (UTF-8, comma-separated, no header: word (lemma), meaning, sentence, page), served by `GET /api/insights/{job_id}/files/…` (`.csv` allowed, `text/csv`).
  * **Previously in the series (`series_recap`):** `POST /api/insights/generate {insight_type: "series_recap"}` goes to `_insights_series_recap`: the books before this one in its series (`series.find(job_id, job.owner or the user)`; none: 422), each `{job_id, title, out_dir, file_path, file_type}`, to `generate_series_recap()`. Each book's account is `stored_material()`: the first of `SERIES_MATERIAL` (extended synopsis, synopsis, chapter by chapter, extended summary, summary, one sentence) in the output language, then Greek, then English; a book with none gets `book_insights.generate_insight(…, "standard_synopsis" | "short_summary")` stored with **that** book; a book whose text cannot be read (comic, unsupported, too short) is skipped with a warning; other errors (quota, key) stop the task. Each account is cut to `SERIES_BOOK_CHARS` (30,000: beginning and end); one request writes a section per book and "where things stand", checked like the other texts plus a heading per book. Stored as `series_recap_<lang>.json` with the current book; reused while the series, the position and every account are the same.
  * **A whole series (`backend/series_insights.py`, `backend/api/series_insights.py`, `frontend/insights_series.js`):** Book Insights of all the books of one of the signed-in user's series (`series.get(owner, id, alive)`: another user's series, or a wrong id, is 404; administrators see only their own series, as series are per user). The books are numbered from 1 in the series' order as the page lists them (`n`); a comic (`cbz`/`cbr`/`zip` or `layout_mode` comic) is listed and left out. Kinds (`SERIES_TYPES`): `series_summary` and `series_synopsis` (one request over `insights_more.book_accounts()`, the accounts `series_recap` uses, each book's share `min(SERIES_BOOK_CHARS, 600,000 / books)`; a book with no stored account gets its synopsis first, stored with it; the synopsis needs a heading per book plus one); `series_characters`, `series_timeline`, `series_relations` (each book's own `characters` / `timeline` / `relations` from `generate_extra()`, made and stored with the book when missing, then merged on the server without a request: `merge_characters()` (a name or any of its short forms met again is one entry, the latest book's description, the first book's spelling, `_fold_short_names()` across books, a name both a person and a term is a term, `books` and the first `(book, page)`; at most 60 people and 60 terms) and `merge_relations()` (a person once, a pair once with its books and the latest book's label, at most `MAX_NODES` 50 people, the most connected, and 120 lines)); `series_so_far` (`until_book`, optional `until`: the books before it from their accounts in one request, then that book's own `recap` up to the page, stored with it, its references made `(Βιβλίο n, σ. N)`; without `until`, books 1..n and "where things stand"). A book a kind cannot use (`BOOK_SKIP`: no text, too short, a rejected answer, too few people for a map) is left out and named in the warnings; any other error (quota, key) stops the task; none left: `series_empty` (422). Language `auto` = the first book's with text. A scanned book is read first (`_scanned_book_read`), as on its own. Records are a book's (`save_insight`, export, narration) plus `series_id`, `until_book`, in `data/series_insights/<series id>/insights/` (`series.insights_dir`), reused while every book's input hash is the same, and removed by `series.delete()`. **Questions** (`ask_series`): every book with its pages as `<<BOOK n: title>>` + `[[N]]` (a book counted in chapters says so) up to `ASK_FULL_CHARS` together; a longer series by `relevant_pages()` over all the books at once (search words in each book language, at most two), with the stored account of each book read in full as `<OVERVIEW>` (never the book being read). A limit is `until_book` (+ `until`): later books are not sent, that book only up to its page; follow-ups as for a book, an earlier answer with no limit or a later one never read (`earlier_exchange` compares `(book, page)`, a whole book being its last page). The answer's `(Βιβλίο n, σ. N)` references (and the prompt's `(Βιβλίο n, [[N]])`) are kept per book in `books: [{n, title, unit, pages}]`. 30 kept in the series' `qa.json`. Tasks run as the job `series-<id>`: the task endpoint hides another user's (`_hidden_task`), and a recovered task's results are read from the series' folder (`_task_output_dir`), never a job folder named after it. The costly endpoints count against the `ai` request limit. The page: the series replaces the book (`#tab-insights.ins-series-mode` hides the book's three cards, shows `.ins-series-only`), the ask box, the result card (export, audio, Glossary to the series' endpoints by the record's `series_id`) and 📊 are shared; `(Βιβλίο n, σ. N)` opens book n in the reader. The book lists (the series so far, no spoilers) sit in `.ins-book-field` labels that may shrink (`min-width: 0`): a long title is cut in the list and never widens the page on a phone (a user's report: Harry Potter's titles made the page much wider than the screen).
  * **The book at a glance (`backend/book_stats.py`, `GET /api/insights/{job_id}/stats`):** no Gemini request, no key. From `extract_pages` and `detect_chapters` (as the other kinds read the book): `words`, `pages`, `different_words`, `sentences`, `reading` / `listening` (`READING_WPM` 230, `LISTENING_WPM` 155: `{minutes, hours, rest}`), `dialogue` (% of letters in dash-led lines and in “…”, "…", «…», a quotation looked for across the lines of its paragraph, since a PDF breaks lines inside sentences: Blindsight read 7% before, 23% now), `names` (≤ 12: words capitalised mid-sentence and never in lower case, two or more times so, three or more in all, grouped by `book_insights._name_key`, so Greek case forms count as one; *I'm*, *I'd*, *I've* are never names), `difficulty` (`words_per_sentence`, `letters_per_word`, `long_words`; English: the Flesch reading ease with a vowel-group syllable count (a silent final *e* and *-ed* not counted) and the scale's own bands, easy ≥ 80 > medium ≥ 50 > demanding; Greek: the level from sentence length 14/22 and a long-word share over 20%), `chapters` (≤ 120 rows `{n, title, first, last, piece, words}`), `equal_parts`, `chapter_words`. Sentences end at `. ! ? …` (Greek also `;`) and a sentence that goes on in lower case after a quote is one sentence. Kept per file version (`_CACHE`, 20 books); comics and unreadable files: `{"available": false}`.
* **Bilingual edition (`backend/bilingual.py`, `GET /api/download/{job_id}/bilingual?format=pdf|docx|epub`):** the original (`<stem>_original.txt`, else the parsed source) and the current translation are split on page markers (both the `=== PAGE N ===` and the free engine's three-line form) and matched page by page, then paragraph by paragraph with a Gale & Church length alignment (`align`: 1–1, 1–2, 2–1, 1–3, 3–1 and unmatched paragraphs, cost from the log length ratio). Without shared markers (format-preserved DOCX/EPUB) the whole text is aligned within ±80 paragraphs of the diagonal. PDF: MuPDF `Story` HTML on A5 with an installed serif face that has the whole Greek alphabet (Times New Roman, Georgia, DejaVu Serif, Liberation Serif), page numbers, and `pdf_text_names.fix_text_names` so copied spaces are not no-break spaces; DOCX: python-docx; EPUB: ebooklib, 120 passages per file. Files are kept in `outputs/{job_id}/bilingual/` (apart from the job's own outputs) and rebuilt when the translation or original is newer. Comics: 400; untranslated: 404; running: 409.
* **Devices (`backend/connections.py`, `backend/api/connections.py`):** per user (`""` with accounts off), stored in `data/connections.json`.
  * **Comic CBZ / EPUB pages:** `comic_page_jpeg()` renders each page at its scan's own resolution (the page's largest picture), kept between `COMIC_MIN_SIDE` (1,600) and `COMIC_MAX_SIDE` (2,560) pixels on the long side, JPEG quality 90; a page with no picture is rendered at 150 dpi. A fixed 150 dpi enlarged scans whose PDF page size came from their pixel count (a 1988×3056 scan became 3107×4775 or 4142×6367 px: 4–7.5 MB a page, an EPUB of 600 MB or more that an e-reader never finished downloading); now about 1.2 MB a page, built three times faster. A file made the old way is made again when downloaded. The comic EPUB is written to a part file and renamed, as the CBZ is, so a build cut short by a restart leaves no broken file. Every comic EPUB / CBZ / CBR (on download, made in advance for the catalogue, and at the end of a translation) is made in a child process, `python -m backend.comic_build <epub|cbz|cbr> <source.pdf> <target>` (`build_in_child()`, 30-minute limit): PyMuPDF holds Python's lock while it draws a page, so in a thread of the server each page stopped the main loop (0.28 s a page on a desktop, more on a small server), every request crawled and a download sent in 64 KB pieces stayed on "Downloading…" in KOReader. The server now only waits, and a build that runs out of memory takes only itself down.
  * **E-reader catalogue (OPDS 1.2):** `POST /api/connections/opds` makes a secret link `/opds/<token>/` (`secrets.token_urlsafe(24)`; only its SHA-256 is stored, so it is shown once and a new one replaces it; `DELETE` removes it). `/opds/` is an open path for sign-in and device pairing (`auth.is_open_path`, `device_pairing.is_open_path`): the token is the pass, since reading apps cannot sign in. The router opens the request as the token's user (a link made while accounts were off, or of a disabled or deleted account, gives 404). The Atom acquisition feed lists the user's own books only (an administrator's also include the jobs from before accounts, never other users'): every job with a finished translation on disk and nothing running, also after an audiobook was made from it on the same job (newest 300) with cover links; `/opds/<token>/book/{job_id}/{epub|pdf|bilingual-epub|cbz}/{file name}` (books: EPUB, PDF, bilingual EPUB; comics: CBZ, EPUB, PDF, since some reading apps, several on the iPhone among them, open EPUB only) (the book's name with the format's extension, `_file_name()`: KOReader takes a download's format and file name from the link's extension before its media type; the links without a file name, of earlier versions, still work) and `/cover/{job_id}` reuse `download_output`, `download_bilingual` and `get_cover_image`. Unknown tokens, other formats and other users' jobs: 404. Every catalogue path answers HEAD too (`api_route`, GET and HEAD): a reading app may check a link before downloading it, and a refused HEAD (405) left an iPhone app on "Downloading…" while Readest, which only GETs, downloaded the same book. A book's HEAD is answered as its GET (the file is made if needed), without the body, so its size is right; FileResponse also serves ranges for resumed downloads. Opening the catalogue makes the EPUB and CBZ of its 3 newest comics in advance when missing, older than the translation or made too large by an earlier version (`comic_file_outdated()`: a first page over `COMIC_MAX_SIDE`) (`_comics_to_prepare` / `_prepare_comics`, one at a time in the background): a comic renders every page (≈8 s for 61 pages on a desktop, much longer on a small server), longer than an e-reader waits for a download to start. `main.build_once()` makes such a file in a worker thread, once per file (a second request, or a HEAD, waits for the build already running).
  * **Catalogue folders:** the first page keeps its book entries exactly as before; above them `_folders()` adds navigation entries (`rel="subsection"`), each only when it holds something, so a user without series, synced positions or a large library sees the first page unchanged: **Σειρές · Series** → `/opds/<token>/series/` (a navigation feed, one entry per series of the token's user with at least one catalogue book) → `/opds/<token>/series/{series_id}/` (an acquisition feed of its catalogue books in series order, titles `1. …`; an unknown or empty series: 404); **Διαβάζω τώρα · Reading now** → `/opds/<token>/reading/` (books with a `reading_sync.book_positions` share above 0 and below `FINISHED` 0.98, last synced first, the share before the description: `37% · …`); **Πρόσφατα · Recent** → `/opds/<token>/recent/` (shown when the catalogue has more than `RECENT_FROM` 30 books: the 30 most recently updated). Sub-feeds carry `self`, `start` and `up` links; their entries are the same `_entry()` with the same download and cover links. Every one answers HEAD too. A failure building a folder is logged and leaves the folder out: the books are always listed.
* **Search in every book (`backend/library_search.py`, `data/search.db`, `GET /api/library/search?q=&limit=`, `GET /api/library/search/status`):** a separate SQLite file, never `bookapp.db`. `pages(id, job_id, kind, page, body)` holds each page of a book's original (`<stem>_original.txt` split on its page markers, else the upload read by `insights_more.extract_pages`, which uses a scanned PDF's sidecar once read) and of its current translation (`main._translated_texts()[0]`, not while the job runs), the text zlib-compressed; `fts` is a contentless FTS5 table (`unicode61`, diacritics kept because the text is already folded) over `fold()`: NFD, combining marks removed, `casefold()` (so ς is σ). A row leaves the contentless index by the FTS5 `'delete'` command with the folded text recomputed from `body`. Where SQLite has no FTS5, a `plain` table and `LIKE` give the same pages (unranked). `meta` holds the schema and `unicodedata.unidata_version`: when either changes the index is dropped and made again. Query: words (≥ 2 characters) are prefix tokens (`"word"*`), quoted phrases (`"…"`, `«…»`, `“…”`) whole-word phrases, all ANDed; ranked by `bm25`, at most 100 pages, with the pages per book; each result's `snippet` is `[[text, marked]…]` around the first match in the page's own text (`fold_map` maps folded positions back), and the response gives the folded `words` / `phrases` for the reader to mark. **Indexing:** `books(job_id, signature, …)`; the signature is the names, sizes and `mtime_ns` of the files a book is indexed from (and a scanned PDF's sidecar); each search or status call compares the user's books (`backup.owner_jobs`: own books, an administrator's also those from before accounts, every book with accounts off) and starts `index_jobs()` in a daemon thread for the stale ones (`start_indexing`, one run at a time, `status()` gives `{active, done, total}`); searches go on meanwhile with what is indexed. Each run first drops books whose job is gone (`job_manager.job_owner` is None). An unreadable book is indexed empty and tried again when its files change. Comics are never indexed. Results are always limited to the requesting user's books. `search.db` is not in a backup and can be deleted at any time (with the server stopped): it is made again on the next search.
* **Reading along (`tts_engine.compute_read_along`, `GET /api/jobs/{job_id}/read-along`):** after an audiobook is assembled (and any re-narrated parts healed), each part's duration is measured (mutagen, else from its size at 48 kbit/s) and its sentences share it by length plus a 12-character pause; a sentence ends at `. ! ? … ; » "` unless the next word is lowercase. Saved as `<audiobook>.sync.json` (`{version, segments: [{s, e, t, p}]}`); the endpoint serves the file of the newest MP3 (else M4B) and nothing when the times are older than that recording. The player's 📖 panel binary-searches the start times on `timeupdate`.
* **The names a translation used (`backend/book_names.py`):** the AI's register of names (the "entity dossier" of the direct, polish and format-preserving pipelines) is first brought in line with the Glossary and the series (`glossary.align_dossier`: a line whose original the effective Glossary has gets the Glossary's spelling, also in its gender note; into English it is looked up by its Greek), then kept with the job as `.entity_dossier.json` (`record_dossier`, through a context variable that `main._run_translation` sets for each run: the checkpoints that also hold it are deleted when a translation succeeds; JSON, because the fallbacks that look for a job's translation take any `.txt` of its folder, dotfiles included). After the run, `refresh()` keeps in `book_names.json` the pairs of the register that are names (`name_like`: every word but small ones such as *of*, *the*, *von*, *του* starts with a capital; a live run showed the register also holds fixed phrases and objects, such as "In the cold rain" or "lantern", which are no names to carry on), that the translation writes as a name (`rendered_as_name`: its last word and at least half of its words capitalised; an object the register capitalised, "Lantern", is translated "φανάρι"; a title may lose its capital, "καπετάνιος Ντόραν Χέιλ"), that the original has and the finished translation writes, in any Greek case (`book_insights._name_key`: accents and case endings off), English → Greek or Greek → English as the book went. Editor saves (`PUT /api/jobs/{job_id}/text`) compare word counts before and after: every form of a name gone from the text and a similar word (`difflib` ratio ≥ 0.5, not there before) in as many places is a rename (`renamed_in_edit`), kept with origin `edit` and given its nominative (`Θησέα` → `Θισέα` makes `Θησέας` → `Θισέας`); one changed place is a local fix. A graphic novel keeps the names it chose across its pages (`save_comic_names`).
* **What the Glossary learns (`backend/glossary_learning.py`, `data/glossary_suggestions.json`):** after every translation and editor rename, the book's names become suggestions for its owner, English → Greek. Not offered: a pair the Glossary already has, a pair the user dismissed with that spelling, a translation's spelling over the user's own correction, a comic name lettered in capitals only. Marked (and left out of "accept all"): `glossary` (the Glossary writes it another way), `ordinary_word` (a one-word name the book's English text also has in small letters: *Will*) and `doubt` (below). `GET /api/glossary/suggestions` (the user's, corrections first, then by books and recency), `POST …/accept` (`sources` or `all`; terms go to the General category; `better: true` with `sources` puts the check's better form in instead), `POST …/dismiss` (`sources`, or `all`: every suggestion the window shows, the **✕ Απόρριψη όλων** button, after a confirmation). At most 500 per user; a deleted book is taken off them.
  * **A Greek form that does not look right (`check_suggestions`):** live finding, *Perverseness* offered as *Περνερσότητα*, no Greek word. When a translation English ⇄ Greek finishes and brought new suggestions, `main._start_suggestions_check()` starts a background task of its own (the translation's task has ended; a task of the same book, such as its audiobook, is never unregistered by it): the suggestions not checked yet (this book's first, then the newest; at most 60, `CHECK_MAX`) go to Gemini in one request, Flash-Lite first (`LIGHT_MODELS_FIRST`), temperature 0, with the user's Gemini key (`resolve_gemini_api_key(..., gemini_only=True)`: never a paid engine; with accounts on, only the owner's keys; without a key nothing is asked). The answer is `{"doubts": [{"n", "reason": not_a_word | misspelt | wrong_sense, "better"}]}` (`parse_doubts`: known reasons, once each; a better form must be in Greek letters (80 % of them) and differ from the suggestion's, or the doubt goes; an odd answer marks nothing and is not cached). Live finding: Flash-Lite found *Περνερσότητα* garbled but offered *Perverseness* or the French *Perversité*: the doubts without a Greek better form are asked once more in one small request of the usual (full) model (`_BETTER_TASK`, the same part of speech; `parse_better`); if that fails, the doubt stays without a better form. The prompt counts a learned or older form beside the everyday one as right (*Πλούτων* / *Πλούτωνας*: live, a false 🤔 before that rule). Stored on the suggestion as `checked` (the form checked) and `doubt`; a new spelling of the name is checked again. Never questioned: the user's own corrections (`origin: edit`, also when they confirm a doubted form) and the Greek of a Greek original (`greek_written`: every book of the suggestion was translated into Greek). Quota, key or network errors and the 180-second limit leave the suggestions unchecked for the next translation; the translation itself is never affected.
* **Series (`backend/series.py`, `data/series.json`):** per user, `{series_id: {name, books: [job_id…]}}`, a book in one series at most. `_run_translation` puts `series.series_terms()` in `glossary.use_job_terms()` for that run (a context variable, inherited by its tasks and threads): the names of the books before it, the nearest book winning, a translation's names (with the user's corrections) over the Greek names (not the common terms) of a 👥 Characters & terms list, at most 400. `load_glossary()` returns them after the user's terms (which win, whatever the capitals) only inside that run, so the prompt's Glossary rules, `align_dossier`, the post-pass `apply_glossary(translated=True)` and the comic names all follow the series. Endpoints: `GET/POST /api/series`, `PUT/DELETE /api/series/{series_id}` (`name`, `books` in their new order), `GET/PUT /api/jobs/{job_id}/series` (`series_id`, `position`; the GET also lists the earlier books with their saved summary for Book Insights). `GET /api/jobs` carries each book's `series` and `reading`, and a finished job's ⚠️ step as `note`.
* **🏛️ The Library (`backend/library_books.py`, `backend/api/library_books.py`, `frontend/library_books.js`):** each user's own e-books, kept as they are (EPUB, PDF, MOBI, AZW3/AZW, FB2, CBZ, CBR, DJVU, DOCX, RTF, TXT; any language, no language check: nothing is read). Stored in `data/library/`: `index.json` (`quota_mb` and the records: id (12 hex), owner, title, author, language, format, file_name, size, sha256, source upload|translation, job_id, added_at) and `<book id>/<file name>`; outside `temp/`, so the cleanup never touches it. Title, author and language from the file's own tags (EPUB OPF, DOCX core properties, FB2 title-info: looked for in the first 512 KB as text, never parsed as XML, so no entity is expanded; PDF through PyMuPDF), else the title from the name. The same SHA-256 twice for one owner is 409; past the owner's limit 413. **Access:** `request_context.can_view_owner()`: a user their own books only (another user's is 404 everywhere), an administrator every user's (`?scope=mine`: their own and those from before accounts), accounts off: all. **Limit:** `quota_mb` (default 1,024) per user, set by an administrator (`PUT /api/library/quota`, also in `auth._ADMIN_ONLY`); administrators and an app without accounts have none. Uploads stream to `data/library/.incoming/` with the app's 250 MB per file, the limit checked from Content-Length first and on the file. **On request:** `POST /api/library/books/from-job` makes the file with `main.serve_output()` (the download's own code: format and layout as chosen) and copies it in, titled *Book (Ελληνικά)*; 🌐 / 🎧 on a book download it in the page and give it to `processFile(file, 'tr' | 'ab')`, so the upload's own checks (format, unsupported or turned-off language) apply then. **OPDS:** `connections._library_books()` (the catalogue's own `own()` rule) adds the **Βιβλιοθήκη · Library** folder (`/opds/<token>/library/`) and the uploaded books after the translations on the first page; `/opds/<token>/library/<id>/<file name>` serves the file (GET and HEAD). A failure there leaves the catalogue as it was. **Backup:** the books chosen as the jobs are (`api/library.backup_start`) go as `library/<id>/<file name>` with their records in the manifest's `library`; such a backup is version 2 (an older BookApp refuses it as newer), one without them version 1 as before; `backup._library_member()` accepts only `library/<12 hex>/<one safe name>`, and restore adds them with `add_file()` (duplicates and what does not fit counted in `library_left`). Requests: `POST /api/library/books` and `.../from-job` count as uploads (`rate_limit`). A deleted user's books stay, for an administrator to see and delete, as their jobs do. **Series:** the series are those of `backend/series.py` (📚 Σειρές, `data/series.json`), untouched; a Library book's membership is in its own record (`series_id`, `series_number`: an integer or a decimal like 2.5, 0 to 9999, or none; `series_hint`: `{series_id|null, name, number, why: metadata|name}` or none), so the jobs' series and the translation's name continuity are as before. `library_books.recognize_series()` runs as a book comes in, outside the index lock, and only these put a book in a series: the job it comes from (`series.find`, `from-job`'s original passes `series_from`), a job original of the owner with the same size and SHA-256, a series of the owner's named in the file (EPUB: Calibre's `calibre:series` / `calibre:series_index`, else EPUB 3's `belongs-to-collection` with `group-position`; FB2: `<sequence name number>`; found as tags in the first 512 KB like the title, never parsed as XML), matched without case. Otherwise only a `series_hint`: a series named in the file that does not exist (accepted: made by name with `series.create`, which returns an existing one of that name), or a job of one of the owner's series whose file name has at least 3/4 of the same words and the same numbers (`similar_names`). Another owner's series is never used, and any failure there is no series, never a refusal. `PUT /api/library/books/{id}` checks a `series_id` against the **book owner's** series (404 otherwise; an administrator's `series_name` makes the series for the book's owner). `series.delete()` calls `library_books.forget_series()`: the books stay, in none, and hints pointing at it go; `_summary` also drops a series id or hint whose series is gone. The page's 🌐 / 🎧 place the new job in the book's series (`PUT /api/jobs/{job}/series`, the number rounded, none: the end) only for the user's own book and with the 📚 switch on (`localStorage` `bookapp_library_carry_series` = `0` turns it off). The list's page size is the page's own (`localStorage` `bookapp_library_page_size`: 10 by default, 20, 50 or 100; the choice under the list once there are more than 10 books). On a phone (≤ 480 px) a book card is a grid (`.lib-book-info { display: contents }`): the icon beside the title and author, the suggestion and the buttons across the card, the two long buttons with their short labels (`.lib-wide` / `.lib-narrow`). OPDS: inside `/opds/<token>/library/` a folder per series of the token owner's that holds Library books, `/opds/<token>/library/series/<series id>/` with them by number then title (titles *N. …*); the route is registered before the book route. Backup: each record carries `series_name` and `series_number` (ids are this server's own), and a restore finds or makes the series by name.
* **The EPUB's Characters page (`backend/epub_extras.py`):** per book, `epub_options.json` `{"characters": true}` (`GET/PUT /api/jobs/{job_id}/epub-options`, which also says whether a list is there and how long). When on and the job has a 👥 Characters & terms record in the translation's language, `serve_output` and `serve_bilingual` (also for the e-reader catalogue) hand out a copy in `extras/` with an XHTML page added: in the manifest, in the spine before the first item that is not the cover, title page or contents, first in the EPUB 3 nav and the NCX (play order renumbered). Names come from `book_names.json` (else the list's own), descriptions from `intro`: the first section's description, recorded by `insights_more._characters` (a list made before has only the role). The page is XHTML for the book's version: an EPUB 3 page (`<section epub:type="dramatis-personae">`), or for an EPUB 2 book (`<package version="2.0">`, as format-preserved books from Calibre or Sigil often are) an XHTML 1.1 page with a `<div>`, which older Adobe-based readers expect; it goes into the OPF's own folder, whatever it is called (`OEBPS/`, `EPUB/`), and its manifest and spine entries take the OPF's own element prefix (`<opf:item>`, as older tools write) so the OPF stays valid; URL-encoded hrefs still find the nav and NCX. The copy is made again when the EPUB, the option, the list or the names are newer.
* **Reading-position sync (`backend/reading_sync.py`, `backend/api/sync.py`, `data/reading_sync.json`):** the KOReader sync protocol (as `koreader-sync-server`) at `/kosync`: `GET /users/auth`, `PUT /syncs/progress`, `GET /syncs/progress/{document}`, `GET /healthcheck`, and `POST /users/create`, which succeeds only for the account's own credentials (accounts are made in BookApp). Open for sign-in and device pairing, exempt from the cross-site guard and answered with `Access-Control-Allow-Origin: *` (a reading app signs in with its `x-auth-user` / `x-auth-key` headers, never with cookies; a preflight is answered outermost, before the app's CORS rules). The user name is the BookApp one (any with accounts off); the key is the MD5 of the sync password that `POST /api/connections/sync` makes (shown once; only `sha256(md5)` is stored; `DELETE` removes it). A book is known by KOReader's partial MD5 of its file (1 KB at 0 and at 1024·4^i, i = 0…10) or the MD5 of its file name: `note_file()` records both for every EPUB, PDF, CBZ, DOCX and TXT that `serve_output` / `serve_bilingual` hand out (downloads and the catalogue), under the download name and the catalogue's, for the user it is handed to (the catalogue's token user, the signed-in user): the same file can be several users' books, for example copies of one backup restored by two users, and a shared map let the last one take another user's book over. `GET /api/jobs/{job_id}/reading-position` gives the latest position of any of the book's files and the original's page (EPUB: chapter) that the share reaches by text length, for the story so far.
* **Backups (`backend/backup.py`, `temp/backups/`):** `POST /api/backup` (`include_audio`) starts a thread that writes one ZIP: `bookapp-backup.json` (format, version, the job records as `_job_to_db_dict` gives them, the user's series of these books, their reading positions, the Glossary's terms) and `jobs/<id>/upload/…`, `jobs/<id>/output/…` (not `extras/`, part files, or audio unless asked; running jobs are left out). PDFs, EPUBs, images and audio are stored, the rest deflated. `GET /api/backup/{task}` follows it, `…/download` hands it out (the task's own user only; files go after 24 h). `POST /api/backup/restore` takes the ZIP as the raw request body (streamed to disk, at most `BOOKAPP_MAX_RESTORE_GB`, default 50, and only with twice its size free) and restores it in a thread: first the whole file is checked (at most 200,000 entries; only those paths; every part of a path not empty, `.`, `..`, with `\`, `:` or a reserved device name; uncompressed sizes within the free space minus 200 MB; the manifest's format and version), then each book is extracted into a hidden staging folder, its record saved: new owner and paths; the file name cleaned as an upload's (one name, no folders, no reserved device name), because `_heal_file_path` joins it to the uploads folder; languages only plain words (`[a-z][a-z-]{0,19}`), because a translation's file name holds its target language; file type, output format, layout, mode and status only known values (anything else becomes the default, a running job idle); audiobook settings only plain values and the folders renamed into place. A job id the same user has is skipped; one another user has comes in under a new id. Series are made again (by name), positions merged (a newer one kept), Glossary terms added only where no term for the word exists. API keys, accounts and settings are never in a backup. Clear All (`DELETE /api/jobs`) leaves `temp/backups/` alone and takes every deleted book out of the series, the reading positions and the Glossary suggestions (`forget_books`), as deleting one book does (`purge_job`).
* **Contents page in the Literature layout (`exporter._prepare_literature_chapters`, `_contents_page`):** a page of 3+ titles each followed by a page number (on its own line or at the line's end, rising) becomes a contents chapter (`"toc": True`, titled Περιεχόμενα/Contents) without the original edition's numbers. The same titles standing alone on later pages open chapters. `_export_literature_pdf` prints each entry's page in the new PDF (as the footers count it) and writes bookmarks for every titled chapter (`doc.set_toc`). DOCX and EPUB show the entries as a plain list.
* **Multi-Key Gemini API Pool & Failover Manager (`backend/gemini_key_pool.py`):** Manages up to **8 free Google Gemini API Keys** (`MAX_KEYS`) simultaneously across different Google accounts (each key adds Google's free allowance, which is set per model and per day and can be small, e.g. 20 requests/day for `gemini-3.5-flash`). Features sliding-window rate limiting (`GeminiRateLimiter` tracking RPM/TPM and smoothing request pacing), explicit Retry-After support, intelligent error payload classification (`parse_gemini_error`), per-model quota cooldown isolation (`_MODEL_COOLDOWNS`: a model whose daily allowance is used up does not block the other models on the same key; Google names the model behind an alias such as `gemini-pro-latest`, and both rest; a daily limit of 0 means a day), a key with no model left for the day spent until its first model renews (`ai_polisher._mark_key_spent_if_no_model_left`: Google's free tier names a model in every daily-limit answer, never the key, so without this a used-up key stayed 'active' and work fell back to the free engine even when set to wait; only calls that may use every model decide it, not the full-models-only pass), seamless key rotation upon HTTP 429 daily exhaustion, requests taking the keys in turn (`GeminiKeyPool.next_key`, so parallel batches add up every key's RPM and daily allowance), the strongest model on every key before a weaker one (`key_for_better_model`: a request whose best model reached its limit on this key moves to a key that still has it, both in `ai_polisher._call_gemini_api` and the comic Vision calls), model lists cached per key (`_MODELS_BY_KEY`), an overloaded model (HTTP 5xx) tried last for 2 minutes (`OVERLOADED_MODEL_PENALTY_S`), transient burst backoff (`retryDelay <= 60s`), thread-safe per-key cooldown timers, automatic circuit breaker reset when cooldowns expire (only the breaker: keys still spent or rejected stay marked, `release_gemini_quota_breaker`) or new keys are saved (every key tried again), and live status endpoints (`GET/POST /api/gemini/pool`). A key Google rejects (HTTP 400 `API_KEY_INVALID`, 401, 403) goes through `GeminiKeyPool.mark_key_invalid`: it rests for a day like a spent key, and `get_pool_status()` reports `is_invalid` and `invalid_reason` (Google's own sentence, `google_error_message`, never the key) per slot and `invalid_keys` / `all_invalid` for the pool; a later quota answer, a reset or removing the key clears it. When every key was rejected, `get_gemini_quota_info()` answers `keys_invalid: true` with what to do instead of a renewal time; such a stop is still a quota stop (`job_manager.is_quota_error`, `isQuotaMessage`), so the work continues once a valid key is saved, and a queued document waits with `queue_manager.KEYS_REJECTED_STEP`. A job that meets a rejected key ends with `rejected_key_message()` instead of Google's raw JSON (translation, audiobook, AI Polish). The keys window shows a spent key in red with the time it works again, a rejected one as `❌ Μη έγκυρο κλειδί` with the reason, and a red notice when either happens (`announceGeminiKeyChange`, once per change).
* **Gemini not answering is not the daily limit; the free engine's share is always stated (`ai_polisher.gemini_outage`, `wait_out_gemini_outage`, `record_free_engine`, `free_engine_notes`):** `_call_gemini_api` raises `DailyQuotaExhaustedError` only for the daily limit; when every model on every key fails for another reason (per-minute 429 bursts on every key, 5xx "overloaded", timeouts, a dropped connection) it raises a plain `RuntimeError`. Before, both AI pipelines handed such a batch to the free engine (`translator._translate_with_retry`) also with `quota_behavior="wait"`, and nothing told the user (one INFO log line). Now `gemini_outage(error)` tells an outage (status 429/500/502/503/504, timeout, connection, `aiohttp.ClientError`, `asyncio.TimeoutError`) from the daily limit, a rejected key and a cut, blocked or unusable answer (`_TruncatedOutputError`, `_ContentBlockedError`, `_BadAnswerError`), and `wait_out_gemini_outage(call, quota_behavior, on_wait)` asks again after `GEMINI_OUTAGE_WAITS` (30 s, 1, 2, 4, 8 min, then 10 min, ~6 h in all) with "wait", raising `GeminiUnavailableError` at the end (the job stops, resumable, `_is_quota_failure` is False for it), or after `GEMINI_OUTAGE_WAITS_FALLBACK` (15 s, 45 s) with "fallback", then the error itself. The job's step meanwhile is `outage_step()`. Where it applies: `ai_segment_translator.translate_segments_with_gemini` (EPUB→EPUB, DOCX→DOCX with AI Polish) wraps each batch request; a non-outage failure of a batch of several segments is asked again in halves; and `translate_and_polish_direct_with_gemini` (every other AI translation) wraps each batch (`_worker`), while its page and paragraph splitting re-raises an outage with "wait" instead of giving that half to the free engine. The Gemini stand-in for a refusing Google (`translator.failover_in_batches`, no AI Polish) passes `outage_waits=()` and is unchanged. Comics with real text in their balloons (`comic_translator._translate_page_vector`): the free engine's draft of each balloon is polished by `_ai_polish_comic_balloons` through `wait_out_gemini_outage` too; a page whose polish failed, or a balloon left out of the answer, keeps the draft and is counted in `polish_report` (`report=` of both functions), and `translate_comic_document` adds `free_engine_notes(polish_report)` to its notes (before, such a page kept the drafts without a word, with "wait" too). AI Polish ticked without a Gemini key (Basic mode ticks it) ends with `AI Polish was on, but there was no Gemini key: the free engine (Google) translated it.` The editor's ✨ AI Polish (`POST /api/polish`) passes `report=` (keeping its single retry: the request waits for the answer) and answers `note` (`polish_notes(report, "text")`, e.g. `AI Polish left 25% of the text as it was, because Gemini was not answering.`), also the job's ⚠️ step; the page shows it instead of *AI Polish complete*. The audiobook's AI Polish for Spoken Audio (`tts_engine` → `polish_text_with_gemini(report=, wait_out_outages=True, on_wait=)`): each batch or chunk asks through `wait_out_gemini_outage` (other callers, the editor's AI Polish and the 2nd pass, keep their single retry); a split half no longer swallows the daily limit, nor with "wait" an outage; what is left as written is counted (kept in `.polish_checkpoint.json` as `unpolished` / `unpolished_chunks`), and `polish_notes(report)` adds parts to the audiobook's last step (`⚠️ Audiobook ready! 6.3% of the text is read as written, without AI Polish for spoken audio, because Gemini was not answering.`); with "fallback" a Gemini that stays silent leaves the text as written instead of failing the audiobook. Gemini Vision with "wait": `scan_reader.read_scanned_text(quota_behavior="wait", on_wait=)` (a translation's or an audiobook's scanned book, from `main._read_scanned_book`) waits each page out instead of two tries 3 s apart and a `ScanReadError`; a scanned comic page whose Vision request failed with an outage (`_VisionNotAnswering`: a 429 per-minute limit, 503, a timeout, a connection, never "quota") is waited out in `translate_comic_document` instead of staying untranslated; "fallback" and Book Insights keep their behaviour (no free engine reads a picture). The page reads `·` (the Greek `;` it writes between joined notes) as a separator too, and a changing part of a known sentence does not cross it (`i18n.js` `pieces`, the strict pattern). Whatever the free engine still translates in an AI translation ("fallback", or a passage Gemini cannot translate at all) is counted with its reason (`quota`, `unavailable`, `answers`) in a report dict (`report=` of both functions; `_run_translation` passes one), kept per batch in `.direct_ai_checkpoint.json` (`free`) so a resumed translation still counts it, and `free_engine_notes(report)` adds to the finished job's ⚠️ step, e.g. `The free engine (Google), not Gemini, translated 6.3% of the text (12 passages). Gemini was not answering (per-minute limit, overload or connection).` `GET /api/jobs` gives a finished job's ⚠️ step as `note` (Session History shows it under the book's line, `.history-note`); the queue line already shows each book's last step. A direct batch the free engine took shows `⚠️ Gemini did not translate batch N of M: the free engine translated it.` while it runs (the daily limit keeps `⚠️ Όριο Gemini: …`). Books translated before can be measured with `scripts/check_translations.py` (below).
* **The second chance before the result is shown (`translate_and_polish_direct_with_gemini`, `translate_segments_with_gemini`):** after the batches, the direct path asks Gemini again for each page the free engine translated (`page_free`, filled by `_page_free` in the worker's fallback and in the page and paragraph splitting; kept in the checkpoint's `free[batch]["pages"]` so a resumed job knows them) and each page `find_untranslated_pages` still flags, at most `REPAIR_PAGES_MAX` (60), one page per request through `_translate_items_reliably(..., depth=3, extra_rule=_REPAIR_PAGE_RULE_EL/EN)` (another system prompt, so neither the cache's answer nor the same choice comes back; `depth=3`: a page blocked again is split once, 3 requests at most, not down to its paragraphs), under the same semaphore. A page is replaced in its batch (`_replace_marked_page`, the checkpoint too) only if no part of the answer came from the free engine and, for a flagged page, it no longer copies the page's prose; for a page the free engine had, `_forget_free_page` takes its characters, parts and each reason's share (`{"chars", "parts", "reasons"}` per page, `_free_page_entry` also reads the `[chars, why, parts]` of a checkpoint written by 27eb0ce) out of the report and out of its batch's checkpoint entry (a sample's checkpoint is kept for the whole book, which counts its batches again: before, a page fixed in the 🧪 sample was counted again in the whole book's note), so the ⚠️ note counts only what is left. A rejected key, the daily limit, `GeminiUnavailableError` or an outage stops the second chance (no request per page against a silent Gemini); the pages stay as they were. The step meanwhile: `🔁 Asking Gemini again for N page(s) left in the original language or translated by the free engine...`. Skipped with the test keys (`AQ.Test…`, `AIzaTest…`) and while the daily limit's breaker is on. `translate_segments_with_gemini` does the same for the segments still without a translation whose reason is not `quota`: groups of `SECOND_CHANCE_GROUP` (5), at most `SECOND_CHANCE_MAX` (300), `_SECOND_TRY_EL/EN` added to the system prompt, the same language checks (`_translated_only`) and `copied_segment`; an outage stops it too. `_translated_only(got, ids)` also refuses, in every direction, an answer that copies 25 words or more of its segment's running prose (`_copied_source_prose`, the page path's rule): before, English → Greek in place had no language check and `copied_segment` looks at 4–40 words only, so a whole paragraph Gemini handed back in English was kept as its translation without a word; now it gets the second chance, then the free engine, counted. What Gemini keeps again goes to the free engine as before, counted. The leftover note now says `N page(s) still contain text in the original language (pages … of the original), also after asking Gemini again: perhaps quotations kept on purpose (an epigraph, verse discussed for its metre); please check them.`
* **Categorized Terminology Engine (`backend/translator.py`, `config/glossary.json`):** High-speed terminology substitution engine with **3,366+ preconfigured terms** across Technical (1,130), Literary (1,032), and General (1,204) categories. Implements idempotent single-pass placeholder replacement, regex backslash safety, symbol-safe word boundaries, automatic domain isolation (excluding IT/DevOps terms in literary, comic, and poetry modes), and live CRUD REST endpoints (`GET/POST /api/glossary`). In a finished Greek translation (`apply_glossary(..., translated=True)`), an English term inside a Greek sentence is not replaced: its Greek translation follows it once per document, in parentheses (one `explained` set per document).
* **Test Isolation (`run_all_tests.py`, `tests/_sandbox_guard.py`):** The runner copies the code to a temporary folder and runs the suites there on a free port, with an empty database and without keys, then deletes the copy. Test files exit immediately outside it. Name-based test-job detection and purge (`is_test_job_identifier`, `cleanup_test_jobs`) only work when `BOOKAPP_TEST_MODE=1`, which the sandbox sets. **Never set it on a real installation:** there, a file called `Bookkeeping.pdf` would count as test junk.
* **Format-preserved outputs (`backend/format_sync.py`):**
  * **Marker:** the pipeline records how each output was made in `.format_preserved.json` in the job's output folder. Older jobs without a marker are detected conservatively.
  * **Edits:** Editor and AI Polish changes are mapped onto the document's text nodes and written atomically with the text. If an edit can't be placed safely, or the file is locked, the API returns **HTTP 409** and changes nothing.
  * **Never rebuilt:** cover changes, layout downloads and refinement leave these files as they are.
  * **Limits:** EPUB table-of-contents entries and DOCX hyperlink text are not edited in the document; for comics only the text copy changes.

### What Uses Gemini (AI Tokens) and What Does Not
Every Gemini request goes through `ai_polisher._call_gemini_api` (key pool, rate limiter, cache, usage accounting), except the comic Vision calls of `comic_translator.py`, which use the same key pool and accounting. Each request runs on the keys of the user the work belongs to (with user accounts) and is counted in `record_gemini_usage`: requests and tokens per user per day, shown as **Gemini today** in the 👤 menu, the 🔑 window and 👥 Users. A result served from the cache (`data/bookapp.db`, `gemini_polish_v5`, `gemini_comic_vision_v2`) or a stored insight is counted as *cached*, not as a request.

| Feature | Code | Gemini |
|---|---|---|
| AI translation (page-based) | `ai_polisher.translate_and_polish_direct_with_gemini` (+ `_extract_entity_dossier` at the start) | ✅ one request per batch of pages, 1–2 for the dossier |
| AI translation keeping the DOCX / EPUB format | `ai_segment_translator.translate_segments_with_gemini` | ✅ one request per batch of paragraphs |
| 🏆 Maximum quality | `ai_polisher.revise_translation_against_source` (full models only, `_FULL_MODELS_ONLY`) | ✅ a second pass |
| ✨ AI Polish of a text or a finished translation | `ai_polisher.polish_text_with_gemini` via `POST /api/polish` | ✅ |
| ✨ AI Polish for Spoken Audio | `tts_engine` → `polish_text_with_gemini` | ✅ |
| Comics | `comic_translator` (Vision for balloons in the picture; dialogue polish with a key) | ✅ partly; text balloons use the free engine |
| Scanned PDFs | `scan_reader` (Gemini Vision, one request per page, text kept) | ✅ |
| Book Insights (all kinds) and Ask the book | `book_insights._ai`, `insights_more` (Ask: plus one small `search_terms` request for a long book) | ✅ stored results reused |
| Book Insights of a whole series and Ask the series | `series_insights` (each book's own results first, stored with the book; summary, synopsis and the series so far one more request; characters, timeline, map merged without one; Ask: one large request, a long series one or two small `search_terms` requests) | ✅ stored results reused |
| Free engine when Google refuses | `translator` (Gemini failover with the user's key) | ✅ only then |
| Free translation | `translator` (Google's free web service, MyMemory) | ❌ |
| Audiobook voices, M4B, insight audio | `tts_engine` (edge-tts) | ❌ |
| The book at a glance | `book_stats` | ❌ |
| Genre / language detection, request estimate | `genre_detector`, `main._estimate_requests` (`GET /api/translate/estimate/{job_id}`) | ❌ |
| Final quality check, Greek typography | `output_refiner`, `typography` | ❌ |
| Glossary and its suggestions, series, EPUB Characters page | `glossary`, `glossary_learning`, `series`, `book_names`, `epub_extras` (from a stored 👥 Characters result) | ❌ |
| Editor, bilingual, exports | `exporter`, `bilingual`, `format_preserver` | ❌ |
| Search, OPDS catalogue, reading sync, pairing, backup, accounts | `library_search`, `connections`, `reading_sync`, `device_pairing`, `backup`, `auth` | ❌ |

With a paid engine picked (Claude or OpenAI), every ✅ row except comics and the free engine's stand-in runs on it (`_call_gemini_api` → `_call_paid_engine` → `ai_engines.generate`), charged per request to the user's own account with that company and counted with its cost; the ❌ rows stay free.

---

## 2. System Prerequisites

### Operating System
* **Windows:** Windows 10, Windows 11, or Windows Server 2016/2019/2022 (Docker Desktop: Windows 10 22H2 or Windows 11, with virtualization on).
* **Linux:** Ubuntu 20.04+, Debian 11+, RHEL/CentOS 8+, AlmaLinux/Rocky Linux.
* **Synology:** DSM 7.2 or newer: with Container Manager, or without it on a 64-bit model (x86-64 or 64-bit ARM, glibc 2.28+; see [3.4](#34-synology-nas-without-docker-python--task-scheduler)).
* **macOS:** macOS 11 Big Sur or newer.

### Software Requirements
* **Python 3.11 through 3.15** with `pip` and `venv`.
* **Git** (for cloning and pulling updates).
* **FFmpeg** (needed for M4B): installed automatically with the `imageio-ffmpeg` dependency; an FFmpeg on `PATH` takes precedence.
* **Linux without Docker:** install `libarchive-tools` (bsdtar reads `.cbr` uploads) and fonts with Greek and italic faces, e.g. `fonts-dejavu-core fonts-dejavu-extra fonts-liberation`. Without an italic face, PDF italics are drawn by leaning the regular face.
* **Windows without Docker:** only Python and Git. Windows' fonts are used, its built-in `tar` (bsdtar) reads `.cbr` comics (7-Zip too, if installed), and FFmpeg comes with the Python packages.
* **Synology without Docker:** Python 3.11+ from SynoCommunity, the Git Server package, and the DejaVu fonts copied where BookApp looks for them (`/usr/share/fonts/truetype/dejavu`, by the start script of [3.4](#34-synology-nas-without-docker-python--task-scheduler)). DSM's 7-Zip reads `.cbr` comics.
* **With Docker** (any system): nothing else; the image holds Python, FFmpeg, bsdtar and the fonts.
* **The optional paid AI engines** use Anthropic's and OpenAI's official Python SDKs (`anthropic`, `openai`), installed with `requirements.txt` (and in the Docker image). They are imported only when a user picks Claude or OpenAI; on a server without them, that user's AI work stops with a message that names the missing package and the command to install it, and Gemini works as before.

### Network & Firewall Rules
* **Inbound:** Port `8000` by default (any port with `BOOKAPP_PORT` in Docker or `--port` without Docker), or `80`/`443` behind a reverse proxy.
* **Outbound Internet Access:**
  * `translate.googleapis.com:443` (HTTPS) for translation services.
  * `*.speech.microsoft.com:443` (WSS / HTTPS) for Microsoft Edge neural voice synthesis.
  * `generativelanguage.googleapis.com:443` (HTTPS) when using Google Gemini API keys.
  * `api.anthropic.com:443` and `api.openai.com:443` (HTTPS) only when a user picks Claude or OpenAI as the AI engine.
* **E-readers:** reading apps open the OPDS catalogue on the same port as the browser (`/opds/<token>/`), and KOReader / Readest sync their reading positions at `/kosync`; behind a reverse proxy nothing extra is needed for either (Readest in a web browser needs HTTPS). The address users enter in KOReader is the one they open BookApp with plus `/kosync`: `http://<server IP>:<BOOKAPP_PORT>/kosync` (the IP from `hostname -I` on Ubuntu or **Control Panel → Network** on a Synology; the port from `.env` or `docker ps`, e.g. `0.0.0.0:2000->8000`), or `https://<domain>/kosync` behind a proxy. **📲 Συσκευές** shows it (from the page's own address) when the password is made, and warns when the page was opened as `localhost`.

### Configuration & Security Notes
* **Environment variables:**
  * `GEMINI_API_KEY`: optional; seeds the key pool. Not used while user accounts are on (`BOOKAPP_AUTH=1`): it would be everyone's key, and every user adds their own keys instead (the server log says so at startup).
  * `FINAL_REFINEMENT_ENABLED=true|false`: overrides the Final Output Refinement setting.
  * `BOOKAPP_CORS_ORIGINS="https://a.example,https://b.example"`: extra origins allowed to call the API cross-origin. Normally unnecessary: the UI is served by the same server (same origin), including behind Nginx, on a LAN or in Docker.
  * `BOOKAPP_MAX_RESTORE_GB` (default `50`): the largest backup ZIP that **💾 Αντίγραφο ασφαλείας → Επαναφορά** accepts.
  * `BOOKAPP_RATE_LIMIT=0`: turns off the limits on costly requests (below). On by default; the test suite turns them off for its own server.
* **CORS policy:** only same-origin requests and local development origins (`http(s)://localhost`, `127.0.0.1` and `[::1]`, any port) receive CORS permission. Other websites open in the user's browser cannot read API responses, such as `/api/settings`, which contains the Gemini keys. They also cannot send JSON or DELETE requests to the app.
* **Input validation:** `output_format`, `layout_mode`, `reading_direction` and `quota_behavior` accept only known values, and languages only plain words (they become part of file names); anything else is HTTP 400.
* **Network exposure:** without user accounts the app is single-user. `run.py` and `start_bookapp.bat` bind to `127.0.0.1`. The Docker image binds to `0.0.0.0`, so on a LAN anyone who can reach port 8000 can use the app. For a server shared by several people, switch on **user accounts** (`BOOKAPP_AUTH=1`, see [User Accounts & Administrators](#user-accounts--administrators-sign-in)) and serve it over HTTPS. For one person on a home network, device pairing (below) is enough.
* **`BOOKAPP_AUTH=1`:** user accounts with administrators (sign-in required). It replaces device pairing: `BOOKAPP_PAIRING` is ignored while it is on.
* **Gemini API keys** are stored only on the server: in `config/settings.json`, or with user accounts on, per user in `data/auth.db` (table `user_api_keys`, owner-only file permissions on Linux, deleted with the account). The paid engines' keys, model and the picked engine: `config/settings.json` (`ai_engine`, `anthropic_api_key`, `anthropic_model`, `openai_api_key`, `openai_model`), or per user in `data/auth.db` (table `user_ai_engines`, deleted with the account). `GET /api/settings` returns masked forms (`AIzaSy...4f2D`), and the browser never stores keys. `GeminiKeyPool.set_keys` and `resolve_gemini_api_key` map masked values back to the stored keys, and drop unknown masked values; with user accounts only to the requester's own keys, so a masked form of another user's key is dropped.
* **Limits on costly requests (`backend/rate_limit.py`):** per user (with accounts) or per address (without), over
  the last 10 minutes: 100 uploads (also a cover, a backup to restore), 40 jobs started (translations, audiobooks, AI
  Polish, the batch queue, a backup made), 60 AI requests (Book Insights, questions, exports, key checks, the cost
  test), 120 voice samples. Ordinary use never reaches them (a batch of 20 books, one question after another); a script
  or a page left hammering the server gets HTTP 429 with `Retry-After` and *"Too many requests in a short time: try
  again in N minute(s)"* (in Greek in the Greek page), and the log a `[Limits]` line. Reading, downloads, settings
  and signing in are not counted (signing in has its own lockout). The counts live in memory.
  `BOOKAPP_RATE_LIMIT=0` turns them off.
* **A monthly spending limit for Claude and OpenAI (`ai_engines.spending`, `data/paid_spending.json`):** each user
  (the server's one setting without accounts) can set the most a month may cost, for both paid engines together, in
  **🔑 → Μηνιαίο όριο δαπάνης** (`POST /api/settings` `paid_monthly_limit_usd`, 0 = none). Every paid request adds
  its cost to the month (kept on disk, 24 months); once the month reaches the limit, every paid request is refused
  with the reason (`PaidEngineError`: the job stops, never retried by itself) until the limit is raised or the month
  ends. Requests already running when it is reached still finish (at most 4 at once per engine), so a month may end
  a little above it. The estimate gives what is left (`paid.month_left_usd`) and the page warns when a job may not
  fit. Gemini stays free and is never limited by it; a deleted user's months and limit go too. Set a limit with the
  company as well (Anthropic and OpenAI consoles): BookApp's limit counts BookApp's requests only.
* **Error messages without the server's paths or keys (`backend/safe_errors.py`):** a job's error and progress line
  (`update_job`) and the error answers that pass an exception's text on keep the message but not the server's disk
  paths (*"…: '/app/temp/uploads/…/Book.pdf'"* becomes *"…: 'Book.pdf'"*, Windows and network paths too) or keys
  (*AIza…*, *sk-ant…*, a URL's `?key=`), and stay under 1,000 characters. The full text stays in the server's log.
  Unhandled errors answer *Internal Server Error* without a traceback, as before.
* **Search engines kept out:** every answer carries `X-Robots-Tag: noindex, nofollow`, `/robots.txt` says
  `Disallow: /` (reachable without signing in or pairing), and both pages have a robots `noindex` tag. A server
  reachable from the internet is not listed by search engines.
* **The page's files:** HTML, scripts and styles are sent compressed (gzip, about a quarter of their size) to every
  browser that asks for it, and with `Cache-Control: no-cache`: the browser keeps them and asks whether they changed
  (304 when not, by their ETag), so a visit no longer downloads the ~930 KB again, yet never runs an older script.
  Downloads, audio, covers, the API and the progress streams are not compressed.
* **No keys in the repository (`scripts/secret_scan.py`):** finds Google (Gemini), Anthropic, OpenAI, GitHub, AWS,
  Slack, Hugging Face and Stripe keys and private key files, and files that must never be committed
  (`config/settings*.json`, `.env`, the databases in `data/`, key files); it prints file, line (and for the history the
  commit) and only a key's first characters. GitHub Actions runs it over every version in the history on every push,
  pull request and weekly run (job *secrets*). Before committing: `python scripts/secret_scan.py` (the tracked files)
  or `--staged`; as a git hook, a file `.git/hooks/pre-commit` with
  `#!/bin/sh` and `python scripts/secret_scan.py --staged`. Also turn on GitHub's own **push protection**, which
  refuses a push that carries a known kind of key: in the repository's *Settings*, the security section, **Push
  protection** (free on public repositories; check that it is on). A key that ever reached GitHub must be
  changed at its company, not only removed: the history keeps it.
* **Device pairing (optional, no password; single user):**
  * **Enabling:** set `BOOKAPP_PAIRING=1`. Only trusted clients can use the app: the host computer (loopback) and paired devices. Unpaired clients get HTTP 403 (a JSON message for `/api/*`, an explanatory page otherwise). `/api/health` stays open for health checks.
  * **First device:** at startup the server logs a one-time link `http://<this-computer>:8000/pair?code=...`, valid 15 minutes and single use. Opening it sets a 1-year HttpOnly, SameSite=Lax cookie.
  * **More devices:** create links from any trusted device in **🔑 Μηχανή AI & κλειδιά API → 📱 Συσκευές**, which also lists devices and lets you revoke them.
  * **Storage:** only SHA-256 hashes of device tokens are stored (`paired_devices` in settings).
  * **Reverse proxy on the same machine:** set `BOOKAPP_TRUST_LOOPBACK=0`, otherwise every proxied request looks like the host.
  * **Endpoints:** `GET /pair`, `GET /api/pairing`, `POST /api/pairing/links`, `DELETE /api/pairing/devices/{id}`.


---

## 3. Step-by-Step Installation

Pick the guide that matches the machine BookApp will run on. Copy the commands as they are; replace only values written in `<angle brackets>`.

| Where BookApp runs | With Docker | Without Docker |
|---|---|---|
| **Ubuntu server** | [3.1](#31-ubuntu-server-with-docker), recommended for servers | [3.2](#32-ubuntu-server-without-docker-python--systemd): Python and a systemd service |
| **Synology NAS** | [3.3](#33-synology-nas-with-docker-container-manager): Container Manager, with or without the command line | [3.4](#34-synology-nas-without-docker-python--task-scheduler): Python and a boot task, for models without Container Manager |
| **Windows computer** | [3.5](#35-windows-with-docker-docker-desktop): Docker Desktop | [3.6](#36-windows-without-docker-python): Python, for one person or as a Windows service |

**Which one?**
* **With Docker** is simpler to install and to update, and it brings Python, FFmpeg, the fonts and the comic tools with it. Choose it whenever Docker is available.
* **Without Docker** needs no container system: for a Synology model without Container Manager, a Windows computer where Docker Desktop isn't wanted (or its licence doesn't fit), or an Ubuntu server where you prefer a plain service.
* **For other people and devices** (phones, e-readers, the e-reader catalogue, KOReader sync) BookApp must run on a machine that stays on: a server, a NAS, or a Windows computer with the service of 3.6 (Way B) or with Docker Desktop (3.5).
* Every guide ends with the setup code of the first administrator: then continue with [3.7 First Sign-In](#37-first-sign-in-every-server-installation). Way A of 3.6 (one person, on one computer) has no sign-in.

**Values used in the guides**
* `<server-ip>`: the machine's address on your network, for example `10.9.251.250`. On Ubuntu, `hostname -I` prints it (the first value). On Synology: **Control Panel → Network → Network Interface**. On Windows: `ipconfig`, the **IPv4 Address**.
* **Port:** the examples use `8000`. Any free port from 1024 up works, for example `2000`; the guides say where to change it. People then open `http://<server-ip>:2000`. The machine's IP address is never written in any BookApp file: the app answers on every address of the machine.
* **Install folder:** `/opt/BookApp` on Ubuntu, `/volume1/docker/bookapp` on Synology with Docker, `/volume1/bookapp` on Synology without Docker, `C:\BookApp` on Windows.

### 3.1 Ubuntu Server with Docker

For Ubuntu 22.04 or 24.04 LTS (20.04 works the same way). You need SSH access (`ssh <your-user>@<server-ip>`) with an account that may use `sudo`. Docker brings Python, FFmpeg and the fonts with it: nothing else is installed on the server.

**Step 1. Install Docker Engine and Docker Compose.** Skip this step if `docker compose version` already prints `Docker Compose version v2…`.
```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```
These are the commands of Docker's official repository ([docs.docker.com/engine/install/ubuntu](https://docs.docker.com/engine/install/ubuntu/)). If Ubuntu's own `docker.io` package is already installed and works, keep it and skip this step. Don't install both.

**Step 2. Let your account run Docker without `sudo`**, then sign out:
```bash
sudo usermod -aG docker $USER
exit
```
Connect with SSH again and check:
```bash
docker compose version          # Docker Compose version v2.x
docker run --rm hello-world     # prints "Hello from Docker!"
```
Members of the `docker` group have root-level control of the server: add only administrators. Without this step, write `sudo` before every `docker` command below.

**Step 3. Download BookApp**
```bash
sudo mkdir -p /opt/BookApp
sudo chown "$USER": /opt/BookApp
git clone https://github.com/kotsimp/BookApp.git /opt/BookApp
cd /opt/BookApp
```

**Step 4. Write the server settings** in `/opt/BookApp/.env`. Docker Compose reads this file automatically, and git ignores it, so updates never overwrite it. To use port 2000, write `BOOKAPP_PORT=2000`:
```bash
cat > .env <<'EOF'
BOOKAPP_PORT=8000
BOOKAPP_AUTH=1
EOF
cat .env
```
`BOOKAPP_AUTH=1` turns on sign-in with user accounts. The other variables are listed in [Option C](#option-c-docker--docker-compose). To change the file later, use `nano .env`: Ctrl+O and Enter save, Ctrl+X exits.

**Step 5. Build and start**
```bash
docker compose up -d --build
```
The first build downloads Python, FFmpeg and the fonts and takes about 3–10 minutes. Later starts take seconds. The container starts again by itself after a reboot (`restart: unless-stopped`).

**Step 6. Check that it runs.** Write your port in place of 8000:
```bash
docker compose ps                          # STATUS: "Up … (healthy)" after about 30 seconds
curl -s http://localhost:8000/api/health   # {"status":"ok","message":"DocTranslate is running"}
```

**Step 7. Firewall.** Docker opens the published port in the firewall itself, bypassing `ufw`. Every computer that can reach the server can reach the port, whatever `ufw` says. That is why `BOOKAPP_AUTH=1` matters. On a cloud server (AWS, Azure, Hetzner and so on), also allow the port in the provider's firewall or security group.

**Step 8. Read the setup code** for the first administrator:
```bash
docker logs bookapp 2>&1 | grep -i "setup code"
```
It prints a line such as `and enter the setup code:   7K3F-9QXM`. The same code is in `sudo cat /opt/BookApp/data/setup_code.txt`. The log always mentions port 8000, which is the port inside the container. In the browser, use your own port: `http://<server-ip>:8000/setup`. Continue with [3.7 First Sign-In](#37-first-sign-in-every-server-installation).

**Everyday commands** (run them in `/opt/BookApp`)

| Task | Command |
|---|---|
| Watch the log live (Ctrl+C stops watching, not the app) | `docker logs -f bookapp` |
| Last 200 log lines | `docker logs --tail 200 bookapp` |
| Restart | `docker compose restart` |
| Stop / start | `docker compose stop` / `docker compose start` |
| Apply a changed `.env` (port, sign-in) | `docker compose up -d` |
| Account tool (here: list users) | `docker exec -it bookapp python -m backend.auth list-users` |

**Update to a new version**
```bash
cd /opt/BookApp
git pull
docker compose up -d --build
docker image prune -f        # removes the previous, now unused image
```
Users, jobs, books, settings and API keys are kept.

**Back up and restore**
```bash
cd /opt/BookApp
docker compose stop
sudo tar czf ~/bookapp-backup-$(date +%F).tar.gz data config temp .env
docker compose start
```
* **What the backup holds:**
  * `data` holds the job database and the user accounts.
  * `config` holds the settings, the API keys and the glossary.
  * `temp` holds the uploaded books and the results.
* **Keep it private:** the file contains your API keys and the password hashes.
* **Restore on a new server:**
  1. Follow Steps 1–3.
  2. Run `sudo tar xzf ~/bookapp-backup-<date>.tar.gz -C /opt/BookApp`.
  3. Run `docker compose up -d --build`.

**Uninstall**
```bash
cd /opt/BookApp
docker compose down
docker image rm bookapp:latest
sudo rm -rf /opt/BookApp       # deletes every book, user and setting: back up first
```

**Troubleshooting**

| Message or symptom | What to do |
|---|---|
| `permission denied while trying to connect to the Docker daemon socket` | Step 2 needs a new SSH sign-in (`exit`, connect again). Or write `sudo` before the command. |
| `compose build requires buildx 0.17 or later` | `sudo apt-get install -y docker-buildx-plugin` (Docker's repository) or `sudo apt-get install -y docker-buildx` (Ubuntu's `docker.io`) |
| `Bind for 0.0.0.0:8000 failed: port is already allocated` | Another program uses the port: `sudo ss -ltnp \| grep :8000` shows which one. Choose another `BOOKAPP_PORT` in `.env`, then `docker compose up -d`. |
| `curl` works on the server, but another computer's browser can't open the page | A firewall or router between them blocks the port, or a cloud security group does. Port 2000 is also used by Cisco IP phones (SCCP), and some Cisco firewalls intercept it. If so, choose another port. |
| `docker compose ps` shows `Restarting` or `unhealthy` | `docker logs --tail 100 bookapp` shows the reason. |
| A comic job says `page(s) left untranslated` | `docker logs bookapp 2>&1 \| grep "left untranslated"` shows each page with its Vision error. A rate limit, an overloaded model or a timeout passes: translate the file again, and only those pages are sent again. |
| A book job says `page(s) still contain text in the original language` | `docker logs bookapp 2>&1 \| grep -E "untranslated\(copied_words\|batch .* failed"` shows the pages the model handed back unchanged and how they were split. Those pages were asked of Gemini once more before the result (`grep "Second chance"` shows how many it translated then); what is left is usually kept on purpose (an epigraph, verse discussed for its metre). To try again, translate the file again: refused answers are never cached, so those pages are really asked again. |
| The app stops answering after an update, a restart or (with `run.py`) a code change | Older versions waited without limit for open pages' progress streams (SSE) to close before stopping. `run.py`, `start_bookapp.bat`, the Docker image and the systemd service in [Ubuntu Server without Docker](#32-ubuntu-server-without-docker-python--systemd) now pass `--timeout-graceful-shutdown 5`: after 5 s the streams are closed, running jobs are marked interrupted (resume them), and the pages reconnect. On an older install restart it (`docker compose restart`, or stop and start `run.py`). A systemd service set up earlier waits 90 s at each restart until systemd stops it: add `--timeout-graceful-shutdown 5` to its `ExecStart` line (`sudo nano /etc/systemd/system/bookapp.service`), then `sudo systemctl daemon-reload && sudo systemctl restart bookapp`. |
| Some files of a multi-file upload don't upload | The line above the queue lists each one with its reason. `Δεν ήταν δυνατή η αποθήκευση…` names the disk error (`docker logs bookapp 2>&1 \| grep "could not be stored"`): free space under `./temp`, or the folder's permissions. A `413` comes from a file over 250 MB, or from a reverse proxy's body limit (`client_max_body_size 250M;` in nginx). |
| A Maximum-quality job says `The second AI pass … did not complete` | The reason is in brackets (`quota_exhausted`, `revision_unusable`, …) and in `revision_report`; `docker logs bookapp 2>&1 \| grep -i revision` shows it. The exported book is the first-pass translation. |
| `failed to solve: DeadlineExceeded … load metadata for docker.io/library/python:3.11-slim` | Docker Hub didn't answer in time, so the build stopped and the old container keeps running unchanged. Run the command again later. A changed `.env` (port, sign-in) needs no build: `docker compose up -d` applies it with the image you already have. |
| `docker compose ps` still shows the old port (`0.0.0.0:8000->8000/tcp`) after editing `.env` | The container wasn't recreated, usually because the build failed (row above). Run `docker compose up -d`. A `docker-compose.yml` from before 23 Nov 2026 ignores `.env`: run `git pull` first. |
| `grep -i "setup code"` prints nothing | Right after a start the log is still empty: wait 10 seconds and run it again, or read `sudo cat data/setup_code.txt`. Nothing at all means an account already exists, or `BOOKAPP_AUTH=1` isn't active (`docker exec bookapp env \| grep BOOKAPP`). |
| `git pull`: `Your local changes to the following files would be overwritten by merge: config/glossary.json` | That file holds the glossary edited in the app. To keep your version: `cp config/glossary.json ~/glossary-mine.json && git checkout -- config/glossary.json && git pull && cp ~/glossary-mine.json config/glossary.json`, then `docker compose up -d --build`. |

### 3.2 Ubuntu Server without Docker (Python + systemd)

Ubuntu 24.04 LTS is recommended, because it comes with Python 3.12. Ubuntu 22.04 comes with Python 3.10, so Step 1 adds Python 3.11 there. BookApp runs as its own system user, `bookapp`, from `/opt/BookApp`.

**Step 1. Install the system packages**
```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip ffmpeg libarchive-tools \
  fonts-dejavu-core fonts-dejavu-extra fonts-liberation fontconfig ca-certificates curl
python3 --version
```
* **Python 3.11 or newer:** go on to Step 2.
* **Python 3.10** (Ubuntu 22.04): run `sudo apt install -y python3.11 python3.11-venv`, and write `python3.11` instead of `python3` in Step 3.
* **What the packages are for:**
  * `ffmpeg` makes M4B audiobooks.
  * `libarchive-tools` reads `.cbr` comics.
  * The fonts give PDFs and comic balloons Greek letters and italics.

**Step 2. Create the service account and download BookApp**
```bash
sudo useradd --system --home-dir /opt/BookApp --shell /usr/sbin/nologin bookapp
sudo git clone https://github.com/kotsimp/BookApp.git /opt/BookApp
sudo chown -R bookapp:bookapp /opt/BookApp
```

**Step 3. Create the Python environment and install the dependencies.** This takes 2–5 minutes.
```bash
cd /opt/BookApp
sudo -u bookapp python3 -m venv /opt/BookApp/.venv
sudo -u bookapp /opt/BookApp/.venv/bin/pip install --no-cache-dir --upgrade pip
sudo -u bookapp /opt/BookApp/.venv/bin/pip install --no-cache-dir -r /opt/BookApp/requirements.txt
```

**Step 4. Create and start the service.** The port is set in the `ExecStart` line (`--port 8000`; for example `--port 2000`). Use a port from 1024 up. `BOOKAPP_AUTH=1` turns on sign-in.
```bash
sudo tee /etc/systemd/system/bookapp.service > /dev/null <<'EOF'
[Unit]
Description=BookApp (DocTranslate & AudioBook Generator)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=bookapp
Group=bookapp
WorkingDirectory=/opt/BookApp
Environment=PYTHONUNBUFFERED=1
Environment=BOOKAPP_AUTH=1
ExecStart=/opt/BookApp/.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 5 --log-level info
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now bookapp
systemctl status bookapp --no-pager      # "active (running)"
```

**Step 5. Check that it runs.** Write your port in place of 8000:
```bash
curl -s http://localhost:8000/api/health   # {"status":"ok","message":"DocTranslate is running"}
```

**Step 6. Firewall.** Add the rule only if `ufw` shows `Status: active`:
```bash
sudo ufw status
sudo ufw allow 8000/tcp
```

**Step 7. Read the setup code**, then continue with [3.7 First Sign-In](#37-first-sign-in-every-server-installation):
```bash
sudo journalctl -u bookapp --no-pager | grep -i "setup code"
sudo cat /opt/BookApp/data/setup_code.txt      # the same code
```
The log always says port 8000. If you set another port in `ExecStart`, use that one in the browser.

**Everyday commands**

| Task | Command |
|---|---|
| Watch the log live | `sudo journalctl -u bookapp -f` |
| Restart | `sudo systemctl restart bookapp` |
| Stop / start | `sudo systemctl stop bookapp` / `sudo systemctl start bookapp` |
| Change the port or variables | `sudo systemctl edit --full bookapp`, then `sudo systemctl restart bookapp` (and `sudo ufw allow <new-port>/tcp`) |
| Account tool (here: list users) | `cd /opt/BookApp && sudo -u bookapp .venv/bin/python -m backend.auth list-users` |

**Update to a new version**
```bash
sudo -u bookapp git -C /opt/BookApp pull
sudo -u bookapp /opt/BookApp/.venv/bin/pip install --no-cache-dir -r /opt/BookApp/requirements.txt
sudo systemctl restart bookapp
```

**Back up and restore**
```bash
sudo systemctl stop bookapp
sudo tar czf ~/bookapp-backup-$(date +%F).tar.gz -C /opt/BookApp data config temp
sudo systemctl start bookapp
```
The backup contains your API keys and the password hashes, so keep it private. To restore on a new server:
1. Follow Steps 1–4.
2. Stop the service: `sudo systemctl stop bookapp`.
3. Unpack the backup: `sudo tar xzf ~/bookapp-backup-<date>.tar.gz -C /opt/BookApp`.
4. Give the files back to the service account: `sudo chown -R bookapp:bookapp /opt/BookApp`.
5. Start the service: `sudo systemctl start bookapp`.

**Troubleshooting**

| Message or symptom | What to do |
|---|---|
| `systemctl status` shows `failed` | `sudo journalctl -u bookapp -n 100 --no-pager` shows the reason |
| `ModuleNotFoundError` in the log | Step 3 did not finish: run its last command again, then `sudo systemctl restart bookapp` |
| `address already in use` | Another program uses the port: `sudo ss -ltnp \| grep :8000`. Choose another port (*Change the port* above). |
| `fatal: detected dubious ownership` on `git pull` | Run git as the service account: `sudo -u bookapp git -C /opt/BookApp pull` |
| `git pull` refuses because of `config/glossary.json` | Keep your glossary: `cd /opt/BookApp && sudo -u bookapp cp config/glossary.json /tmp/glossary-mine.json && sudo -u bookapp git checkout -- config/glossary.json && sudo -u bookapp git pull && sudo -u bookapp cp /tmp/glossary-mine.json config/glossary.json && sudo systemctl restart bookapp` |
| M4B export unavailable | `ffmpeg -version` must work; otherwise `sudo apt install -y ffmpeg` and restart |

For HTTPS with Caddy, bind BookApp to the server itself: `--host 127.0.0.1` in `ExecStart`. See [HTTPS for User Accounts](#https-for-user-accounts-caddy-nginx-synology-dsm).

### 3.3 Synology NAS with Docker (Container Manager)

You need DSM 7.2 or newer and a model that supports **Container Manager**: Package Center lists it only for models that do. The image is built on the NAS, so the first build takes about 5–20 minutes.

There are two ways. **Method A** uses only DSM's web pages. **Method B** uses SSH and makes later updates a single command.

#### Method A: Container Manager only (no command line)

**Step 1. Install Container Manager.** In **Package Center**, search for *Container Manager* and click **Install**. It creates the shared folder `docker`.

**Step 2. Download BookApp** on your computer:
1. Open [github.com/kotsimp/BookApp](https://github.com/kotsimp/BookApp).
2. Click the green **Code** button, then **Download ZIP**.

You get the file `BookApp-master.zip`.

**Step 3. Upload and unpack it with File Station**
1. Open the `docker` folder and click **Upload → Upload - Skip**. Choose `BookApp-master.zip`.
2. Right-click the ZIP and choose **Extract → Extract here**.
3. Right-click the new folder `BookApp-master` and choose **Rename**. Name it `bookapp`.
4. Open `bookapp`. Click **Create → Create folder** and make a folder named `data`. Do the same for a folder named `temp`.
5. Delete the ZIP.

You now have `docker/bookapp/docker-compose.yml`, plus the empty folders `docker/bookapp/data` and `docker/bookapp/temp`.

**Step 4. Create the project.** In **Container Manager**, open **Project → Create**:
1. **Project name:** `bookapp`.
2. **Path:** click **Set path** and choose `docker/bookapp`.
3. **Source:** choose **Use existing docker-compose.yml**.
4. In the editor that opens, find these two lines:
   ```yaml
         - "${BOOKAPP_PORT:-8000}:8000"
         - BOOKAPP_AUTH=${BOOKAPP_AUTH:-}
   ```
   Change them to the following:
   ```yaml
         - "8000:8000"
         - BOOKAPP_AUTH=1
   ```
   For port 2000, write `"2000:8000"`. Only the left number is the NAS port; the right one stays 8000.
5. Click **Next**. Leave the *Web Station* web portal option unticked, then click **Next** again.
6. On the summary, tick **Start the project once it is created** and click **Done**. Container Manager builds the image (a log window shows the progress) and starts the container.

**Step 5. Firewall.** Do this only if DSM's firewall is on (**Control Panel → Security → Firewall**):
1. Click **Edit Rules → Create**.
2. Under **Ports**, choose **Custom**. Set protocol **TCP** and port **8000**, or your port.
3. Set **Action** to **Allow**, then click **OK → Apply**.

**Step 6. Read the setup code.** Go to **Container Manager → Container**, double-click `bookapp` and open the **Log** tab. Look for the line `enter the setup code:   XXXX-XXXX`. With File Station, the code is also in `docker/bookapp/data/setup_code.txt`. Then open `http://<nas-ip>:8000/setup` with your own port, and continue with [3.7 First Sign-In](#37-first-sign-in-every-server-installation).

**Update (Method A)**
1. Download the new ZIP. Upload it to `docker` and extract it there, so that `BookApp-master` appears next to `bookapp`.
2. In `bookapp`, delete the folders `backend` and `frontend`.
3. In `BookApp-master`, select `backend`, `frontend`, `Dockerfile` and `requirements.txt`. Use **Action → Copy to** to copy them to `docker/bookapp`, choosing **Overwrite**.
   * **Don't copy** `docker-compose.yml`, `config`, `data` or `temp`. They hold your port setting, API keys, glossary, users and books.
4. Delete `BookApp-master` and the ZIP.
5. In **Container Manager → Project**, select `bookapp` and click **Action → Build**. When the build finishes the project should be running (green). If it isn't, click **Action → Start**.

#### Method B: SSH (updates with one command)

**Step 1. Install the packages.** In **Package Center**, install **Container Manager** (Method A, Step 1) and **Git Server**. Git Server provides the `git` command.

**Step 2. Turn on SSH.** In **Control Panel → Terminal & SNMP**, tick **Enable SSH service** and click **Apply**.

**Step 3. Connect** from your computer with an administrator account of DSM:
```bash
ssh <dsm-admin-user>@<nas-ip>
```

**Step 4. Download BookApp, write the settings and start it.** `/volume1` is the volume of the `docker` shared folder: check it in **Control Panel → Shared Folder**.
```bash
cd /volume1/docker
git clone https://github.com/kotsimp/BookApp.git bookapp
cd bookapp
mkdir -p data temp
cat > .env <<'EOF'
BOOKAPP_PORT=8000
BOOKAPP_AUTH=1
EOF
sudo docker compose up -d --build
```
`sudo` asks for your DSM password. On an older Container Manager that doesn't know `docker compose`, write `sudo docker-compose` instead.

**Step 5. Read the setup code**, then continue with [3.7 First Sign-In](#37-first-sign-in-every-server-installation):
```bash
sudo docker logs bookapp 2>&1 | grep -i "setup code"
```

**Update (Method B)**
```bash
cd /volume1/docker/bookapp
git pull
sudo docker compose up -d --build
sudo docker image prune -f
```
The container appears in **Container Manager → Container** like any other, where you can see its log and stop or start it. The commands of [3.1](#31-ubuntu-server-with-docker) also work, with `sudo` in front. If you don't use SSH otherwise, you can turn it off again after the installation.

**Backup (both methods):** in **Hyper Backup**, add the shared folder `docker/bookapp` (or at least its `data`, `config` and `temp` folders) to a backup task. Schedule it at night, when no translation is running. **HTTPS:** see [HTTPS for User Accounts](#https-for-user-accounts-caddy-nginx-synology-dsm) (DSM reverse proxy).

### 3.4 Synology NAS without Docker (Python + Task Scheduler)

Use this guide when your model has no **Container Manager** (Package Center doesn't list it), or when you don't want Docker. If Container Manager is available, prefer [3.3](#33-synology-nas-with-docker-container-manager): Docker brings the fonts and tools with it, and updates are simpler. Here BookApp runs with a Python from SynoCommunity, as its own DSM user, and a Task Scheduler task starts it at every boot.

**What you need**
* **DSM 7.2 or newer.**
* **A 64-bit processor:** Intel/AMD (`x86_64`) or 64-bit ARM (`aarch64`). Models with a 32-bit ARM processor (`armv7`, many older *j* models) can't run BookApp: its PDF library, PyMuPDF, has no build for them.
* **glibc 2.28 or newer** (DSM's system library), for the same reason. Step 4 checks it.
* About 1.5 GB of free space for Python and the app, plus space for your books.

**Step 1. Turn on SSH, and add SynoCommunity to Package Center**
1. **Control Panel → Terminal & SNMP**: tick **Enable SSH service**, click **Apply**.
2. **Package Center → Settings → General**: set **Trust Level** to **Synology Inc. and trusted publishers**.
3. **Package Center → Settings → Package Sources → Add**: Name `SynoCommunity`, Location `https://packages.synocommunity.com/`, then **OK**.

**Step 2. Install the packages**
1. **Package Center → Community**: install **Python 3.11** (or a newer Python 3 it offers). It is installed under `/var/packages/python3…/target`.
2. **Package Center → All Packages**: install **Git Server** (Synology). It provides the `git` command.

**Step 3. Create the shared folder and the user that runs BookApp**
1. **Control Panel → Shared Folder → Create**: name `bookapp`, on Volume 1. Untick the Recycle Bin if you like; it isn't needed.
2. **Control Panel → User & Group → User → Create**:
   * Name `bookapp`, a long random password (nobody signs in with it).
   * **Groups:** only `users`.
   * **Shared folder permissions:** **Read/Write** on `bookapp`, **No access** on every other folder.
   * **Application permissions:** **Deny** for all applications.

   BookApp then runs with the rights of this user only: it can't touch the rest of the NAS.

**Step 4. Download BookApp and check the NAS.** Connect from your computer with a DSM administrator account (`ssh <dsm-admin-user>@<nas-ip>`); `sudo` asks for your DSM password:
```bash
cd /volume1/bookapp
sudo git clone https://github.com/kotsimp/BookApp.git app
sudo chown -R bookapp:users /volume1/bookapp
PY=$(ls /var/packages/python3*/target/bin/python3.1* | sort -V | tail -1); echo "$PY"
uname -m                                                      # x86_64 or aarch64
"$PY" -c "import platform, sys; print(sys.version.split()[0], platform.libc_ver())"
```
* The last line must show Python **3.11 or newer** and glibc **2.28 or newer**, for example `3.11.13 ('glibc', '2.36')`.
* If `uname -m` shows `armv7l`, or glibc is older than 2.28, stop here: this NAS can't run BookApp without Docker. Run it on another machine (3.1, 3.2, 3.5 or 3.6) and use the NAS only for storage.
* `/volume1` is the volume you chose in Step 3: check it in **Control Panel → Shared Folder**.

**Step 5. Create the Python environment and install the dependencies.** This takes 5–15 minutes on a NAS:
```bash
cd /volume1/bookapp/app
sudo -u bookapp "$PY" -m venv .venv
sudo -u bookapp .venv/bin/python -m pip install --no-cache-dir --upgrade pip
sudo -u bookapp .venv/bin/python -m pip install --no-cache-dir --prefer-binary -r requirements.txt
sudo -u bookapp .venv/bin/python -c "import pymupdf, docx, ebooklib, edge_tts, imageio_ffmpeg; print('OK')"
```
* The last command must print `OK`.
* If the install shows `Building wheel for pymupdf` and then fails with a compiler error (`gcc`, `cc1`), pip found no ready-made PyMuPDF for this NAS: see Step 4.
* FFmpeg (for M4B audiobooks) comes with the `imageio-ffmpeg` package: nothing else to install.

**Step 6. Add the fonts.** PDFs and comic balloons need a font with Greek letters, and DSM has none where BookApp looks for them (`/usr/share/fonts/truetype/dejavu`).
1. On your computer, download [dejavu-fonts-ttf-2.37.zip](https://github.com/dejavu-fonts/dejavu-fonts/releases/download/version_2_37/dejavu-fonts-ttf-2.37.zip) and unpack it.
2. In **File Station**, open the shared folder `bookapp`, create a folder `fonts`, and upload into it every `.ttf` file of the unpacked `ttf` folder.

The start script (Step 7) copies them into place at every boot, because a DSM update may empty system folders.

**Step 7. Write the three scripts.** `run-bookapp.sh` keeps BookApp running as the user `bookapp` and starts it again 5 seconds after it stops; `start-bookapp.sh` (run as root at boot) puts the fonts in place and starts it; `stop-bookapp.sh` stops it.
```bash
sudo tee /volume1/bookapp/run-bookapp.sh > /dev/null <<'EOF'
#!/bin/sh
# Keeps BookApp running as the user 'bookapp': started again 5 seconds after it stops, unless STOP exists
BASE=/volume1/bookapp
PORT=8000
export BOOKAPP_AUTH=1 PYTHONUNBUFFERED=1
cd "$BASE/app" || exit 1
while [ ! -f "$BASE/STOP" ]; do
  .venv/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port "$PORT" --timeout-graceful-shutdown 5 --log-level info
  sleep 5
done
EOF
sudo tee /volume1/bookapp/start-bookapp.sh > /dev/null <<'EOF'
#!/bin/sh
# Run as root (Task Scheduler at boot, or by hand with sudo)
BASE=/volume1/bookapp
if pgrep -f "uvicorn backend.main:app" > /dev/null; then echo "BookApp is already running"; exit 0; fi
# Fonts with Greek letters, where BookApp looks for them (a DSM update may empty this folder)
mkdir -p /usr/share/fonts/truetype/dejavu
cp -f "$BASE"/fonts/*.ttf /usr/share/fonts/truetype/dejavu/ 2>/dev/null
# The previous log is kept as bookapp.log.1
[ -f "$BASE/bookapp.log" ] && mv -f "$BASE/bookapp.log" "$BASE/bookapp.log.1"
rm -f "$BASE/STOP"
sudo -u bookapp sh "$BASE/run-bookapp.sh" >> "$BASE/bookapp.log" 2>&1 &
EOF
sudo tee /volume1/bookapp/stop-bookapp.sh > /dev/null <<'EOF'
#!/bin/sh
touch /volume1/bookapp/STOP
pkill -f "uvicorn backend.main:app"
EOF
sudo chmod 755 /volume1/bookapp/*.sh
```
* **Port:** change `PORT=8000` in `run-bookapp.sh`, for example `PORT=2000`. Don't use 80, 443, 5000 or 5001: DSM uses them.
* **Sign-in:** `BOOKAPP_AUTH=1` (in `run-bookapp.sh`) turns on user accounts. For one person on a trusted home network you may delete `BOOKAPP_AUTH=1 ` from that line.

**Step 8. Start it at every boot (Task Scheduler)**
1. **Control Panel → Task Scheduler → Create → Triggered Task → User-defined script.**
2. **General** tab: Task `BookApp`, User **root**, Event **Boot-up**, **Enabled** ticked.
3. **Task Settings** tab, **Run command**: `sh /volume1/bookapp/start-bookapp.sh`
4. Click **OK**. Then select the task and click **Run** to start BookApp now, without rebooting.

**Step 9. Check that it runs.** Write your port in place of 8000:
```bash
sleep 20; curl -s http://localhost:8000/api/health   # {"status":"ok","message":"DocTranslate is running"}
tail -n 20 /volume1/bookapp/bookapp.log
```

**Step 10. Firewall.** Do this only if DSM's firewall is on (**Control Panel → Security → Firewall**): **Edit Rules → Create**, **Ports → Custom**, protocol **TCP**, port **8000** (or yours), **Action: Allow**, then **OK → Apply**.

**Step 11. Read the setup code**, then continue with [3.7 First Sign-In](#37-first-sign-in-every-server-installation):
```bash
grep -i "setup code" /volume1/bookapp/bookapp.log
sudo cat /volume1/bookapp/app/data/setup_code.txt      # the same code
```
The log always says port 8000; use your own port in the browser: `http://<nas-ip>:<port>/setup`.

**Everyday commands** (over SSH)

| Task | Command |
|---|---|
| Watch the log live (Ctrl+C stops watching, not the app) | `tail -f /volume1/bookapp/bookapp.log` |
| Stop | `sudo sh /volume1/bookapp/stop-bookapp.sh` |
| Start | `sudo sh /volume1/bookapp/start-bookapp.sh`, or **Task Scheduler → BookApp → Run** |
| Restart (`run-bookapp.sh` starts it again within 5 seconds) | `sudo pkill -f "uvicorn backend.main:app"` |
| Change the port or sign-in | edit `run-bookapp.sh` (`sudo vi /volume1/bookapp/run-bookapp.sh`), then restart |
| Account tool (here: list users) | `cd /volume1/bookapp/app && sudo -u bookapp .venv/bin/python -m backend.auth list-users` |

**Update to a new version**
```bash
cd /volume1/bookapp/app
sudo -u bookapp git pull
sudo -u bookapp .venv/bin/python -m pip install --no-cache-dir --prefer-binary -r requirements.txt
sudo pkill -f "uvicorn backend.main:app"     # started again within 5 seconds, with the new version
```

**Back up and restore**
* **Hyper Backup:** add the shared folder `bookapp` to a backup task, scheduled at night when no translation runs. It holds everything: `app/data` (jobs, users), `app/config` (settings, API keys, Glossary), `app/temp` (books and results), the fonts and the scripts.
* **Moving to another NAS:** follow Steps 1–8 there, stop BookApp (`stop-bookapp.sh`), copy the folders `app/data`, `app/config` and `app/temp` over the new ones, run `sudo chown -R bookapp:users /volume1/bookapp`, and start it again.
* The in-app **💾 Αντίγραφο ασφαλείας** (Session History) also moves each user's books, without the API keys or accounts.

**Uninstall:** delete the Task Scheduler task, run `stop-bookapp.sh`, then delete the shared folder `bookapp` and the user `bookapp`. That deletes every book, user and setting: back up first.

**Troubleshooting**

| Message or symptom | What to do |
|---|---|
| `Building wheel for pymupdf` … `error: command 'gcc' failed` | This NAS has no ready-made PyMuPDF (32-bit ARM, or glibc older than 2.28; Step 4). Run BookApp elsewhere, or use Docker if Container Manager is available. |
| `sudo: unknown user: bookapp` | Create the DSM user (Step 3). |
| `Permission denied` in `bookapp.log` | The files must belong to the user: `sudo chown -R bookapp:users /volume1/bookapp`, then restart. |
| `ls: /var/packages/python3*…: No such file or directory` | Python from SynoCommunity isn't installed (Step 2). |
| Greek letters appear as boxes in PDFs or comic balloons | The fonts are missing: check `ls /usr/share/fonts/truetype/dejavu`; repeat Step 6, then stop and start. |
| `.cbr` uploads fail with a 7-Zip / bsdtar message | DSM normally includes 7-Zip (`which 7z`). If it doesn't, convert CBR files to CBZ before uploading; CBZ, PDF and EPUB need no tool. |
| `address already in use` in the log | Another program uses the port: `sudo netstat -tlnp \| grep :8000`. Choose another port in `run-bookapp.sh`. |
| The log repeats the same error every 5 seconds | `run-bookapp.sh` keeps restarting a BookApp that can't start: read the first error in `bookapp.log`, fix it, then restart. To pause the restarts meanwhile: `sudo sh /volume1/bookapp/stop-bookapp.sh`. |
| Nothing after a reboot | **Task Scheduler**: the task must be **Enabled**, user **root**, event **Boot-up**. Its **Action → View Result** shows errors of the script. |

### 3.5 Windows with Docker (Docker Desktop)

BookApp runs in the same container as on a Linux server, on Docker Desktop. Docker brings Python, FFmpeg, the fonts and the comic tools: nothing else is installed on Windows. Docker Desktop is a program that starts when you sign in to Windows, so BookApp runs while someone is signed in. For a Windows machine that must serve BookApp with nobody signed in, use [3.6](#36-windows-without-docker-python), Way B (a Windows service).

**What you need**
* Windows 10 22H2 or Windows 11, 64-bit, and an administrator account for the installation.
* Virtualization switched on in the computer's firmware: **Task Manager → Performance → CPU** must show **Virtualization: Enabled**. If it says *Disabled*, turn on *Intel VT-x* / *AMD-V* (*SVM*) in the BIOS/UEFI settings.
* 8 GB of RAM or more, and about 10 GB of free disk space for Docker and the image.
* **Licence:** Docker Desktop is free for personal use, education and small businesses (fewer than 250 employees and less than USD 10 million a year). Larger organisations need a paid Docker subscription.

**Step 1. Install WSL 2** (the Linux layer Docker Desktop uses). Open **PowerShell as Administrator** (right-click Start → *Terminal (Admin)*):
```powershell
wsl --install
```
Restart Windows when it asks. If WSL is already there, `wsl --status` shows `Default Version: 2`; then run `wsl --update` and go on.

**Step 2. Install Docker Desktop and Git**
```powershell
winget install -e --id Docker.DockerDesktop
winget install -e --id Git.Git
```
(Without `winget`: download Docker Desktop from [docker.com](https://www.docker.com/products/docker-desktop/) and Git from [git-scm.com](https://git-scm.com/download/win), and install them with the default options.)

Start **Docker Desktop** from the Start menu and accept its terms; you can skip signing in to a Docker account. In **Settings (⚙️) → General**, tick:
* **Use the WSL 2 based engine**
* **Start Docker Desktop when you sign in to your computer** (BookApp then starts again after a restart)

Then click **Apply & restart**. Close PowerShell and open a new one (not as Administrator), so that it finds the new commands, and check:
```powershell
docker version            # shows a "Client" and a "Server" part
docker compose version    # Docker Compose version v2.x
git --version
```

**Step 3. Download BookApp** into `C:\BookApp`:
```powershell
git clone https://github.com/kotsimp/BookApp.git C:\BookApp
cd C:\BookApp
```

**Step 4. Write the settings** in `C:\BookApp\.env`. Docker Compose reads it automatically, and git ignores it, so updates never overwrite it:
```powershell
@"
BOOKAPP_PORT=8000
BOOKAPP_AUTH=1
"@ | Set-Content -Encoding ascii .env
Get-Content .env
```
* `BOOKAPP_AUTH=1` turns on sign-in with user accounts: keep it if other people or devices on your network will use BookApp.
* **Only this computer:** write `BOOKAPP_PORT=127.0.0.1:8000`. BookApp then answers only at `http://localhost:8000`, and the sign-in may be left out (delete the `BOOKAPP_AUTH=1` line). E-readers on the network can't reach it then.
* **Another port**, for example 2000: `BOOKAPP_PORT=2000`.
* To edit the file later: `notepad C:\BookApp\.env`, then apply it with `docker compose up -d`.

**Step 5. Build and start**
```powershell
docker compose up -d --build
```
The first build downloads Python, FFmpeg and the fonts and takes about 3–10 minutes. Later starts take seconds. The container starts again by itself whenever Docker Desktop starts (`restart: unless-stopped`).

**Step 6. Check that it runs**
```powershell
docker compose ps                                     # STATUS "Up … (healthy)" after about 30 seconds
Invoke-RestMethod http://localhost:8000/api/health    # status ok, message "DocTranslate is running"
```
Open `http://localhost:8000` in your browser.

**Step 7. Let other devices in** (skip this with `BOOKAPP_PORT=127.0.0.1:…`)
1. Find this computer's address: `ipconfig`, the **IPv4 Address** of your Wi-Fi or Ethernet adapter, for example `192.168.1.20`. Others open `http://192.168.1.20:8000`.
2. Your network must be a **Private** network: **Settings → Network & internet → Wi-Fi/Ethernet → your network → Private network**.
3. Allow the port in Windows Firewall, in **PowerShell as Administrator**:
   ```powershell
   New-NetFirewallRule -DisplayName "BookApp" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
   ```
4. Stop Windows from sleeping while BookApp should be reachable: **Settings → System → Power → Screen and sleep → When plugged in, put my device to sleep after: Never**.

**Step 8. Read the setup code** for the first administrator (with `BOOKAPP_AUTH=1`):
```powershell
Get-Content C:\BookApp\data\setup_code.txt
```
It looks like `7K3F-9QXM`. Open `http://localhost:8000/setup` (with your port) and continue with [3.7 First Sign-In](#37-first-sign-in-every-server-installation). The container's log shows it too: **Docker Desktop → Containers → bookapp → Logs**.

**Everyday commands** (in PowerShell, in `C:\BookApp`)

| Task | Command |
|---|---|
| Watch the log live (Ctrl+C stops watching, not the app) | `docker logs -f bookapp` |
| Restart | `docker compose restart` |
| Stop / start | `docker compose stop` / `docker compose start` (or the buttons in **Docker Desktop → Containers**) |
| Apply a changed `.env` | `docker compose up -d` |
| Account tool (here: list users) | `docker exec -it bookapp python -m backend.auth list-users` |

**Update to a new version**
```powershell
cd C:\BookApp
git pull
docker compose up -d --build
docker image prune -f
```
Users, books, settings and API keys are kept.

**Back up and restore**
```powershell
cd C:\BookApp
docker compose stop
tar -czf "$HOME\bookapp-backup-$(Get-Date -Format yyyy-MM-dd).tgz" data config temp .env
docker compose start
```
* The file holds your API keys and the password hashes: keep it private.
* **Restore** (on this or another computer): follow Steps 1–3, then `tar -xzf "<path to the .tgz>" -C C:\BookApp` and `docker compose up -d --build`.
* The in-app **💾 Αντίγραφο ασφαλείας** (Session History) moves each user's books between servers too.

**Uninstall**
```powershell
cd C:\BookApp
docker compose down
docker image rm bookapp:latest
cd \
Remove-Item -Recurse -Force C:\BookApp     # deletes every book, user and setting: back up first
```
Then remove the firewall rule (`Remove-NetFirewallRule -DisplayName "BookApp"`, as Administrator), and Docker Desktop in **Settings → Apps** if nothing else needs it.

**Troubleshooting**

| Message or symptom | What to do |
|---|---|
| `Virtualization support not detected` or `WSL 2 installation is incomplete` | Turn on virtualization in the BIOS/UEFI (*What you need*), then `wsl --update` as Administrator, and restart Windows. |
| `error during connect … The system cannot find the file specified` | Docker Desktop isn't running: start it and wait until it says *Engine running*. |
| `docker` is not recognized | Open a new PowerShell after the installation, or sign out and in again. |
| `Bind for 0.0.0.0:8000 failed: port is already allocated` | Another program uses the port: `netstat -ano \| findstr :8000` shows its process number (last column). Choose another `BOOKAPP_PORT` in `.env`, then `docker compose up -d`. |
| The page opens on this computer but not on a phone or e-reader | Step 7: a Private network, the firewall rule, the right IPv4 address. A `BOOKAPP_PORT=127.0.0.1:…` setting answers this computer only. |
| BookApp is unreachable after a restart until someone signs in | Docker Desktop starts at sign-in. For an always-on machine use [3.6](#36-windows-without-docker-python), Way B. |
| `failed to solve: DeadlineExceeded … python:3.11-slim` | Docker Hub didn't answer in time; the old container keeps running. Run the command again later. |
| Building or using BookApp is slow | Docker reads `C:\BookApp` through WSL's file sharing, which is slower than a Linux disk; translation speed itself depends on Gemini, not on this. |

### 3.6 Windows without Docker (Python)

BookApp runs with Python, straight on Windows. Steps 1–4 install it; then choose how it runs:
* **Way A, one person on this computer:** you start it when you need it, and it answers only on this computer (`http://localhost:8000`).
* **Way B, always on, for the network:** a Windows service that starts with Windows, even when nobody is signed in, and that other computers, phones and e-readers reach (the e-reader catalogue and KOReader sync need this).

**What you need:** Windows 10 or 11, 64-bit, an administrator account for the installation, and about 1.5 GB of free space plus room for your books. Windows' own fonts are used for PDFs and comics, FFmpeg comes with BookApp's Python packages, and Windows' built-in `tar` reads `.cbr` comics: nothing else to install.

**Step 1. Install Python and Git.** In **PowerShell as Administrator** (right-click Start → *Terminal (Admin)*):
```powershell
winget install -e --id Python.Python.3.12 --scope machine
winget install -e --id Git.Git
```
Python 3.11 to 3.15 all work; 3.12 is a safe choice. `--scope machine` installs it for every account (in `C:\Program Files\Python312`), which the Windows service of Way B needs.

Without `winget`: download Python from [python.org/downloads/windows](https://www.python.org/downloads/windows/). In the installer tick **Add python.exe to PATH**, choose **Customize installation**, and on the second page tick **Install Python for all users**. Download Git from [git-scm.com](https://git-scm.com/download/win) and install it with the default options.

Close PowerShell and open a new one (not as Administrator), then check:
```powershell
py -3.12 --version     # Python 3.12.x
git --version
```

**Step 2. Download BookApp** into `C:\BookApp`:
```powershell
git clone https://github.com/kotsimp/BookApp.git C:\BookApp
cd C:\BookApp
```

**Step 3. Create the Python environment and install the dependencies.** This takes 2–5 minutes:
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "import pymupdf, docx, ebooklib, edge_tts, imageio_ffmpeg; print('OK')"
```
The last command must print `OK`. The commands call the environment's own `python.exe`, so there is no need to "activate" it (activating can be blocked by PowerShell's script policy).

**Step 4. Optional: 7-Zip** reads every kind of `.cbr` comic, including some that Windows' `tar` refuses: `winget install -e --id 7zip.7zip`. BookApp finds it by itself.

#### Way A: one person on this computer

**Step 5A. Start it:** double-click `C:\BookApp\start_bookapp.bat`. A window opens with the log, and the browser opens `http://127.0.0.1:8000`. Keep the window open while you use BookApp; closing it stops BookApp. For a shortcut, right-click `start_bookapp.bat` → **Show more options → Send to → Desktop (create shortcut)**.

* BookApp answers only on this computer, and nobody needs to sign in.
* `python run.py` (in `C:\BookApp`) works too: it also creates the environment and installs the dependencies if they are missing, and it restarts BookApp whenever a code file changes (for development).

**Update (Way A):** close the BookApp window, then:
```powershell
cd C:\BookApp
git pull
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```
and start it again.

#### Way B: always on, for the network (a Windows service)

**Step 5B. Install NSSM**, the service helper: download `nssm-2.24.zip` from [nssm.cc/download](https://nssm.cc/download), unpack it, and copy `nssm-2.24\win64\nssm.exe` to `C:\BookApp\nssm.exe`.

**Step 6B. Create the service.** In **PowerShell as Administrator**:
```powershell
cd C:\BookApp
.\nssm.exe install BookApp "C:\BookApp\.venv\Scripts\python.exe"
.\nssm.exe set BookApp AppParameters "-m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 5 --log-level info"
.\nssm.exe set BookApp AppDirectory C:\BookApp
.\nssm.exe set BookApp AppEnvironmentExtra BOOKAPP_AUTH=1 PYTHONUNBUFFERED=1
.\nssm.exe set BookApp AppStdout C:\BookApp\bookapp.log
.\nssm.exe set BookApp AppStderr C:\BookApp\bookapp.log
.\nssm.exe set BookApp AppRotateFiles 1
.\nssm.exe set BookApp AppRotateOnline 1
.\nssm.exe set BookApp AppRotateBytes 10485760
.\nssm.exe set BookApp Start SERVICE_AUTO_START
.\nssm.exe start BookApp
```
* **Port:** `--port 8000` in the `AppParameters` line, for example `--port 2000`.
* **Sign-in:** `BOOKAPP_AUTH=1` turns on user accounts. Keep it: other people and devices can reach the service.
* NSSM restarts BookApp if it stops, and Windows starts the service at boot. It runs as the *Local System* account.

**Step 7B. Check that it runs**
```powershell
Get-Service BookApp                                   # Status: Running
Invoke-RestMethod http://localhost:8000/api/health    # status ok, message "DocTranslate is running"
```

**Step 8B. Let other devices in**
1. Find this computer's address: `ipconfig`, the **IPv4 Address** of your Wi-Fi or Ethernet adapter, for example `192.168.1.20`. Others open `http://192.168.1.20:8000`.
2. Your network must be a **Private** network: **Settings → Network & internet → Wi-Fi/Ethernet → your network → Private network**.
3. Allow the port in Windows Firewall, in **PowerShell as Administrator**:
   ```powershell
   New-NetFirewallRule -DisplayName "BookApp" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
   ```
4. Stop Windows from sleeping: **Settings → System → Power → Screen and sleep → When plugged in, put my device to sleep after: Never**.

**Step 9B. Read the setup code**, then continue with [3.7 First Sign-In](#37-first-sign-in-every-server-installation):
```powershell
Get-Content C:\BookApp\data\setup_code.txt
```

**Everyday commands (Way B)** — in PowerShell as Administrator, in `C:\BookApp`

| Task | Command |
|---|---|
| Watch the log live (Ctrl+C stops watching, not the app) | `Get-Content C:\BookApp\bookapp.log -Tail 50 -Wait` |
| Restart | `.\nssm.exe restart BookApp` |
| Stop / start | `.\nssm.exe stop BookApp` / `.\nssm.exe start BookApp` (or **Services** → *BookApp*) |
| Change the port or sign-in | `.\nssm.exe edit BookApp` (a window with every setting), then restart; for a new port, also a firewall rule for it |
| Account tool (here: list users) | `.\.venv\Scripts\python.exe -m backend.auth list-users` |

**Update (Way B)**
```powershell
cd C:\BookApp
.\nssm.exe stop BookApp
git pull
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\nssm.exe start BookApp
```

#### Both ways

**Back up and restore.** Stop BookApp (Way A: close its window; Way B: `.\nssm.exe stop BookApp`), then:
```powershell
cd C:\BookApp
tar -czf "$HOME\bookapp-backup-$(Get-Date -Format yyyy-MM-dd).tgz" data config temp
```
and start it again. The file holds your API keys and the password hashes: keep it private. To restore: follow Steps 1–3 (and 5B–6B for Way B), stop BookApp, run `tar -xzf "<path to the .tgz>" -C C:\BookApp`, and start it. The in-app **💾 Αντίγραφο ασφαλείας** moves each user's books between servers too.

**Uninstall:** Way B first: `.\nssm.exe stop BookApp`, `.\nssm.exe remove BookApp confirm`, and `Remove-NetFirewallRule -DisplayName "BookApp"` (as Administrator). Then delete `C:\BookApp`: that deletes every book, user and setting, so back up first. Python and Git can be removed in **Settings → Apps**.

**Troubleshooting**

| Message or symptom | What to do |
|---|---|
| `py` or `git` is not recognized | Open a new PowerShell after the installation. Without the `py` launcher, use the full path, e.g. `"C:\Program Files\Python312\python.exe" -m venv .venv`. |
| `running scripts is disabled on this system` | You tried to activate the environment (`Activate.ps1`). It isn't needed: call `.\.venv\Scripts\python.exe` as in the steps. |
| pip stops with `Microsoft Visual C++ 14.0 or greater is required` | Your Python is newer than the ready-made packages: use Python 3.12 (Step 1), delete `.venv`, and repeat Step 3. |
| `[ERROR] Virtual environment not found in .venv` from `start_bookapp.bat` | Step 3 wasn't done in `C:\BookApp`. |
| `error while attempting to bind on address … 8000` | Another program, or the other Way, uses the port: `netstat -ano \| findstr :8000` (the last column is the process number). Stop it, or choose another port. |
| The service shows `Paused` or keeps restarting | `C:\BookApp\bookapp.log` shows the reason, often a missing dependency (repeat Step 3). |
| The page opens on this computer but not on a phone or e-reader | Way A answers only on this computer: use Way B. With Way B: a Private network, the firewall rule, the right IPv4 address (Step 8B). |
| `.cbr` upload: *needs 7-Zip or bsdtar* | Install 7-Zip (Step 4). |

**On a Mac:** the same steps work in Terminal with `brew install python@3.12 git`, `python3.12 -m venv .venv` and `.venv/bin/python -m pip install -r requirements.txt`. Start it with `.venv/bin/python run.py` (it answers on this Mac only). macOS includes `bsdtar`, and its fonts are found in `/System/Library/Fonts/Supplemental`.

### 3.7 First Sign-In (every server installation)

1. **Create the first administrator.** Open `http://<server-ip>:<port>/setup` and enter the setup code from the guide's last step. Choose a username and a password:
   * the username uses 2–32 Latin letters, digits, `.`, `_` or `-`;
   * the password has at least 10 characters.

   You are now the first administrator. The setup code stops working.
2. **Add your Gemini key.** Click **🔑 Μηχανή AI & κλειδιά API** (*AI engine & API keys*) in the top menu and paste up to 8 keys, then save. These keys are your own: every user, you included, adds their own keys the same way, only that user sees them and only that user's jobs use them. Keys entered before user accounts were switched on become the first administrator's own keys. Without a key, a user's jobs use the free translation engines.
3. **Create the other accounts.** Click **👥 Χρήστες** and create an account for each person. Leave the password empty to get a temporary one, which is shown once: give it to that person. Everyone chooses their own password at the first sign-in. **⭐ Κάνε διαχειριστή** gives someone the same rights as you.
4. **Share the address.** Give everyone the address `http://<server-ip>:<port>`.

* **Forgotten administrator password:** use the account tool's `reset-password` command on the server (see [User Accounts & Administrators](#user-accounts--administrators-sign-in)).
* **Plain `http://`:** passwords cross the network unencrypted. That is fine on a trusted local network. If the app can be reached from the internet, put [HTTPS](#https-for-user-accounts-caddy-nginx-synology-dsm) in front of it.

---

## 4. Production Deployment

For continuous 24/7 background operation on servers, run the application as a managed service.

### Option A: Windows Service (via NSSM)
The complete procedure is in [3.6 Windows without Docker](#36-windows-without-docker-python), Way B: the NSSM service with its log and restarts, the firewall, updates, backups and troubleshooting.

### Option B: Linux Systemd Service
The complete procedure is in [3.2 Ubuntu Server without Docker](#32-ubuntu-server-without-docker-python--systemd). It covers the service account, the unit file, the firewall, updates, backups and troubleshooting. On other distributions, use the same unit file with that distribution's package names. On a Synology without Docker, a Task Scheduler boot task keeps BookApp running instead: [3.4 Synology NAS without Docker](#34-synology-nas-without-docker-python--task-scheduler).

### Option C: Docker & Docker Compose
The project includes a production-ready **`Dockerfile`** and **`docker-compose.yml`** bundling FFmpeg, Unicode fonts, and persistent volumes. Step-by-step procedures: [3.1 Ubuntu Server with Docker](#31-ubuntu-server-with-docker), [3.3 Synology NAS](#33-synology-nas-with-docker-container-manager) and [3.5 Windows with Docker](#35-windows-with-docker-docker-desktop).

**Server settings go in `.env`** next to `docker-compose.yml`. Docker Compose reads the file automatically, and git ignores it, so `git pull` never conflicts with it. Container Manager on Synology (Method A) takes the values written directly in `docker-compose.yml` instead.

| Variable | Default | Meaning |
|---|---|---|
| `BOOKAPP_PORT` | `8000` | Port in the browser address (`http://<server-ip>:<port>`); inside the container it is always 8000 |
| `BOOKAPP_AUTH` | off | `1` = sign-in required, administrators create the users |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | `*` only behind a reverse proxy (see [HTTPS](#https-for-user-accounts-caddy-nginx-synology-dsm)) |
| `BOOKAPP_COOKIE_SECURE` | off | `1` = sign-in cookie only over HTTPS |
| `BOOKAPP_VOICE_CHECK` | on | `0` = no daily check of Microsoft's voices (see [Microsoft Voices](#microsoft-voices-daily-check--updating-edge-tts)) |
| `BOOKAPP_CATALOG_CHECK` | on | `0` = no daily check for new and dropped Gemini models and Microsoft voices (see [Kept Up to Date](#gemini-models--microsoft-voices-kept-up-to-date)) |

After changing `.env`, run `docker compose up -d`. The server's IP address is not configured anywhere: the container answers on every address of the host.

* **Your API keys are not in the image:** `.dockerignore` excludes `config/settings.json`, `config/*.tmp`, `config/*.corrupt` and `.env` files; docker-compose mounts `./config` at run time. Images built before 23 Nov 2026 contain `config/settings.json`: remove them (`docker image rm bookapp:latest`), rebuild, and replace the keys if such an image was ever pushed or shared.
* The image installs `libarchive-tools` (bsdtar reads `.cbr` uploads), FFmpeg and the DejaVu and Liberation fonts. `.cbr` exports need no tool: BookApp writes the RAR archive itself.

### Nginx Reverse Proxy Configuration with SSE
Because the application uses **Server-Sent Events (SSE)** for live progress streaming, proxy buffering **must** be disabled in Nginx:

```nginx
server {
    listen 80;
    server_name bookapp.internal.domain;

    client_max_body_size 250M;  # Allow large PDF, EPUB, and Graphic Novel uploads

    # Restoring a backup sends the whole ZIP in one request: allow its size, and pass it on as it arrives
    location = /api/backup/restore {
        client_max_body_size 50G;
        proxy_request_buffering off;
        proxy_read_timeout 3600s;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;

        # Server-Sent Events (SSE) configuration
        proxy_set_header Connection '';
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 86400s;

        # Standard proxy headers
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### User Accounts & Administrators (sign-in)

Off by default. With `BOOKAPP_AUTH=1` everyone signs in with a username and password.

**Roles**

| | User | Administrator |
|---|---|---|
| Translate, audiobooks, Book Insights | ✅ | ✅ |
| Session History, downloads, batch queue | own jobs only | all jobs (filter: mine / all users / one user) |
| Own password, sign out | ✅ | ✅ |
| Own Gemini API keys (only they see and use them) | ✅ | ✅ |
| Shared settings, device pairing, storage clean-up | — | ✅ |
| Create users, reset passwords, disable, delete, sign out everywhere | — | ✅ |
| Make another user an administrator (same rights) or remove the rights | — | ✅ |
| Gemini usage today per user | own (👤 menu) | everyone (👥 Χρήστες) |

**Gemini API keys are per user.** Every user, administrators too, adds, sees and uses only their own keys (up to 8) under **🔑 Μηχανή AI & κλειδιά API**; nobody sees another user's keys, not even masked, and an administrator cannot see or change them either. A user's jobs use only that user's keys: translations, audiobooks, AI Polish, Book Insights, and in the batch queue the documents that user queued. A user without keys gets the free translation engines. The daily limit is therefore per user as well: when one user's keys are used up, only that user's jobs and queued documents wait (they continue by themselves when the limit renews, or at once when that user saves new keys), and the queue goes on with everyone else's documents. *Gemini usage today* counts each user's own keys. Keys are stored in `data/auth.db` and deleted with the account; they are never part of a backup. On the first start with accounts on, the keys of the shared pool in `config/settings.json` (entered while accounts were off) move to the first administrator's own keys and leave `config/settings.json` (an audit entry `gemini_keys_moved` records it); if you later switch accounts off, enter the keys again in 🔑. `GEMINI_API_KEY` from the environment is not used with accounts on. Another user's job is answered with "not found" everywhere (status, downloads, progress, editor, insights, queue, AI Polish), so job ids reveal nothing. The batch queue processes everyone's documents one at a time; each user sees and clears only their own items, and *Start* applies a user's settings only to that user's documents (*Pause* and *Auto-start* act on the whole shared queue). The glossary is shared by all users.

**The first administrator** (no account exists yet). Use either way:

1. **Setup code (browser).** On the first start with accounts on, the server writes a one-time code to its log and to `data/setup_code.txt` (owner-only permissions on Linux):
   ```text
   BookApp FIRST-TIME SETUP: no user account exists yet.
   Open  http://<this-server>:8000/setup  (or https://<your-domain>/setup) in a browser
   and enter the setup code:   7K3F-9QXM
   ```
   Read it on the server, then open `/setup` on any computer, enter the code and choose a username and password. Until then every page leads to `/setup`, and nobody can become administrator without the code. The code survives restarts and is deleted as soon as the first administrator exists. Ten wrong codes pause setup for 15 minutes.

   | Installation | Where to read the code |
   |---|---|
   | Ubuntu, systemd | `sudo journalctl -u bookapp \| grep -i "setup code"` or `sudo cat /opt/BookApp/data/setup_code.txt` |
   | Docker | `docker logs bookapp 2>&1 \| grep -i "setup code"` or `sudo cat data/setup_code.txt` next to `docker-compose.yml` |
   | Synology (Container Manager) | **Container → bookapp → Log**, or with File Station the file `setup_code.txt` in the folder mapped to `/app/data` (for example `/docker/bookapp/data/`) |

2. **Command line (SSH).** Run in the BookApp folder with its Python environment; it works while the server runs:
   ```bash
   cd /opt/BookApp && sudo -u bookapp .venv/bin/python -m backend.auth create-admin kostas   # asks for the password twice
   docker exec -it bookapp python -m backend.auth create-admin kostas           # Docker (on Synology: sudo docker exec …)
   ```

**Account tool** (`python -m backend.auth <command>`; prefix `docker exec -it bookapp` for Docker):

| Command | What it does |
|---|---|
| `create-admin NAME` / `create-user NAME` | Creates an account (asks for the password; `--password-stdin` for scripts) |
| `reset-password NAME` | Sets a new password and signs that user out everywhere. **Recovery** when the only administrator forgot the password: access to the server is the key |
| `make-admin NAME` | Gives administrator rights and re-enables the account |
| `list-users` | Lists accounts, roles, last sign-in |
| `setup-code` | Shows the setup code while no account exists |

**Administrators in the app:** the **👥 Χρήστες** button opens user management:
* **Create:** username (2–32 Latin letters, digits, `.` `_` `-`) and role; leave the password empty to get a generated temporary one (shown once). Every new user must choose an own password at the first sign-in.
* **⭐ Κάνε διαχειριστή / ⬇️ Αφαίρεση δικαιωμάτων:** a promoted user has exactly the administrators' rights.
* **🔑 Επαναφορά κωδικού:** new temporary password; the user is signed out everywhere. Never your own: your row offers **🔑 Αλλαγή κωδικού** (👤 My account, with the current password), and `POST /api/auth/users/{own id}/reset-password` answers 409 `own_password` (before, an administrator who pressed it on their own row was signed out at once, the temporary password gone with the page, and the next sign-in said "wrong password"; the way back is `reset-password` on the server). Your own **🚪 Αποσύνδεση από τις άλλες συσκευές** keeps the session you pressed it from (`sign_out_everywhere(keep_session_token=)`).
* **⏸️ Απενεργοποίηση:** blocks sign-in and ends all sessions at once; **✅ Ενεργοποίηση** undoes it.
* **🚪 Αποσύνδεση παντού** and **🗑️ Διαγραφή**. Deleting asks what happens to the user's jobs: transferred to you, or deleted with their files.
* **Safeguards:** the last active administrator cannot be demoted, disabled or deleted, and you cannot disable or delete your own account. All these actions are recorded in **📜 Ιστορικό ενεργειών διαχείρισης** (last 2,000 entries).

**Sessions:** *Να παραμείνω συνδεδεμένος/η* (ticked by default) keeps a user signed in for **60 days, renewed on every visit**: someone who uses the app regularly is not signed out until they sign out. Unticked, the session ends with the browser (at most 12 idle hours). Changing a password signs out the user's other sessions. **Lockout:** 5 wrong passwords lock that username for 15 minutes; 20 from one address lock that address.

**Security details:** passwords are stored only as salted scrypt hashes (Python standard library, no extra packages) in `data/auth.db`, next to every user's own Gemini keys (table `user_api_keys`; keep the file private); session tokens are random, sent in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` over HTTPS) and stored only as SHA-256 hashes. Minimum password length 10 (no forced periodic changes). Existing jobs from before accounts were switched on belong to the administrators. Back up `data/auth.db` together with `data/bookapp.db`.

**Endpoints:** `GET /login`, `GET /setup`, `GET /api/auth/status`, `POST /api/auth/setup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `POST /api/auth/change-password`; administrators: `GET|POST /api/auth/users`, `POST /api/auth/users/{id}/role|disabled|reset-password|sign-out`, `DELETE /api/auth/users/{id}?jobs=transfer|delete`, `GET /api/auth/audit`. `GET /api/jobs` and `DELETE /api/jobs` take `scope=mine|all|<user id>` (administrators); for users they always mean their own jobs.

### HTTPS for User Accounts (Caddy, nginx, Synology DSM)

Passwords must not travel over plain `http://` outside your own home network. Put BookApp behind a reverse proxy with a free Let's Encrypt certificate, and let only the proxy reach port 8000.

* **Caddy (Ubuntu, simplest; obtains and renews the certificate itself):** `/etc/caddy/Caddyfile`
  ```text
  books.example.com {
      request_body {
          max_size 250MB
      }
      reverse_proxy 127.0.0.1:8000 {
          flush_interval -1
      }
  }
  ```
  Then bind BookApp to the local address only: `--host 127.0.0.1` in the systemd `ExecStart` line.
* **nginx:** use the configuration above with `listen 443 ssl;` and a certificate from `certbot --nginx`. It already sends `X-Forwarded-For` and `X-Forwarded-Proto`.
* **Synology DSM:** **Control Panel → Login Portal → Advanced → Reverse Proxy → Create**: source `HTTPS`, your hostname, port 443; destination `HTTP`, `localhost`, port 8000 (or the NAS port you chose). Get the certificate in **Control Panel → Security → Certificate**. In the container settings add the environment variables `BOOKAPP_AUTH=1` and `FORWARDED_ALLOW_IPS=*`. If after signing in over HTTPS the browser's cookie details show `bookapp_session` without *Secure*, the proxy does not pass the original scheme: add under **Custom Header** `X-Forwarded-Proto` = `$scheme` and `X-Forwarded-For` = `$proxy_add_x_forwarded_for`, or set `BOOKAPP_COOKIE_SECURE=1`.

**Why `FORWARDED_ALLOW_IPS`:** Uvicorn trusts the proxy's `X-Forwarded-For` / `X-Forwarded-Proto` headers only from `127.0.0.1` by default. That covers Caddy or nginx on the same machine. In Docker the proxy arrives over Docker's network (for example `172.17.0.1`), so set `FORWARDED_ALLOW_IPS=*` (or the proxy's address). Without it, BookApp sees every visitor as the proxy's address (a lockout would hit everybody) and does not notice HTTPS. Use `*` only when port 8000 is not reachable from untrusted networks except through the proxy. `BOOKAPP_COOKIE_SECURE=1` forces the `Secure` cookie flag regardless.

---

## 5. Storage Layout & Data Management

### Microsoft Voices: Daily Check & Updating edge-tts

Audiobooks use Microsoft's neural voices through **edge-tts**, a free online service with no guarantee: Microsoft has
changed it before, and edge-tts then needed an update. So that this is noticed before users complain:

* **Daily check:** two minutes after start, then once a day, the server has a short sentence read aloud (a second voice
  if the first gives nothing). While it fails, it checks every hour. An audiobook that got no audio for any of its parts
  counts as a failed check too. The result is kept in `data/voice_health.json`; `GET /api/voices/health` shows it,
  `POST /api/voices/health/check` checks now (administrators). `BOOKAPP_VOICE_CHECK=0` turns the daily check off.
* **The banner:** while the voices do not answer, administrators (everyone, without user accounts) see a red
  **🔇 Microsoft's voices do not answer** banner on every tab, with since when, the edge-tts version and
  **🔄 Check now**. It goes by itself when they answer again.
* **What to do:** wait a few hours (an outage on Microsoft's side), or update edge-tts. `requirements.txt` asks for
  `edge-tts>=7.3.1`, so rebuilding the image installs the newest one:
  * Docker (Ubuntu, Synology over SSH): `docker compose build --pull --no-cache && docker compose up -d`.
    Synology Container Manager: *Project → bookapp → Action → Build* (then *Start*).
  * Without Docker: `.venv/bin/pip install -U edge-tts`, then restart the service.
  Then press **🔄 Check now**. If the newest edge-tts fails too, see https://github.com/rany2/edge-tts/issues.

### Gemini Models & Microsoft Voices: Kept Up to Date

`backend/catalog_updates.py` keeps the AI models and the voices current by itself, and the page says what changed
(**🆕 Τα μοντέλα AI και οι φωνές ενημερώθηκαν**, a banner until ✕, remembered in that browser; the models' changes are
shown to administrators only, everyone without user accounts). Everything is kept in `data/catalog_updates.json`.

**Gemini models**
* Each key's list of models is asked again once it is a day old (before: once per server start), every page of it.
  The first list a server sees is its starting point: nothing is announced for it.
* **New models are taken into use.** A new stable Gemini Flash or Flash-Lite of a newer version than every one the
  code names (for example `gemini-3.9-flash` after `gemini-3.8-flash`) is tried with one short request; when it answers
  within the key's allowance it is used first in its kind from then on: translations, AI Polish, Book Insights and
  comics (*✨ Νέο μοντέλο Gemini σε χρήση*). Light work keeps its Flash-Lite models (a newer Flash-Lite goes first
  there). Any other new model (a preview, a Pro, a variant) is used after the known ones (*Νέα μοντέλα Gemini, ως
  εναλλακτικά*).
* **Failed and obsolete models are dropped** from every list BookApp uses (*🗑️ Μοντέλα Gemini που αφαιρέθηκαν*):
  * a model Google's lists no longer have on two daily checks in a row (retired); one the code names but the first list
    lacks goes the day after, when the next list agrees;
  * a model that failed for good on 3 different days without a success between them: "not found" (HTTP 404), or not in
    the keys' plan (a daily limit of zero, a tier restriction). A daily allowance used up is no failure.
  A retired model that Google lists again comes back (*Μοντέλα Gemini που επέστρεψαν*); one not in the plan (also a new
  one that did not answer) is tried again a week later. A list is never left empty.
* Without user accounts the server also asks with its own keys once a day. With accounts every user's own requests
  ask with their own keys: no user's key is used for anyone else's work.

**Microsoft voices**
* Once a day the voices of BookApp's eight languages (`edge_tts.list_voices()`, 121 in December 2026) are compared
  with the day before; the first list is the starting point (voices BookApp does not offer stay out).
* **New voices are added** to the voice choice of their language (*🆕 Νέες φωνές της Microsoft στην εφαρμογή*), after
  they read a short sentence; one that does not speak is tried again the next days (7 times), then once a week. Its
  name comes from Microsoft's list (*Olivia (Female, United Kingdom)*), and another voice of its language and sex reads
  a part it refuses. The voices taken out on purpose (Athina, Davis) are never added back.
* **Withdrawn or failing voices are dropped** (*🔇 Φωνές που αφαιρέθηκαν*): one Microsoft's list no longer has, or one
  that refused every part it was given on 3 different days without speaking between them. Never the last voice of a
  language. A saved choice of a dropped voice is read by another voice of its language; a voice listed again comes back.
* A list much shorter than the day before (below 80 %) is taken for a glitch and changes nothing.

**Settings and endpoints:** `BOOKAPP_CATALOG_CHECK=0` turns the daily check off (what was found stays in use; the test
sandbox never runs it). `GET /api/catalog/news?after=<id>` (the page's notice), `POST /api/catalog/check` (the check
now, administrators). The log has a `[Catalog]` line for every change.

### Going Back to the Previous Version (Rollback)

An update can be undone: the code by going back to the version before it, the data by restoring the backup taken
before it.

**Before every update**
1. Look at the badge **Tests on Linux** at the top of the README (or the repository's *Actions* tab): green means
   the newest version passed the suite on Linux and in the Docker image. Red: wait for a fix.
2. Note the version you run now: `git -C /opt/BookApp log -1 --format="%h %cd %s"` (your install folder; on Synology
   with the ZIP of Method A, keep that ZIP).
3. Back up `data`, `config`, `temp` (and `.env`) with your guide's **Back up and restore** commands. An update may add
   to what is stored (a database column, a new file); an older version usually reads it, but only this backup is
   certain to fit it.

**Going back** (every way installed with git: 3.1, 3.2, 3.3 Method B, 3.4, 3.5, 3.6)
```bash
cd /opt/BookApp                  # your install folder
git log --oneline -5             # the versions; take the one you noted (the line before the update)
git checkout <version>           # for example 2c8ecff; git says "detached HEAD": expected
docker compose up -d --build     # with Docker
```
Without Docker, after `git checkout`: install the requirements and restart, as your guide's **Update** does
(`pip install -r requirements.txt`, then `sudo systemctl restart bookapp`, the Synology restart, or the Windows
service). If the older version does not get on with the data the newer one left: stop BookApp, restore the backup
taken before the update (your guide's restore commands), start it again. Users, books and settings are then as they
were before the update; what was added after it is in the newer backup only.

**Synology with the ZIP (3.3 Method A):** repeat the update steps with the previous ZIP. A ZIP of any version: on
GitHub, the commit (*Commits*), then *Browse files → Code → Download ZIP*.

**Forward again:** `git checkout master && git pull`, then your guide's **Update** steps. Never delete `data` or
`config`: they hold the users, books, keys and settings of every version.

### Capacity: How Many Users, What Hardware

BookApp has no limit on users: with accounts on (`BOOKAPP_AUTH=1`) any number can be created, each with up to 30
sessions (`auth.MAX_SESSIONS_PER_USER`), their own books, Gemini keys, e-reader catalogue and reading positions. It is
built as a **personal or small-group server** (a family, friends, a small team), not a public service. The numbers below
are estimates from how the code works; only the load test measures them (on this development machine: 3 users at once,
2.5 s each for a free translation of 8 pages). Measure your own server with `scripts/load_test.py` (next section).

**What limits it, in order of importance:**

1. **The outside services, not the computer.** Translations, Book Insights and comics are done by Gemini, audiobooks by
   Microsoft's voices. Gemini's free allowance is per key, per minute and per day (small for the full Flash models): with
   accounts each user spends their own keys, so users do not take each other's allowance; without accounts everyone
   shares the server's keys. Microsoft's voice service (edge-tts) and Google's free translation are free services with
   undisclosed limits per internet address: many audiobooks or free translations at once from one server risk being
   refused for a while.
2. **One server process.** Uvicorn runs one process (the image's `CMD`): job states, progress streams (SSE) and the batch
   queue live in its memory, so more processes cannot simply be added. Waiting for Gemini or Microsoft costs nothing, but
   BookApp's own Python work (reading PDFs, the checks and typography of every answer, building DOCX/EPUB/PDF) shares
   about one processor core. FFmpeg (M4B audiobooks) and comic builds (`comic_build.py`, a child process) use other cores.
3. **Queues shared by all users.** The **Batch Queue** is one queue for the whole server, one document at a time
   (single translations, audiobooks and Book Insights started outside it run side by side). **Book Insights** run at
   most 2 at once for the whole server (`book_insights.MAX_CONCURRENT_GENERATIONS`); more wait their turn.
4. **Work per job:** a translation keeps 5 to 10 Gemini requests in flight (more with more pool keys), a comic 3 to 6
   Vision requests, an audiobook 4 voice streams and then FFmpeg, a comic file a child process with PyMuPDF.
5. **SQLite** (`data/bookapp.db`, WAL mode): reading is concurrent, writing (job progress) one at a time; plenty for
   tens of users, a limit for hundreds of jobs at once.

**Users at once (estimates):**

| What they do at the same moment | Comfortable |
|---|---|
| Reading, downloads, the e-reader catalogue (OPDS), reading sync, the library and its search | 10 to 25 and more |
| Book Insights | many may ask, 2 are made at a time (the rest wait) |
| Translations, audiobooks, comics (heavy jobs) | 2 to 5 at the exact same time; 10 to 15 users taking turns |

**Hardware** (no graphics card is needed: the AI and the voices run online):

| | Users | Processor | Memory (RAM) | Disk |
|---|---|---|---|---|
| Minimum | 1 to 2, light use (Synology NAS, mini PC) | 2 cores, x86-64 or 64-bit ARM | 2 GB free (4 GB in total with Windows or Docker Desktop); 4 GB free for large comics | SSD advised |
| Recommended | 2 to 5 at once, comics and M4B audiobooks | 4 cores / 8 threads (Intel N100/N305, Core i3/i5, Ryzen 3/5) | 8 GB in total | SSD, 20 to 50 GB free |
| Busy household or small team | 5 to 10 active, frequent large comics | 6 to 8 cores (fast single cores help PDF rendering and FFmpeg) | 16 GB | SSD, 50 GB and more |

Disk space grows with the library: uploads up to 250 MB each, an audiobook's MP3 and M4B (tens to a few hundred MB for
a novel), comic page images, backups. Keep `data/` (databases, search index) and `temp/` on an SSD: search, backups and
comic files are much faster than on a hard disk. Docker Desktop on Windows or macOS keeps memory for its Linux machine:
8 GB in total at least (16 GB is comfortable); BookApp without Docker (`run.py`) needs less.

**100 users at once?** 100 *accounts*, most of them reading or listening, with a few jobs running: yes, on the
"busy household" hardware above. 100 people *translating, narrating or making comics at the same moment*: no, and more
hardware alone does not change that, because of points 1 to 3. It would need a different design:

* the jobs in separate worker processes or machines (a task queue such as Celery, RQ or Arq with Redis), with the
  progress streams and job states shared through Redis instead of one process's memory;
* PostgreSQL instead of SQLite, and fair queues per user (the Batch Queue and the Book Insights limit per user, not for
  the whole server), with limits on how many jobs each user starts;
* paid, official services with published limits: Gemini on a paid tier (each user's own key, or a shared key with a
  budget), Google Cloud Translation instead of the free web translation, Azure Speech instead of the free edge-tts voices;
* a reverse proxy (nginx, Caddy) with compression and caching, monitoring, and shared storage for the files.

With that design, roughly: 16 to 32 processor cores and 32 to 64 GB of memory across the web and worker processes (one
FFmpeg conversion takes about a core while it runs; one large comic build 0.5 to 1 GB of memory), an SSD of 1 TB or
more for the books and audiobooks, and an upload speed of at least 20 to 50 Mbit/s if many listen or download from
outside the home at once (an audiobook streams at about 64 to 128 kbit/s). These are planning figures, not measurements.

### Several Users at Once: Load Test

`scripts/load_test.py` measures how BookApp copes with several users at once on the machine it runs on. Each simulated
user uploads a book of its own (about `--pages` pages), opens its preview, asks for the translation estimate, lists the
history and searches the library; `--translate` also translates it with the free engine (Google, no Gemini key) and
downloads EPUB and PDF; `--audiobook` also narrates it (Microsoft's voices). Rounds run with more users at once
(`--users 1,3,5`). Every test book is deleted at the end. It needs only Python's standard library.

```bash
# Inside the container: the server's own memory and CPU are measured (/proc)
docker exec -it bookapp python scripts/load_test.py --users 1,3,5
docker exec -it bookapp python scripts/load_test.py --users 1,3 --translate
# From another computer (memory with --container when Docker's CLI is on that machine)
python3 scripts/load_test.py --url http://nas.local:8000 --users 1,3,5
# With user accounts: a user made for the test (its books are its own, deleted at the end)
docker exec -it bookapp python scripts/load_test.py --users 1,3 --user loadtest --password '...'
```

For each round it prints, per operation, how many ran and failed, the median, the 95th percentile and the slowest time,
and the server's memory (lowest → peak) and CPU. Look for a median that grows much faster than the number of users,
failures, or memory close to what the NAS (or the container's limit) has. Exit status 1 when anything failed. On this
development machine, 3 users at once took 2.5 s each for a free translation of 8 pages and 1 s for its PDF.

### Who translated a finished book (`scripts/check_translations.py`)

A read-only check of finished translations: for each job, its settings (AI Polish, 🏆 asked, the quota choice), the 2nd pass's report, the Gemini requests of its last run, its final step, and for EPUB→EPUB and DOCX→DOCX how much of the book the free engine translated while the job ran (the book is split into the texts the app translates, with the app's own code; the free engine saves each of its translations in `translation_cache` as engine `google`, with the time), plus paragraphs of the translation still in Latin letters. Books translated since the finished job states the free engine's share say so themselves; this measures the ones before. Nothing is written.

```bash
docker compose exec -T bookapp python - Potter < scripts/check_translations.py   # Docker: jobs whose file name has 'Potter'
python scripts/check_translations.py Potter                                      # without Docker, in the BookApp folder
python scripts/check_translations.py                                             # the last 10 translations
```

`translated by the FREE engine during this job: 0 texts` (or a few short headings) means Gemini translated the book; the Gemini requests of the last run should be about the number of batches it prints. The server log has the same: `docker compose logs bookapp 2>&1 | grep -E "free engine|falling back for|Daily Quota|All Gemini candidate"` (only since the container was last created).

### Directory Structure
```
BookApp/
├── backend/
│   ├── main.py              # FastAPI application (pipelines, core endpoints & SSE streaming)
│   ├── api/                 # API routers: refine.py, insights.py, pairing.py, auth.py, connections.py (devices, OPDS), library.py (series, EPUB options, reading position, Glossary suggestions, search, backups), sync.py (/kosync) + shared common.py (121 routes in total)
│   ├── output_refiner.py    # Final Output Refinement & quality-control stage
│   ├── book_insights.py     # Book Insights: summaries, synopses & their audio
│   ├── insights_more.py     # More Book Insights: characters (also up to a page), chapters, recap, blurb, quotes, study guide, timeline, relationship map, vocabulary, previously in the series, questions
│   ├── book_stats.py        # The book at a glance: words, reading/listening time, dialogue, names, chapter lengths, difficulty (no Gemini)
│   ├── library_search.py    # Search in every book: the full-text index in data/search.db
│   ├── translation_prompts.py # Versioned prompt library (translation, polish, revision, audiobook script, dossier)
│   ├── ai_segment_translator.py # Format-preserving AI translation of DOCX/EPUB segments
│   ├── device_pairing.py    # Optional password-free device pairing (BOOKAPP_PAIRING=1)
│   ├── auth.py              # Optional user accounts & administrators (BOOKAPP_AUTH=1); account tool: python -m backend.auth
│   ├── request_context.py   # Signed-in user of the current request (job visibility, usage per user)
│   ├── rate_limit.py        # Limits on costly requests per user or address (HTTP 429), BOOKAPP_RATE_LIMIT=0 turns them off
│   ├── safe_errors.py       # Error messages without the server's paths or keys
│   ├── catalog_updates.py   # Gemini models and Microsoft voices kept up to date: new ones in use, failed and obsolete ones dropped
│   ├── ai_polisher.py       # Single-Pass Direct AI Translation & Gemini Polish engine
│   ├── comic_translator.py  # Graphic Novel, Scanned PDF & Manga (RTL) Vision AI engine
│   ├── scan_reader.py       # Scanned books: page text read by Gemini Vision, kept next to the upload
│   ├── bilingual.py         # Bilingual edition: paragraph alignment, PDF / DOCX / EPUB
│   ├── connections.py       # Per-user e-reader link (OPDS) and what its catalogue lists
│   ├── reading_sync.py      # Reading positions of KOReader / Readest (kosync), sync passwords, book fingerprints
│   ├── book_names.py        # The names a translation used (its register, the user's editor renames), per book
│   ├── glossary_learning.py # Glossary suggestions from the translations and the editor
│   ├── series.py            # Book series: the earlier books' names for the next translation
│   ├── epub_extras.py       # The "Characters" page added to a translated EPUB (a copy in extras/)
│   ├── backup.py            # A user's books in one ZIP, and restoring it
│   ├── queue_manager.py     # Smart Batch Queue serial engine (max 20 files, retry, auto-pause)
│   ├── database.py          # SQLite WAL persistence (data/bookapp.db) & SHA-256 semantic cache
│   ├── typography.py        # Greek editorial typography and grammar rules
│   ├── genre_detector.py    # Document genre and editorial style detection
│   ├── storage_cleaner.py   # Scratch-file garbage collector (never deletes jobs)
│   ├── format_sync.py       # In-place edits of format-preserved DOCX/EPUB
│   ├── format_preserver.py  # In-place DOCX and EPUB layout and style preserver
│   ├── exporter.py          # Exporter for TXT, DOCX, EPUB, PDF, CBZ, CBR & Literature layout
│   ├── comic_archive.py     # Reads CBR uploads (7-Zip / bsdtar) and writes CBR exports (RAR 4, pages stored)
│   ├── comic_build.py       # Makes a comic's EPUB / CBZ / CBR in a child process (the server keeps answering)
│   ├── pdf_text_names.py    # Names shared glyphs in exported PDFs as the book's characters (copy, search)
│   ├── glossary.py          # Categorized domain glossary management
│   ├── settings_manager.py  # Local persistent settings manager (config/settings.json)
│   ├── gemini_key_pool.py   # Multi-Key Gemini API Pool & Failover Manager (up to 8 keys, MAX_KEYS)
│   ├── user_keys.py         # Every user's own Gemini keys with user accounts on (data/auth.db)
│   ├── ai_engines.py        # Optional paid AI engines (Claude, OpenAI): choice, keys, cost, estimate, monthly limit (data/paid_spending.json)
│   ├── languages.py         # The eight languages: codes, names, recognising a text (and one in another language), the ones each user turned on
│   ├── anthropic_engine.py  # Claude through Anthropic's official SDK
│   ├── openai_engine.py     # OpenAI through its official SDK (Responses API)
│   ├── translator.py        # Core translation engine (Google GTX POST + 429 Circuit Breaker)
│   ├── tts_engine.py        # Neural edge-tts voice synthesis & M4B audiobook assembly
│   ├── voice_health.py      # Daily check that Microsoft's voices answer; the administrators' banner
│   ├── job_manager.py       # Task lifecycle manager, SQLite sync & file healing
│   └── parsers.py           # Document parsers and comic detection heuristics
├── config/
│   ├── glossary.json        # Categorized custom glossary terms (3,366+ terms across Technical, Literary, General)
│   └── settings.json        # Persistent configuration & API keys (gitignored)
├── data/
│   ├── bookapp.db           # Persistent SQLite database (jobs, settings & semantic cache)
│   ├── auth.db              # User accounts: password hashes, session hashes, audit log, each user's own Gemini keys, AI engine and languages (BOOKAPP_AUTH=1)
│   ├── ai_cost_measurements.json  # What Claude / OpenAI requests really cost, per model (totals only): the estimates
│   ├── connections.json     # Per-user e-reader link hashes
│   ├── reading_sync.json    # Sync password hashes, book fingerprints, reading positions (per user)
│   ├── series.json          # Book series (per user)
│   ├── library/             # 🏛️ The Library: index.json (records, the per-user limit) and <book id>/<file> (in backups)
│   ├── series_insights/     # What Book Insights made of a whole series: <series id>/insights/ (removed with the series; not in backups, made again from the books' own results)
│   ├── search.db            # The search index of every book (made again when deleted; not in backups)
│   ├── glossary_suggestions.json # Glossary suggestions and dismissed ones (per user)
│   ├── *.corrupt            # a store that could not be read, kept before the next save replaced it
│   └── setup_code.txt       # One-time first-administrator setup code (deleted after setup)
├── frontend/                # Single-page app: index.html, login.html, style.css, i18n.js (Greek / English interface), theme.js (light by day, dark at night), app.js (core), languages.js (🌍 the languages turned on), insights.js, library.js (series, EPUB page, sync, Glossary suggestions, backups), pairing.js, auth.js, ai_engine.js (the AI engine, its cost and monthly limit), robots.txt (search engines: keep out)
├── temp/
│   ├── uploads/{job_id}/    # Uploaded input documents (+ <name>.scantext.json: the text read from a scanned book)
│   ├── outputs/{job_id}/    # Translated books, checkpoints, audiobooks (+ <name>.chapters.json, <name>.sync.json), insights/, bilingual/,
│   │                        #   book_names.json, .entity_dossier.json, epub_options.json, extras/ (the EPUB with its Characters page)
│   └── backups/             # Backup ZIPs being made or ready to download, uploaded restores (removed after 24 h)
├── tests/                   # 75 automated test suites (sandboxed)
├── .github/workflows/tests.yml  # No secrets in the history, the test suite on Linux and in the Docker image, on every push and weekly (GitHub Actions)
├── eval/passages.json       # Translation quality evaluation passages
├── scripts/                 # secret_scan.py (no keys or secrets in the repository or its history), load_test.py (several users at once), check_translations.py (who translated a finished book: Gemini or the free engine; read-only), eval_translation_quality.py (quality evaluation runner), make_icons.py (redraws frontend/icon.svg, favicon.ico, icon-*.png, apple-touch-icon.png)
├── requirements.txt
└── requirements-lock.txt    # Exact versions of a verified environment (pip -c constraints)
```

### REST API Administration Endpoints
The backend provides **155 routes** (REST endpoints plus the `/login`, `/setup` and `/pair` pages) for complete administrative control. User-account endpoints are listed in [User Accounts & Administrators](#user-accounts--administrators-sign-in):
* `POST /api/translate`: Initiates document translation. Supports `quota_behavior: "wait" | "fallback"`, `final_refinement` (local quality stage override), `max_quality` (second AI revision against the original; requires `ai_polish` and a Gemini key), `read_scanned_text` (a scanned PDF: `true` = a book whose text is read first, `false` = a comic) and `page_from` / `page_to` (a sample of those pages).
* `GET /api/download/{job_id}/bilingual?format=pdf|docx|epub`: The bilingual edition (original and translation, paragraph by paragraph).
* `GET /api/jobs/{job_id}/read-along`: Sentence times of the newest audiobook, for the player's read-along panel.
* `GET /api/connections`, `POST/DELETE /api/connections/opds`: The signed-in user's e-reader link (`opds.source`: what the catalogue lists).
* `PUT /api/connections/catalogue` `{source}`: what the signed-in user's catalogue lists: `all` (finished translations and the 🏛️ Library, the default) or `library` (the Library only: its series folders and every book in it; no Session History translation, nor the Series, Reading now and Recent folders). Kept per user in `data/connections.json` (`catalogue`); a new link keeps it. HTTP 400 for another value.
* `GET /opds/{token}/`, `GET /opds/{token}/book/{job_id}/{kind}/{filename}` (and without `/{filename}`), `GET /opds/{token}/cover/{job_id}`: The e-reader catalogue (open path; the secret token is the pass).
* `GET /opds/{token}/series/`, `GET /opds/{token}/series/{series_id}/`, `GET /opds/{token}/reading/`, `GET /opds/{token}/recent/` (each also without the final `/`, and HEAD): The catalogue's folders: series, a series' books in order, reading now, recent.
* `GET /api/translate/estimate/{job_id}`: About how many Gemini requests a translation with the given settings needs (reading scanned pages, translation, 2nd pass) and what the keys allow a day. See [Request estimate](#core-backend-components).
* `POST /api/audiobook`: Initiates neural audiobook synthesis.
* `GET /api/queue`, `POST /api/queue/add`, `POST /api/queue/start`, `POST /api/queue/pause`, `POST /api/queue/auto-start`, `POST /api/queue/{job_id}/retry`, `GET /api/queue/download-all`, `DELETE /api/queue/{job_id}`, `DELETE /api/queue`: Full Smart Batch Queue administration. `POST /api/queue/add` takes `"max_quality": bool` (default false) and `POST /api/queue/start` `"max_quality": bool|null` (null or absent: each book keeps its own); `GET /api/queue` items carry `max_quality`.
* `DELETE /api/jobs/{job_id}`: Deletes a specific job from memory, database, queue, and purges its upload and output directories.
* `DELETE /api/jobs`: Clears all job history and temporary files (retaining the semantic cache). With user accounts: only the requester's jobs; administrators can pass `scope=all` for the full clean-up.
* `DELETE /api/jobs/tests/cleanup`: Purges test-generated jobs inside the test sandbox. On a normal installation it deletes nothing and returns `deleted_count: 0`.
* `GET /api/settings`, `POST /api/settings`, `DELETE /api/settings/{key}`: Reads, saves, and deletes configuration parameters. With user accounts the keys in them (`gemini_api_keys`, `gemini_api_key`) are the requester's own, for every user; `default_quota_behavior` and `final_refinement_enabled` are shared and refused to users who are not administrators (HTTP 403). `ai_engine`, `anthropic_api_key`, `anthropic_model`, `openai_api_key`, `openai_model` set the requester's AI engine (a masked key keeps the stored one, an empty one removes it; a key that does not fit or a paid engine without its key: HTTP 400 with the reason); `GET` returns them as `ai_engine`, `ai_engine_label`, `paid_engines` (masked keys), `ai_engine_catalogue` (models and prices) and `has_ai_key`.
* `POST /api/ai/cost-test` `{engine}`: 🧪 one real request with the requester's saved key and model (a page of a novel into Greek) — **charged** to the requester's account, a few cents at most; the page asks first with the price (`paid_engines.<engine>.costs.<model>.cost_test_usd` in `GET /api/settings`, next to `per_100_pages_low/high` and their `basis`). Returns `cost_usd`, the tokens, and the cost of 100 pages from the new measurement.
* `POST /api/ai/check-key` `{engine, key?}`: whether Anthropic or OpenAI accepts a key (the stored one when none is sent) and which of BookApp's models it may use, from the company's model list: free, no request is charged.
* `GET /api/gemini/pool`: Returns detailed Multi-Key Pool status (total keys, active keys, individual slot health, and cooldown timestamps). With user accounts this and the next three act on the requester's own keys and quota, for every user.
* `POST /api/gemini/pool`: Configures or updates the pool keys (`{"keys": ["AIzaSy...", ...]}`), clearing quota cooldowns.
* `GET /api/gemini/status`: Returns circuit breaker status, remaining cooldown seconds, and local reset time; `pool.cooling_models` (each model at its daily limit on some keys: `model`, `keys`, `reset_timestamp`, `remaining_sec`), and `waiting_jobs` (the viewer's jobs from the last 48 h stopped on quota or queued for it). Jobs stop with `All Gemini candidate models are in cooldown` without tripping the circuit breaker when only models ran out, so the keys window reads both; it refreshes them every 5 s while open and shows reset times in the browser's clock. With a paid engine also `ai_engine`, `ai_engine_label` and `paid_usage_today` (per engine: requests, tokens, `cost_usd`); `GET /api/auth/me` and `GET /api/auth/users` give `paid_usage_today` too (spend, never keys). `GET /api/translate/estimate/{job_id}` gives `engine` and, with a paid engine, `paid` (`low_usd`, `high_usd`).
* `POST /api/gemini/reset-quota`: Instantly resets the quota circuit breaker and per-key cooldown timers.
* `GET/HEAD /api/cover/{job_id}`: Inspects and retrieves active cover art.
* `POST /api/cover/{job_id}`: Uploads custom cover artwork (`multipart/form-data`). Refreshes generated exports; `preserved_files` in the response lists the files deliberately left untouched.
* `DELETE /api/cover/{job_id}`: Removes cover artwork for a job.
* `GET /api/insights/{job_id}/analysis`: Meaningful word count, estimated pages, detected language, summary/synopsis availability with reasons, `has_api_key`, existing insights.
* `GET /api/insights/{job_id}`: Stored insights (full text, audio URL).
* `POST /api/insights/generate`: `{"job_id", "insight_type": "summary"|"synopsis"|"one_sentence"|"short_summary"|"extended_summary"|"standard_synopsis"|"extended_synopsis", "language": "auto"|"greek"|"english", "api_key"?}` → `{"task_id", "duplicate"}`. HTTP 401 without a key, 422 for too-short/insufficient/undetectable documents, 400 for invalid options or unsupported formats. Also the kinds of `insights_more`: `characters`, `chapter_summaries`, `chapter` (with `chapter`), `recap` and `characters_so_far` (with `until`), `relations` (`until` optional), `blurb`, `quotes`, `study_guide`, `timeline`, `vocabulary`, `series_recap` (422 when the book has no earlier book in a series).
* `GET /api/insights/tasks/{task_id}`: Task progress, step, result or `{code, message}` error.
* `POST /api/insights/export`: `{"job_id", "insight_type", "language", "format": "pdf"|"docx"|"doc"|"txt"|"csv"}` → download URL (`csv`: the vocabulary only, for Anki).
* `GET /api/insights/{job_id}/stats`: The book at a glance (no Gemini request): words, reading and listening time, dialogue, frequent names, chapter lengths, difficulty.
* `GET /api/insights/series/{series_id}`: A series of the signed-in user as Book Insights sees it: its books in order (`n`, `job_id`, `title`, `usable`, `reason`, `comic`, `unit`, `first_page`, `last_page`, `words`, `needs_scan_reading`), its `language`, `has_api_key`, `can_ask`, `existing`. 404 for another user's series.
* `GET /api/insights/series/{series_id}/stats`: The series at a glance (no Gemini request): its books' words, the total, reading and listening time, dialogue, recurring names.
* `GET /api/insights/series/{series_id}/results`: What was made of the series (full text, audio URL), newest first.
* `POST /api/insights/series/generate`: `{"series_id", "insight_type": "series_summary"|"series_synopsis"|"series_characters"|"series_timeline"|"series_relations"|"series_so_far", "language"?: "auto"|"greek"|"english", "until_book"?, "until"?}` → `{"task_id", "duplicate"}` (`series_so_far` needs `until_book`; 400 for a book that is not one of the series' usable ones, a page below 1 or a page without its book; 401 without a key; 422 when no book has text).
* `POST /api/insights/series/ask`: `{"series_id", "question", "language"?, "until_book"?, "until"?, "follow_up_of"?, "follow_up_until_book"?, "follow_up_until"?}` → `{"task_id"}`; `GET` / `DELETE /api/insights/series/{series_id}/questions` (`?question=<text>[&until_book=N[&until=P]]` deletes that one, `?all=true` every one).
* `POST /api/insights/series/export` (`{"series_id", "insight_type", "language", "format"}`), `POST /api/insights/series/audio` (a task), `POST /api/insights/series/glossary` (`{"series_id", "language"}`: the names of `series_characters`), `GET /api/insights/series/{series_id}/files/{filename}`.
* `GET /api/library/books?scope=all|mine`: the books the signed-in user may see (the newest first; an administrator's: everyone's, with `owner_name`; each with `series_id`, `series_name`, `series_number`, `series_hint`), `series` (`{owner: [{id, name}]}`: the series each listed owner's books may go in), `used_bytes`, `quota_bytes` (null: no limit), `admin`, `accounts`, `quota_mb` (administrators). `POST /api/library/books` (multipart `file`): one book (400 a format it does not keep or an empty file, 409 the same file again, 413 over 250 MB or the limit). `POST /api/library/books/from-job` `{"job_id", "format"?, "layout"?}`: a finished translation (409 before it is finished). `GET /api/library/books/{book_id}/file`, `PUT /api/library/books/{book_id}` `{"title"?, "author"?, "series_id"?, "series_name"?, "series_number"?, "dismiss_hint"?}` (only the fields sent change: `series_id` one of the book owner's series, null or "" for none, 404 another's; `series_name` finds or makes the owner's series of that name; `series_number` alone keeps the series; `dismiss_hint` forgets the suggestion), `DELETE /api/library/books/{book_id}`, `PUT /api/library/quota` `{"quota_mb"}` (administrators). A book of Session History clicked while the Library is open (`openHistoryJob()` → `offerHistoryJobToLibrary()`): `GET /api/library/jobs/{job_id}` says what it can give (`original`, `original_format`, `translated`, `formats`), and `POST /api/library/books/from-job` with `"kind": "original"` puts in the uploaded document as it is (a ZIP comic as CBZ; 404 when its file is gone), `"kind": "translation"` (the default) its translation; the Translation tab's file card asks for the original the same way (`addLoadedFileToLibrary()`, once the upload has finished). OPDS: `/opds/<token>/library/`, `/opds/<token>/library/series/<series id>/` and `/opds/<token>/library/<book id>/<file name>`.
* `POST /api/insights/audio`: `{"job_id", "insight_type", "language", "voice_name"?}` → `{"task_id", "duplicate"}`.
* `POST /api/insights/ask` (`until`: only from the pages up to there), `GET /api/insights/{job_id}/questions`, `DELETE /api/insights/{job_id}/questions?question=…` (`&until=N`: the one asked up to N) or `?all=true`: Questions to the book, the ones asked before, and deleting one or all.
* `GET /api/library/search?q=…&limit=60`, `GET /api/library/search/status`: Search in every book of the user (originals and translations), and how far the index is.
* `POST /api/insights/glossary`: Adds the Greek spellings of a characters record to the Glossary.
* `GET /api/insights/{job_id}/files/{filename}`: Serves exports/MP3 strictly from the job's `insights/` folder (name whitelist, no dot-files, resolved-parent check).
* `GET /api/admin/storage`: 💾 Storage (administrators; everyone without user accounts): the disk (`total`, `used`, `free`), per user (`user`, `jobs`, `originals`, `translations`, `audiobooks`, `library`, `total`, the largest first; `—` = the administrators' jobs, or every job without accounts), `other` (`database`, `series_insights`, `backups`, `leftovers`: job folders without a job, `scratch`), `app_total`, and `cache` (`entries`, `bytes`, `oldest_use`, `limits`, `last_cleanup`).
* `PUT /api/admin/cache` `{max_days, max_mb}`: the translation cache's limits (whole numbers, 0 = no limit; HTTP 400 otherwise). `POST /api/admin/cache/clean` `{all?}`: the cache within its limits now (`all: true` empties it); returns what was removed by reason (`old_versions`, `unused`, `over_limit`, `all`), the cache before and after, and `disk_returned` (VACUUM, only while no job runs).
* `GET /api/refine/config`: Final Output Refinement status (enabled flag, version, stages, `uses_external_api: false`).
* `POST /api/refine`: On-demand refinement. `{"text": ...}` refines a snippet (nothing written; max 5M chars, HTTP 413 above). `{"job_id": ..., "mode": "translation"|"audiobook"|"auto"}` refines/validates that job's output. `file_path` is accepted **only** for files inside the job's own output folder (HTTP 400 otherwise). Running jobs are rejected with HTTP 409.

### Automated Storage Housekeeping
**What grows, and what keeps it in bounds:**

| What | Where | Kept within bounds by |
|---|---|---|
| Books: originals, translations, audiobooks, Book Insights | `temp/uploads/<job>`, `temp/outputs/<job>` | Nobody but their users: **never deleted automatically** (✕ / Clear All in Session History) |
| Each user's 🏛️ Library | `data/library` | The per-user storage limit (administrators have none) |
| The translation cache | `data/bookapp.db` | The daily pass below: older versions' entries, unused for 180 days, above 500 MB |
| Scratch files (audio chunks, previews, extractions) | `temp/` | At every start and in the daily pass: older than 24 h |
| Backup ZIPs | `temp/backups` | Deleted a day after they were made |
| The container's log (`docker logs bookapp`) | Docker's own folder | `docker-compose.yml`: at most 5 × 20 MB (applies once the container is made again: `docker compose up -d`) |

**The daily pass (`backend/housekeeping.py`):** ten minutes after the start, then every 24 hours, while no translation, audiobook or batch queue is at work (otherwise an hour later): the translation cache within its limits (`cache_max_days`, default 180; `cache_max_mb`, default 500; 0 = no limit; settings in `config/settings.json`, or `CACHE_MAX_DAYS` / `CACHE_MAX_MB` in `.env`), its freed room given back to the disk with `VACUUM` when it is worth it (50 MB, or 20 % of the file and 5 MB; it needs free disk of 2.5 times the database for a moment), and the scratch files older than 24 h. The cache never holds a book: emptying it only means a translation made again asks its requests again. `BOOKAPP_HOUSEKEEPING=0` turns the pass off.

**💾 Storage** (a button at the top right of the page, for administrators; everyone without user accounts) shows the disk's free space, each user's originals, translations, audiobooks and Library, what belongs to no one (the database, series Insights, backups, job folders without a job, scratch files) and the cache, where its limits are set and **🧹 Clean now** / **🗑️ Empty it** act at once.

On startup, `cleanup_old_jobs()` resets interrupted jobs and removes scratch files older than 24 hours. **It never deletes jobs, uploads or results.** Free space with **✕** / **Clear All** in Session History, `DELETE /api/jobs/{job_id}`, or a scheduled scratch cleanup through the API:

* **On Linux (Cron):**
  ```bash
  # Remove scratch files every night at 03:00 AM (jobs and results are kept)
  0 3 * * * curl -fsS -X POST http://127.0.0.1:8000/api/admin/cleanup -H 'Content-Type: application/json' -d '{"max_age_hours":48}'
  ```
* **On Windows (PowerShell via Task Scheduler):**
  ```powershell
  Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/admin/cleanup -ContentType 'application/json' -Body '{"max_age_hours":48}'
  ```

> [!CAUTION]
> Don't delete `temp/` by file age (`find … -mtime +7 -delete`, `Remove-Item`), as earlier versions of this manual suggested: `temp/uploads` and `temp/outputs` hold the users' books and results. Remove any such scheduled task.
>
> On Windows, keep BookApp out of `%TEMP%`, which Storage Sense empties when disk space is low.

---

## 6. Automated Test Suite Execution

The repository includes a comprehensive master test runner with **100% endpoint coverage across every FastAPI route**:

> [!IMPORTANT]
> **Tests never see your data:** `run_all_tests.py` works in a throw-away copy on a free port, with an empty database and no API keys. A running BookApp on port 8000 is not used. Test files refuse to run outside this sandbox.

```bash
# Execute all 75 test suites (Full Master Suite):
.\.venv\Scripts\python run_all_tests.py

# Fast execution (70 local static, unit, contract, UI, and queue suites):
.\.venv\Scripts\python run_all_tests.py --fast

# Selected suites:
.\.venv\Scripts\python run_all_tests.py test_data_safety_and_preservation
```

The master runner automatically executes all test suites:
1. `test_ai_polish_advanced.py`: Source-anchoring, audiobook script phonetics, entity dossier & checkpoints.
2. `test_ai_polisher_deep.py`: Editorial styles, multi-page chunk splitting, cache invalidation, `BLOCK_NONE` safety settings, recursive bisection on safety blocks, and mixed-script detection.
3. `test_api.py`: Comprehensive REST endpoint integration, uploads, translation, and streaming.
4. `test_categorized_glossary.py`: Categorized glossary rules across Technical, Literature, and General domains.
5. `test_code_health.py`: **10-point static code health guard**: AST/Syntax, Unbound Locals, Import Integrity, Unreachable Code, Undefined Globals, Unused Imports, Frontend HTML⇄JS Cross-Integrity, Config Hygiene, Route Alignment, and 100% Endpoint Coverage Guard.
6. `test_comic_translation.py`: Graphic Novel translation (PDF, CBZ, CBR, EPUB) and TXT/DOCX format guards.
7. `test_concurrency_and_stress.py`: Stress testing with 50 parallel jobs, thread-safe settings, and SSE queues.
8. `test_database_and_cache.py`: SQLite persistence (`data/bookapp.db`), restart recovery, and SHA-256 semantic cache (15 tests). Covers the cache kept within bounds, each on a database file of its own: `last_used` added to a database from before (from `created_at`) and moved on by every use; the entries of older versions removed and those in use kept (the free engine's first keys too); entries unused for 6 months removed, an old one used lately kept; above the size limit the least recently used first, down to 90 %, and emptying; `VACUUM` giving the room back (a locked database never failing the cleanup); every engine name the code reads listed in `CACHE_ENGINES_IN_USE`; the limits (180 days, 500 MB, bad values refused), the daily pass and its skip while a job is at work, the admin-only routes; 💾 Storage's overview (each user's originals, translations, audiobooks and Library, the administrators' jobs, a deleted user, folders without a job, backups, scratch) and the page in Greek and English (skipped without Node.js, as in the Docker image); the container's log limit in `docker-compose.yml` (skipped where that file is not, as in the image).
9. `test_document_integrity_and_encoding.py`: BOM, UTF-16, CP1253, polytonic Greek, and corrupted file handling.
10. `test_dynamic_download.py`: On-demand dynamic format conversion during download.
11. `test_e2e_regression_guard.py`: 10-point end-to-end regression guard verifying database deletes, single-pass DOCX polish, invalid API key fail-fast, Google 429 circuit breaker, and test job isolation.
12. `test_edge_cases_and_robustness.py`: Extreme inputs and edge cases.
13. `test_editor_glossary_ai.py`: In-browser Editor, glossary rules, and AI Polish interactions.
14. `test_exporter.py`: Document export pipelines for DOCX, PDF, EPUB, TXT, CBZ, and CBR.
15. `test_format_preservation.py`: In-place formatting and table preservation in DOCX and EPUB.
16. `test_literature_formatting.py`: Literature layout, running header stripping, chapter markers, and indentations.
17. `test_manga_rtl_and_balloon_fit.py`: Japanese Manga RTL reading progression and balloon scaling.
18. `test_multivoice_and_m4b.py`: Multi-voice dramatization, speaker tags, ID3 cover art tagging, and M4B export.
19. `test_new_api_endpoints.py`: Integration checks for genre detection, voice preview, cache stats, and storage cleanup.
20. `test_parsers.py`: PDF, DOCX, EPUB, CBZ, and TXT parsers and comic auto-detection heuristics.
21. `test_pdf_initial_pages_preservation.py`: Front matter and prologue preservation on initial pages.
22. `test_performance_and_benchmarks.py`: High-load benchmarks (SQLite WAL cache throughput, typography engine speed).
23. `test_poetry_pauses.py`: Poetry recitation, elisions, meter pauses, and verse formatting.
24. `test_scanned_comic_and_autodetect.py`: Scanned graphic novel auto-detection and pixel-level opaque erasing.
25. `test_standalone_ai_polish.py`: Standalone AI polish without prior translation.
26. `test_translator.py`: Core Google GTX POST translation engine, 429 circuit breaker, and Gemini failover.
27. `test_tts_audiobook_deep.py`: Voice catalog, prosody rate/pitch bounds, chunk assembly, and cancellations.
28. `test_typography_and_genre.py`: Greek typography rules, final "ν" grammar, and auto-genre detection.
29. `test_smart_batch_queue.py`: Smart Batch Queue lifecycle (`/api/queue/*`), 20-file capacity, setting sync, pause/resume, retry, and ZIP packaging; 🏆 Maximum quality per book (only a book with AI Polish, never a comic nor unticked; changed by ▶️ with the form's settings and kept by one without; kept across a restart, an older saved queue off; applied to the job as it runs) and on the page (sent as a book is queued and with ▶️, never without AI Polish or in Basic Mode, the form refilled from the queued book, the tick counting as a change of the settings, the line's 🏆 tag or "🏆 όχι σε EPUB→EPUB / DOCX→DOCX", the warning, the English) (6 tests).
30. `test_translation_quality_fixes.py`: Quality checks for HTML/LLM token removal, CoT leak stripping, full Flash prioritization, privative `μη` vs verbal `μην`, and PDF URL wrapping.
31. `test_security_and_input_validation.py`: Universal path traversal prevention (`job_id`), voice preview sanitization, Windows-reserved filenames, and prosody validation.
32. `test_api_contracts_and_state_machine.py`: TXT/DOCX downloads for normal PDF books, `HEAD /download`, SSE stream termination, and ZIP download gating.
33. `test_ai_polisher_and_translator_resilience.py`: Mocked HTTP resilience tests for cache key isolation, API key leak prevention, double-400 retry handling, and MyMemory error rejection.
34. `test_pipeline_data_integrity.py`: Glossary idempotency, dialogue dash protection, fenced code blocks, and XML control characters.
35. `test_comic_and_tts_edge_cases.py`: CBZ Zip Slip prevention, natural numeric page sorting, clamped bounding boxes, and temp cleanup.
36. `test_concurrency_persistence_and_lifecycle.py`: Thread-safe off-loop SSE delivery, cancelled job state protection, and corrupted `settings.json` recovery.
37. `test_frontend_contracts_and_ui.py`: HTTP route validation against FastAPI `app.routes`, Pydantic schema validation, and Node.js VM runtime UI tests (incl. a lone queued file returning to the Upload Card, upload progress and the batch upload summary), the app icon files, links and open paths, and the Greek / English interface (every page text has a pair; numbers switch with the text), and downloads on an iPhone or iPad (the Share sheet with the app's sign-in, the file-ready bar after an expired tap, plain links caught, computers, Macs and Android unchanged), each audiobook of a book played from an address of its own (a book narrated again with another voice), the top-right buttons in one bar, the upload card's queue counter staying inside its card on a phone (its title wraps; a user's report), and Session History's Hide / Show button (shown by default, the choice kept in `localStorage`, still hidden after a reload, a refresh never showing it again) and its pages of 10 (the newest first, the page kept on a refresh, the last page left after a deletion, none for 10 jobs or fewer, an administrator's filter back to the first page, never before the first or past the last), the tab bar (two rows on every screen: the four tabs, then the tools under a thin line; on a phone the four tabs in a row, each its icon over its name, Glossary, Devices and Help under them, 🔑 with its badge in a row of its own; one 🔄 Refresh, in the top bar; no inline `margin-left:auto`, which left a gap in a phone's second row, a user's report), and the footer in each interface language (the name linking to its own Wikipedia page in a new tab, `rel="noopener noreferrer"`, one line shown at a time), and the cancel button of a finished job (a user's report from an iPhone: a finished translation reopened from Session History kept 🛑 Ακύρωση μετάφρασης, and pressing it stayed at "Cancelling..." for ever; the server answers `status: done` for a finished job, which the page now reads: the button goes, "nothing was cancelled"; a real cancel reads the job's state at once; `resetProgress` hides the button, a starting job shows it; "✅ Complete", "🛑 Cancelled", "Cancelling...", "✓ Active" in Greek), and the header and Session History on every screen (on a phone the top bar's icons only, each still named for screen readers, no badge or long description under the title, windows nearly the whole screen and placed after the rules they override; Session History's kind, state and ⬇️ Έτοιμο each a phrase of its own in the page's language, a book's name in up to two lines on a phone) (28 tests).
38. `test_gemini_quota_warning.py`: Gemini quota exhaustion detection, circuit breaker lifecycle, and reset verification.
39. `test_quota_behavior_choice.py`: Prior quota routing choice (`wait` vs `fallback`), Free Mode defaults, and session history hygiene.
40. `test_gemini_key_pool.py`: Multi-Key Pool verification (up to 8 keys, rotation, thread-safety, masking, and REST endpoints).
41. `test_gemini_diagnostics.py`: Dedicated API Key Diagnostics & Stress-Test Suite (CRUD, error parsing, sliding-window rate limiting, per-model isolation, E2E 4-key rotation simulation, pool exhaustion, cooldown recovery, transient backoff/retry, concurrency, requests in flight per usable key (parallel_requests), and live key diagnostics).
42. `test_scripted_editorial_pass.py`: Dedicated Sanitization & Scripted Editorial Pass Suite (verifying automated remediation of subword token bleed, code leaks, comedic calques, double accents, and stutters).
43. `test_output_refinement.py`: Final Output Refinement stage (48 tests). `_call_gemini_api` tests cover the size-aware timeout and the cache gate. The stage tests cover: Covers: automatic triggering at the end of the translation and audiobook workflows; correction of injected errors; no-op on clean text; meaning safety for ambiguous phrasing and emphatic repetition; poetry, French and code-like spacing; idempotency; empty, malformed and undecodable inputs; rollback on re-export, document-swap and write failures; inspection-only behaviour for format-preserved DOCX; audio header, truncation and missing-section detection; healing of failed sections; rejection of corrupt re-assembly and timeouts; metadata added only when missing; disabled-stage pass-through; settings, env and per-job toggles; a no-network guarantee; and API security (path traversal, foreign files, running jobs).
44. `test_book_insights.py`: Book Insights (42 tests: every error message in English too). Gemini and edge-tts are mocked in-process on a private uvicorn port. Covers:
    * Basic and Advanced modes; all five types in Greek and English; word-count and structure guidelines; ordering (extended synopsis > synopsis > short summary).
    * Summary vs synopsis distinctness; PDF/DOCX/DOC/TXT exports and export failure.
    * Minimum-length thresholds below and above the limit, with no API usage when ineligible.
    * Language detection (Greek/English/other/none); extraction failure; unsupported comics; missing key.
    * Quota, network, auth and generic AI failures; the quality-gate retry, and rejection of wrong-language or fabricated output (never stored).
    * Latin-script and condensation checks; the proofreading guard; English stutter collapse.
    * Greek thousands separators and Greek name endings matched to the book; the higher limits for a long text; the `reasons` of a rejection and their English wording (Node).
    * Audio for all types with spoken text == final text; audio failure leaving no file; audio requiring generated text.
    * Duplicate and concurrent requests; result caching; map-reduce for long books.
    * File-endpoint traversal; XSS-safe Markdown rendering (Node); unchanged DocTranslate/Audiobook job state and downloads.
    * The tab's upload (Node): a book refused (a language BookApp does not support) or declined (a language turned off, the book deleted) leaves the tab empty with the reason, never the book before under the new name; accepted, the language is turned on and the book read.
45. `test_translation_prompts.py`: AI translation/polish/audiobook prompt quality and maximum-quality revision (21 tests). Revision tests cover: the reviser prompt (with no examples taken from the evaluation passage); fixes applied under the full-models-only policy, with the policy reset afterwards; guards for marker changes, length, quota and auth that keep the first pass; skips and the clean case; Lite/Gemma models excluded by the policy; pipeline wiring (revision runs before export and only when requested and eligible); a revision crash never failing the job; and the article final-ν rule. The prompt tests cover: generic prompts with no title-specific terms; the direct prompt is a translate-from-source prompt carrying the fidelity and fault checklists; language-aware polish (English targets); audiobook no-paraphrase and spoken-form rules; poetry verse preservation; dossier style sheet and pronunciation modes, and their use in the pipeline; the Greek audiobook pronunciation register; stale checkpoints discarded and matching ones resumed; NFC normalisation; restored capital accents.

46. `test_audit_regressions.py`: regression guards from the November 2026 codebase audit (7 tests): a quota-paused queue reports `paused_for_quota` so it can auto-resume; saving new keys resets the quota circuit breaker; CORS rejects foreign origins and accepts local development origins; every third-party import is declared in `requirements.txt`; no undefined names in the backend (pyflakes, when installed).

47. `test_device_pairing.py`: device pairing (7 tests). Covers: disabled means no change; unpaired clients blocked (JSON for the API, a page otherwise); health stays open; a single-use code sets an HttpOnly cookie; expiry; links from trusted devices; list and revoke (a revoked cookie stops working); only token hashes stored; loopback trust on/off.
48. `test_improvements.py`: improvement batch (18 tests). Covers:
    * per-job and daily Gemini usage, including child tasks and cache hits;
    * slow-model memory;
    * the segment protocol: parsing, alignment and fallback, quota fallback vs wait;
    * DOCX/EPUB AI in-place round-trips keeping bold runs, headings, tables and HTML tags, with the free path unchanged;
    * pipeline routing of DOCX with AI Polish to in-place, and the max-quality skip;
    * chapter marks, FFMETADATA and the ffmpeg command;
    * Insights task recovery;
    * Greek sentence-case headings;
    * the evaluation scorer;
    * no API keys in comic URLs.

**Translation quality evaluation (manual, optional):** `python scripts/eval_translation_quality.py --live` translates the passages in `eval/passages.json` with the current prompt (about 1 Gemini request per passage) and scores structure, script, known wrong renderings and required terms. `--from-dir DIR` scores saved outputs without API use. Run it after changing prompts.

49. `test_data_safety_and_preservation.py`: regression guards for restart data safety, format-preserving edits (DOCX/EPUB, randomized round-trips), comics, Wait for Reset, real M4B, validation and escaping; ⬇️ Ready only while the output file is on disk (`has_output` in `GET /api/jobs` and `GET /api/status/{job_id}`, also found in the job's own folder after the installation moved: before, a recorded path was enough, so an audiobook stopped with an error after its file was removed still showed Ready).

50. `test_comic_archive.py`: `.cbr` uploads (RAR 4, RAR 5 or ZIP inside) become CBZ through 7-Zip and through bsdtar; hostile names and sizes stay harmless; a `.cbr` export is a real RAR archive that reads back page for page.
51. `test_comic_fidelity.py`: comics keep their page order and every balloon, read real scans and WebP; balloon text copies out of the PDF as written; a short rate limit never switches a key off.
52. `test_export_fidelity.py`: exporters drop no words; every script is drawn; text copied from PDFs is the book's own characters in every font the exporters use.
53. `test_free_engine_failover.py`: Google's refusals are respected, MyMemory stays inside its limit, Gemini stands in with few requests, and nothing is handed out shortened or untranslated.
54. `test_gemini_answers.py`: only complete Gemini answers count, a blocked text costs one request per model, and request labels follow the language of their instructions; with answers shaped like Google's own: an alias (`gemini-pro-latest`) rests with the model Google names behind it, a daily limit of 0 for a day; a key with no model left for the day (each at its limit or not offered, 404) is spent (red, ready again with its first model) and not asked again, the next key goes on, a single key stops the work with the daily-limit message; a passing overload or work limited to the full models never spends a key; a key that renews leaves the others that are still spent or rejected marked.
55. `test_interruptions_and_free_engine.py`: Smart Resume data, queue persistence across restarts, the quota banner, and the free engine never reporting untranslated text as translated.
56. `test_lossless_documents.py`: property tests on random DOCX/EPUB packages (format preservation, edits, preformatted poems vs code, the kept-code note).
57. `test_output_freshness.py`: downloads follow the job's current translation; cover removal, polish language and cross-site protection.
58. `test_parser_fidelity.py`: the parsers drop nothing the reader sees, keep the reading order, and use the PDF's page labels to confirm page numbers; text in a font without its character map (glyph numbers, as a publisher's logo) is left out, also on a page that holds nothing else, while a stray control character in real text keeps it.
59. `test_target_language.py`: English targets get English instructions; an AI answer in another language or with lost text never replaces the book's text.
60. `test_text_fidelity.py`: clean-up passes never change correct text, and boundary de-duplication never deletes text the book repeats; a letter of another script typed inside a Greek word (γυναīκα, Gατος, αـόριστο) is repaired, mixed symbols (TNFα, kΩ, pH) and names in Latin letters are not.
61. `test_voice_fallback.py`: a refused or cut voice request never leaves gaps in an audiobook; network drops are waited out in the chosen voice; Resume reuses parts.
62. `test_auth.py`: user accounts (18 tests). Covers: accounts off changes nothing; the first administrator through the setup code (log/file, stable across restarts, forgiving format, single use) and through the command-line tool; scrypt hashes and password rules; the 5-failure lockout; 60-day remembered sessions that slide forward vs browser sessions; temporary passwords that must be changed before anything else; HttpOnly/SameSite cookies, `Secure` behind an HTTPS proxy; admin-only endpoints, and the key endpoints acting on a user's own keys; users reach only their own jobs (history, status, downloads, progress, editor, insights, cancel, delete, translate, polish, queue, Clear All) while administrators see all with the filter; promote, demote, disable, reset, sign out everywhere, delete with job transfer or deletion, audit log; the last active administrator protected; pairing replaced; the browser script (expired session to the login page, admin-only controls hidden, the key window open to users).
63. `test_translation_leftovers.py`: an echoed untranslated page is split and retried, never written into the book; leftover pages and words of another alphabet are reported; polytonic slips, dash dialogue and corrupted words are corrected; the revision is merged page by page; a contents page gets this edition's page numbers and the PDF gets bookmarks.
64. `test_scanned_books_samples_estimate.py`: scanned books (18 tests). Covers: the book / comic guess; pages read once and used by the parser; a sample reading only its pages and the rest later; pages with their own text not sent; empty and refused pages; failures and quota stops keeping what was read; text of a changed file ignored; the picture call (inline image, Flash-Lite first, light cleaning, cache); learned daily limits; AI samples translating only their batches and the whole book reusing them; free-engine and comic samples; the estimate (batches, 2nd pass, samples, scanned books, comics, keys); and through the API the upload guess, the estimate, a sample run with its download name and the range checks.

65. `test_bilingual_opds_readalong.py`: bilingual edition, e-reader catalogue and reading along (22 tests; the Library-only catalogue: the choice per user, kept by a new link, a bad value refused (400), the first page with the Library's books only (an added translation too), no Session History translation in any folder; the catalogue test also checks HEAD). Covers: both page-marker styles; joined, split and missing paragraphs; whole texts without markers; the PDF (original first, both languages, normal spaces, fonts subset to the letters used), DOCX and EPUB; secret links (hash only, a new one stops the old, removal); open paths; the catalogue listing translations also after an audiobook, and each user's own books only; sentence times from part durations; and through the API the bilingual download (formats, untranslated), the OPDS feed and book downloads with 404s, links ending in the book's file name with the format's extension (as KOReader reads them; Greek names encoded; old links still served), comics offered as CBZ, EPUB and PDF, their EPUB and CBZ made in advance (once, off the main loop, a HEAD waiting for the file being made), comic pages kept at their scan's resolution (1,600–2,560 px, vector art at 150 dpi), a file made too large by an earlier version made again, a comic EPUB complete or not there, the server's main loop not stalled while a comic is made (child process), and read-along times ignored for a newer recording.

66. `test_book_insights_more.py`: More Book Insights (41 tests; a page before the book's text says where it begins: `book_insights.page_limit_error`, code `before_text`). Gemini is a stand-in that also makes the mistakes the checks must catch. Covers: pages and units (TXT pages, EPUB chapters); chapters from headings, EPUB items or equal parts; named parts from a contents list without page numbers (not the contents page, not the acknowledgments) and PDF bookmarks; long parts in pieces cut at page ends, one title in the output language; a refrain is no contents list; characters from the work's own pages only (no title page, contents, epigraph names, acknowledgments or notes), short forms folded into the full name and kept for the Glossary, names given both ways as terms, a description in the wrong language blanked with the name kept; one chapter in detail (only its text sent, kept, pieces numbered, bad numbers refused, through the API with the analysis' chapter list); sections at once give exactly the result of one by one, `_each` keeps the order, skips or stops as each kind requires and cancels the rest; a Greek question about a long English book finds its passage through search words, spreads over the book without any, and takes the chapter overview along; characters with invented names dropped, first pages and Glossary pairs; chapter summaries with a left-out chapter asked again; a recap that never sees pages after the chosen one; the blurb as the catalogue description; quotes verified word for word on their real page; the study guide's four sections (theme titles are not taken for invented names); page markers and italics tidied in the text; the timeline in story order and the told-order fallback; wrong language and quota; stored results reused without requests; questions with cited pages, kept newest first and once; relevant pages of a long book; the summary types unchanged; and through the API every kind, PDF export, the Glossary, questions, input checks, comics refused, the analysis page range and an existing summary. An answer to a question that quotes the book's English words or keeps a name in Latin letters is shown, in one request (live finding); one in the wrong language is still refused.

67. `test_insights_quality_gate.py`: the Book Insights checks never reject a faithful text and still reject an invented one (11 tests). An extended synopsis of a Greek book was once rejected every time: the other suites' stand-ins copied the book's own name forms and wrote almost no numbers, so they could not show it. Covers: a number of the book in eight thousands styles, in the book and in the text, both ways, and an invented one caught in each; decimals, dates and numbers side by side; 38 Greek names in their cases (the accent may move), the book having one form and the text another, both ways; invented names caught; English possessives. Then the whole pipeline with a stand-in that writes like a real model (names in other cases, the other language's number style, a space as thousands separator, the top of each length range): all five summary and synopsis types, Greek and English, from a Greek and an English book, read whole and from notes, succeed; the same with invented names and numbers is rejected with its reasons; one chapter, the story so far, the blurb, the timeline, chapter summaries and the study guide succeed from a Greek book in Greek and an English book in English. Last, every message a check can produce, read from the code (`ast`), has a reason, and every reason has its English in `i18n.js` (Node). Run against the code before the fix, it fails in 396 places.
68. `test_library_features.py`: the user's library (57 tests). Covers: the AI's register of names (markup, notes, phrases and the style sheet left out); the names the translation really writes, in any Greek case, both ways round, and only names (no fixed phrases or objects, small words such as *of* allowed; objects the register capitalised but the translation does not); a name written another way everywhere in the editor (its nominative), a change in one place taken for a local fix; the names list kept with the book (the user's spellings stay, a translation into another language starts afresh) and the register kept while the translation runs (and from a stopped run's checkpoint); Glossary suggestions (the Glossary's own spelling, another spelling marked, ordinary words, accept all leaving the marked ones, one by one, dismissed ones not offered again, the user's corrections first and not replaced by a later translation, a deleted book, suggestions of deleted books neither shown nor taken by "accept all", a comic's names as prose writes them); the check of a suggestion's Greek (one light request, Flash-Lite at temperature 0; the reason and a better form, left out of "accept all", the better form accepted, one without a better form left as it is; asked once and only after a translation that brought new ones, this book's first then the newest, at most 60; a new spelling checked again; never the user's corrections nor a Greek original's spelling; an odd answer, an error or a check already running marking nothing; the answer's reading; a better form asked of the full model when the light one gave none in Greek, the doubt kept when that fails) and the translation runner's hook (English ⇄ Greek only, a Gemini key only, also when a paid engine is chosen, nothing without a key or with a test key, never an error for the finished translation); series (order, a book in one series, names of the books before, the nearest winning, the run's Glossary overlay with the user's Glossary winning, the register brought in line also into English); the Characters page (an EPUB 2 book of the Calibre kind gets an XHTML 1.1 page after its title page; after the cover and contents, in the spine, nav and NCX with a renumbered play order, well-formed and escaped, the translation's spelling and the first description, the copy made once and again when the list changes, never the EPUB itself); KOReader's fingerprint written out independently, sync passwords (no password or key kept, a new one stops the old), positions per book (latest, from file and file-name fingerprints), their backup and restore, the same file as two users' books; backup files refused (not a ZIP, no manifest, another format, a newer version, `..`, empty, backslash, bad job id, unknown folder: nothing written; too many entries), not fitting the disk, a record retyped for its new owner, a crafted record unable to steer a file path (`../` names, reserved names, path-like languages, unknown values); damaged store files kept as `.corrupt` and stores of the wrong shape survived; an OPF with prefixed elements and URL-encoded hrefs; and through the API the series endpoints and History, the EPUB and bilingual EPUB with the page, the `/kosync` server (healthcheck, auth, a trailing `/`, Register, preflight, positions of a downloaded book, an app's own origin, wrong keys, removal) with the page reached for the story so far, Glossary suggestions and one in doubt (shown, not counted for "accept all", accepted in its better form, `better` with `all` refused), "dismiss all" (every one shown, also corrections and warnings, none offered again, the Glossary untouched), downloads revalidated (`Cache-Control: no-cache` with the file's ETag: 304 for the browser's current copy, the new file after it changed), and a backup without audio restored as it is and then under a new id with its series; and `library.js` in Node with a stand-in page (escaped names and titles, the English of every new message, a suggestion in doubt with its reason in words and the better form's button, "dismiss all" asking first and sending nothing when cancelled); switching the language twice over a message of several sentences; and last, Clear All keeping `temp/backups/` and taking the deleted books out of series and suggestions.

69. `test_reader_insights_and_search.py`: the reader's features (33 tests), with the stand-in Gemini of `test_book_insights_more.py` answering the new tasks with the mistakes the checks must catch. Covers: characters up to a page reading only those pages (the whole book's list untouched) and questions up to a page (the page in the prompt, nothing later sent, both answers kept and deleted one at a time, `?question=` alone still the whole-book answer); a long book's chapter overview stopping at the page; the earlier kinds' stored results still reused (their source hash unchanged); the relationship map made from a characters list made first and kept (duplicate, self and out-of-list links dropped, a label in another language blanked, fewer than two people or no links rejected, reused without requests, up to a page from characters so far); the vocabulary (only words the book has with their real page, no names, no meanings in the wrong language, one per dictionary form, the sentence each comes in, the book's own translation sent along and its words recognised, made again without it) and its CSV for Anki; previously in the series (the earlier books in order from what is stored, a synopsis made and kept for a book without one, a comic left out, a section per book required, reused without requests); the book at a glance (words, times, dialogue, names with a Greek name's forms together and without sentence openers, difficulty in English and Greek, chapter lengths, kept per file version); search in every book (accents, capitals and longer forms, phrases, pages per book, only the books asked for, comics left out, a changed translation indexed again and its old text gone, a deleted book leaving the index, the same pages without FTS5); a characters list whose sections came back in English and in Greek with Latin names keeping its Greek descriptions with Greek names, and a short book of a series keeping its recap button (`insights.js` in Node); the catalogue's first page unchanged without folders, and Series (order, numbering, the same download links), Reading now (last read first, finished books left out) and Recent; and through the API each new kind, the CSV download, questions up to a page and their deletion, the series recap (422 without a series), the stats (a comic not counted), the search with its background index, and the catalogue folders (GET and HEAD, 404s, a removed link).

   **Live check (27 Nov 2026), outside the suite:** two isolated servers from a copy of the code, with empty data. First, accounts off and real Gemini: two generated novels of one series translated (25,600 characters each); book 1's names kept, its suggestions offered; a name changed everywhere in the editor (`Χέιλ` → `Χέιηλ`) learnt; a 👥 Characters & terms list made and the EPUB with its page read back with `ebooklib` (the page after the nav, the corrected spelling); book 2 written with the corrected spelling 87 times and the old one never, its own register brought in line; its EPUB downloaded from the e-reader catalogue, a position sent and read back as KOReader does, page 8 of 12 for 60 %; a backup. Then a second server with user accounts (an administrator and two users): the backup restored by one user (books, series, position), then by another as copies of her own; neither sees the other's books, series, tasks or backups; sync by user name in any capitals, another user's or an unknown name refused alike, an app's own origin accepted and a website's refused for library changes; each user's backup holds only their books. It found the two problems fixed since: phrases and objects in the names, and the shared fingerprint map. A second round (the same day) added: the new screens in Microsoft Edge through Playwright (History tags, the series row and window, the Characters page box, Glossary suggestions, the sync password, a backup downloaded and restored through the window, the reading position in Book Insights, the English interface, a 390-pixel phone), which found the language switch failing after a joined message (`i18n.js` kept no parts of a text of several sentences, so the next switch threw and left the rest of the page untranslated; fixed, with a test); a third server with accounts on and real Gemini for an EPUB 2 book translated in place (its register kept through the format-preserving pipeline, an EPUB 2 Characters page in its `OEBPS` folder, read back by `ebooklib`) and a two-page comic (its names kept); and in review, Clear All deleting `temp/backups/` and leaving deleted books in series, positions and suggestions ("accept all" could take hidden ones), both fixed. A third review hardened what a crafted or damaged file could do: a backup's file names, languages and choices (checked live: a book named `../../../../evil_book.pdf` with a target language `../../../escape` came in as `evil_book.pdf`, Greek, standard layout, with nothing written outside the app's folders), ZIPs of too many entries, unreadable store files (kept as `.corrupt`, as the Glossary's is) and OPFs with prefixed elements. Run against the code before that review, the suite fails 9 of its tests.

70. `test_user_api_keys.py`: every user's own Gemini keys and messages about keys (26 tests). Covers: accounts off keeps the one shared pool in `config/settings.json`; with accounts on each user, administrators too, adds, sees (masked) and uses only their own keys, never another user's (a masked form sent back is dropped and resolves to the user's own key) and never a server-wide one (`config/settings.json`, `GEMINI_API_KEY`); rotation, the quota circuit breaker (also after a restart), cooldown resets and usage accounting per user; the quota monitor releasing only the user whose key is usable again; the batch queue using the keys of who queued a document, holding only that user's documents when the quota runs out (the others go on, the next document of that user is not even started), resuming them when the quota renews (at most once a minute per user) or when that user saves keys, recording `queued_by` across a restart without pausing the queue, a queue that a restart left paused going on when the quota renews while a pause by hand holds, the documents of a deleted account using the new owner's keys, and Start applying the queuer's keys; the shared pool moving once to the first administrator (audit entry); keys deleted with the account; over HTTP, users managing their own keys (settings, pool, reset, Clear All touching only their own), the shared settings refused to users, a key typed for AI Polish becoming the user's own; the 🔑 window open to everyone with its note; a key Google rejected (Google's reason from its answer, also with text after it; no key in the reason; a later limit or a reset clearing it; every key rejected: a stop that says what to do, continues once a key is saved, and a queued document waiting with that message), and in Node the window: a spent key red with a red notice once, the box listing it, a rejected key, the top bar, and the English of every new message. Also: a key that renews releases its user but leaves that user's other keys still spent or rejected marked; the users window says every user has their own keys and keeps password managers off its fields; every copy button copies over plain `http://` too (the copy command of a hidden field when the browser offers no clipboard API), tried in Node.
71. `test_paid_ai_engines.py`: the optional paid AI engines, Claude (Anthropic) and OpenAI (43 tests), with the official SDKs faked at their client class (nothing leaves the computer, nothing is charged). Covers: Gemini the default and nothing changed without a pick; a paid engine only when picked with its key; keys checked when saved, kept when sent back masked, removed when emptied (back to Gemini); keys masked on every page; per user with accounts on, never another user's, deleted with the account; a marker, never the key, for the rest of the app, comics and the free engine's stand-in on Gemini; the Claude request (Opus 5.5 by default, cached instructions, effort, no sampling parameters, refusal fallbacks on Opus / Sonnet 5.5 only, images) and the OpenAI request (instructions, input, store=False, reasoning effort, images); the cost from usage and prices, a declined or cut-off answer billed too; every error a stop with its message, never a Gemini quota stop nor a Gemini message; a missing SDK; the gateway with its own cache entries and efforts; a DOCX translation with Claude end to end and one stopped by Claude's rejection; Book Insights' stop; the queue not waiting for Gemini, per the engine each document was queued with; a queued document keeping that engine (queued for Gemini, a paid engine picked since: Gemini, free; queued for Claude, back to Gemini since: Gemini); the estimate with its cost; the endpoints (settings, the free key check, today's spend per user and in the Users window); the real cost: long-prompt prices (Haiku 5.5 above 100K, OpenAI above 272K, Opus 5.5 one price), a measured request turning a rough estimate into a measured one (ratios checked, kept across a restart, no text or key in the file), the prompt cache lowering the measured input price, a dated model name priced and measured as its model, a refusal fallback model priced and measured at its own price and never offered, the limiter per event loop, the 🧪 cost test (no key: nothing sent; one request; its cost; today's spend; a refused key) and the estimate endpoint's basis before and after it; the monthly spending limit (the month adding up, a paid request refused once it is reached and never sent, never taken for a Gemini quota stop, 0 removing it, amounts checked, past months not counted and the oldest dropped, an unreadable file kept aside, each user their own, a deleted user's gone; through the settings endpoint, in the estimate's budget left, and a translation stopped before its first paid request); and in Node the page's 💳 notes, badge, estimate (rough or measured, with the limit's warnings), spend lines, the limit field and this month's cost, what is saved, and their English.

72. `test_languages.py`: translation and audiobooks in French, German, Spanish, Italian, Portuguese and Russian (48 tests). Covers: the registry (codes, names, aliases, alphabets); recognising every language, English kept for a short or mixed text; the upload's language and AI Polish's; a book in a language BookApp does not support recognised (Dutch, Polish, Swedish, Turkish, Ukrainian, Bulgarian, Arabic, Chinese), never one of the eight, English full of Polish names, a parts list, Russian before 1918 or program code, and over HTTP refused with its message and nothing left of it, while weak evidence (English without frequent words) still loads; a book in a language turned off named in the upload's answer (and no longer once turned on); an audiobook refused in another language than its text's (409 with the text's language, nothing started), a text too short to judge read as asked; the languages a user turned on (English and Greek until they choose, at least two, per user with accounts, through the settings endpoint for every user, deleted with the account); English and Greek prompts byte for byte (fingerprint), the new languages' own; an AI translation into French and into Russian taken, an answer left in the source language or alphabet refused (the free engine translates instead), English ⇄ Greek checks unchanged; polishing a French text; the Glossary, its learning and the series' names for English ⇄ Greek only; the free engine's codes and its untranslated check; voices of every language, substitutes, preview phrases, a French audiobook with two voices and a Russian one read in full, dialogue in every language's quotation marks; an answer left in the source language refused only when clearly so (no correct Spanish, Portuguese, Italian or French translation refused); French -> Greek without the Glossary; short lines left in the original language found (not names, not the words Spanish and Portuguese share) and translated again in one request in every direction (English -> French, English -> Greek with the Greek typography after the repair, Greek -> English, DOCX/EPUB in place), a line kept on purpose staying; a Russian book in Book Insights and in the paid engines' measurements; each text's language from the text endpoint; the files' language (EPUB, bilingual, contents title, subtitle); and in Node the page's choices, a book's own language offered, the same language swapped, the audiobook's limited choice kept, the voices' labels and the 🌍 window; a language turned off asked about (yes: turned on and kept; no: the book deleted; once per language in a batch), the books not loaded listed under the queue, a language turned off never kept chosen (the target back to Greek, the source keeping the loaded book's language), the audiobook's choice following its text's language after a 409, and their English.

73. `test_voice_health.py`: whether Microsoft's neural voices still answer (9 tests). Covers: the check (a short sentence read aloud; a second voice when the first gives nothing; no answer in time), what it keeps (since when it fails, when it last worked) and when it runs next (a day; an hour while it fails); an audiobook that got no audio for any part counts as a failed check; never in the test sandbox, `BOOKAPP_VOICE_CHECK=0`; the endpoints (the banner for everyone without accounts, for administrators only with them; checking now is the administrators'); and in Node the page's banner (shown, hidden, ✕, check now).

74. `test_unreadable_font_pages.py`: pages of a digital PDF in a font without its character map, read from their picture by Gemini Vision (13 tests). Covers: finding them (4 characters or more where they matter; a stray control character in real text is not one, nor a garbled running header over a page of prose; a result of an older rule looked at again), remembered per file (another file of the same name looked at anew); reading them (the text kept next to the file and given by the parser for those pages only; a sample's own pages; a page that cannot be read keeps its readable text; a used-up quota stops the reading, not the work; no key, nothing read); the job's step; the estimate's count; a scanned PDF keeps its own reading.

75. `test_load_test_script.py`: `scripts/load_test.py` and the weekly run (6 tests). Covers: its books (DOCX made with the standard library, read by the parser, one per user); a run against a real server (rounds of 1 and 2 users, nothing failed, every book deleted); with user accounts it asks for a test user; a failure gives exit status 1; Docker's memory and CPU numbers; the workflow's weekly schedule, with the requirements as minimum versions (a pinned one would never meet a new release).

76. `test_secret_scan.py`: `scripts/secret_scan.py` (9 tests), in throwaway git repositories with keys assembled at run time (the file holds no key-shaped text). Covers: every kind of key found with its file and line and never printed whole; the tests' stand-ins left out; files that must never be committed (settings, `.env`, databases, key files) and those allowed (`.env.example`, the Glossary); the staged files only; a key removed later still found in the history with the commit that brought it, and a settings file once committed; large and binary files not read; outside a repository; annotations for GitHub Actions; the workflow running it.

77. `test_server_safeguards.py`: the server's safeguards (15 tests), with an in-process server. Covers: the limits on costly requests (which requests count and which never do, the 10-minute window per user and per kind, the message, ordinary use far below them, memory kept small, on by default and off by choice; over HTTP a 429 with Retry-After after the limit, reading never limited, uploads counted apart, off with `BOOKAPP_RATE_LIMIT=0`); error messages without paths (POSIX, Windows, network, quoted) or keys (Google, Anthropic, a URL's key), the app's own words and web addresses kept, long ones cut, in a job's error and progress line; the page's files revalidated (no-cache, 304 by ETag) and gzip-compressed (about a quarter, the same bytes once decompressed, plain for a client that does not ask) while the API, downloads, audio and the progress streams are not; search engines kept out (the header on every answer, robots.txt open before signing in and pairing, the pages' robots tag).

78. `test_catalog_updates.py`: Gemini's models and Microsoft's voices kept up to date (20 tests). Covers: model names (kind, version, stable); the first list as the starting point; a newer stable Flash or Flash-Lite tried and used first in its kind (comics too, never in the light list), other new ones only after the known ones; a model missing from two daily lists dropped (not when another key lists it) and back when listed again; lasting failures on 3 different days dropping a model, a success between them forgetting them; a model not in the plan tried again after a week; never an empty list; the key's list asked again after a day, every page, yesterday's when Google does not answer; the pipeline trying the new model first and counting its 404; voices: labels, the first list as the starting point, a new one that speaks added with a substitute of its sex, one that does not tried the next day, withdrawn ones dropped (a saved choice read by another voice), back when listed again, Athina never added, a short list a glitch, a voice refusing on 3 days dropped (never a language's last one), after a restart; a narration's voices reported; the news (models for administrators only), check now for administrators, the daily check off in the sandbox and with accounts never with a user's key; and in Node the page's notice in both languages, ✕ remembered.

79. `test_series_insights.py`: a whole series in Book Insights (24 tests), with the stand-in Gemini of `test_book_insights_more.py` answering the series' tasks. Covers: the references (`(Βιβλίο 2, σ. 45)`, a book's own `(σ. 12)` made its book's, the pages an answer cites, only those each book has, the prompt's `[[N]]` marks tidied); merging without a request (a name met again or a short form one entry, the latest book's description, the first book's spelling, a ship named both ways a term, each entry's books and first page, short forms for the Glossary; one map with a person once, a pair once with its books and the latest book's words, at most `MAX_NODES`); the summary and the synopsis from each book's account (a synopsis made and kept with a book without one, a comic left out and named, a section per book or rejected with its reason, stored and reused without requests); characters, timeline and map from each book's own (kept with each book, reused), a book without people left out, none at all `series_empty`; the series so far up to a book and page (the book being read never in the earlier books' request, its own recap kept with it) and to the end of a book; the series' language; questions (every book with its number, a limit reading only up to there, a long series by its parts with the accounts of the books read in full only, follow-ups never reading an answer from further on, one answer per question and limit, deleted one or all); the store (another user's series 404, its folder, deleted with the series), tasks of another user's series hidden (administrators see them), a series task's folder and audio URL, the request limits; through the API the analysis (a comic listed and left out, the series' numbering), the glance, every check of generate and ask, the results, PDF/TXT export and download, audio, the Glossary, questions and their deletion; and in Node the page: the series list, loading a series (the book put aside, its cards giving way, the ask box asking the series), the books and the limits, each kind with its choices, Basic Mode, questions with a limit and a follow-up, page links opening their book, deletion, export/audio/Glossary to the series, leaving it for a book or with ✕, the book's series box, the glance and the English of every new text.

80. `test_library_books.py`: 🏛️ the Library (23 tests; also the 📚 Σειρές button beside its series filter, the series window counting each series' Library books, and the Library list asked again when the window closes). Covers: a book kept byte for byte with the title, author and language it states (EPUB, DOCX, FB2, PDF; a MOBI or a damaged file keeps its name; entities never expanded), what each format allows, a format it does not keep, an empty file, the same file twice for one user (another user may have it), the limit (nothing left of a refused book), names made safe, edits, deletion with the file, the newest first, the limit's own checks, an unreadable index kept aside; with accounts over HTTP, a user's books seen, downloaded, edited and deleted by them alone (another user 404 everywhere, sign-in needed), refusals, the administrator seeing everyone's with the owner (or their own only), deleting any, setting the limit (a user 403, 0 refused), the limit refusing a user and never an administrator; a finished translation put in on request in the format asked (not another user's, not before it is finished, the same file twice refused, EPUB made on demand); from Session History, what a job can give, its original as it is with what it states, its translation, another user's job, an unknown kind, an original whose file is gone; the e-reader catalogue's Library folder, the uploaded books after the translations and the translation only in the folder, downloads and HEAD, another user's link, a wrong token; the backup with the Library (version 2, records without hashes, the files as they are), restored and the same file left out, nothing to back up refused; a backup without the Library still version 1, the entries a backup accepts; and in Node the page: a History click while the Library is open going to its panel (the original, the translation in a chosen format, only the original without a translation) and never to another tab, the other tabs as before; the Translation tab's file card putting its original in (not while it uploads); the tab loading it, buttons per format, owners for an administrator, the limit and the bar, no limit field without accounts, pages and search, uploads one by one with their messages, 🌐 / 🎧 handing a copy to the tab's own upload (a MOBI never), download, edit, delete after asking, the limit saved, a translation put in, and the English. The Library's series: what EPUB (Calibre, EPUB 3; Calibre's first) and FB2 files say of their series, numbers read (2,5 and 2.5) and refused (negative, past 9999, not a number), names alike or not (another number never); a book recognized as it comes in (a job's translation and original: the job's series and place; the very file of a job of the series under another name; a series of the owner's the EPUB names in other capitals, with its number) or only suggested (a series not there yet; a name like a series book's, at its place), never another user's series (their job's file, their job, their file name), a failure being no series; set with a decimal number, another user's series refused, cleared, a suggestion dismissed, a deleted series leaving its books in none and no suggestion pointing at it; over HTTP the series a book may go in, a suggestion taken (the series made by name), the number alone and the title alone keeping the series, another user's series 404, out of a series, an empty name making nothing, a suggestion dismissed, an administrator's new series made for the book's owner (theirs untouched) and their choice of another user's series refused, a deleted series shown as none; a job's series for its original and its translation put in; the catalogue's series folder above the books, its books by number then title, with and without the slash, HEAD, an unknown or another user's series 404; a backup keeping a book's series by name and number (no id) and a restore making it again; and in Node the series tag (decimal comma), suggestions (new or existing series, markup escaped), the series list (each series once, by number, none, a vanished series back to all, two users' series of one name with their owners), ✓ and ✕, the details form (the owner's series, a new one by name, a number with a comma, wrong numbers and an empty title or name sending nothing, out of a series, closed), 🌐 / 🎧 placing the new job in the series (the number rounded, none: the end; never another user's book, a book of no series, without a new job or switched off; the server's reason said), the switch kept in the browser; the page size (10, then 20, 50 or 100 kept in the browser, the book at the top kept in view, only the sizes offered, back to the default, offered past 10 books, none for 10 or fewer), a phone's short labels next to the long ones, the suggestion's text in one span apart from its buttons.

81. `test_gemini_outage_and_free_engine.py`: an AI translation is Gemini's, or it says it is not (40 tests), with Gemini's real failures injected (503 overloaded, per-minute 429 on every key, timeouts, a lost connection, blocked or incomplete answers, the daily limit). Covers: what is an outage and what is not; "wait" asking again after growing pauses and stopping resumable, never asking the free engine (EPUB/DOCX kept as they are, and page by page, a timed-out half included); "fallback" asking briefly, then the free engine, with the reason; a blocked batch asked again in halves; a dropped passage alone to the free engine, said; the Gemini stand-in for Google unchanged; a resumed translation still counting what the free engine did before (the checkpoint); the user's case end to end (EPUB→EPUB with AI Polish through `_run_translation`: the finished job's note, `GET /api/jobs` `note`, a resumable stop that is not a quota stop); Session History's note and the new words in Greek and English; `scripts/check_translations.py` (its counts, a cache row from before the job not counted, read-only); a digital comic's balloon polish (waited out, the drafts kept and counted, a page's failure counted, 'wait' stopping the job); AI Polish without a key said; the audiobook's AI Polish for Spoken Audio (waited out, read as written and said, a split half never hiding the daily limit, the other callers unchanged, the notes in Greek and English, two notes joined); the editor's AI Polish saying what it left as it was; a scanned book's pages and a scanned comic's balloons waiting for Gemini Vision with "wait" (Book Insights and "fallback" as before, the daily limit's own stop); the second chance before the result (a page the free engine had becomes Gemini's and leaves the note, a page left in English that the checks let through is translated, what Gemini keeps again stays and is told, the free engine's page Gemini blocks again still counted, an outage stopping it, the test keys skipping it, a page fixed in the 🧪 sample not counted again by the whole book, a page with two reasons, a page blocked again costing 3 requests at most; a paragraph handed back in English refused, asked again, else the free engine's (a short line kept on purpose still kept); a passage left out asked again alone, one left in English again to the free engine, the daily limit's passages not asked again). The older tests had asserted the silent hand-off as correct and only ever raised the daily-limit error.

All test suites pass: **`81/81 PASS`** in the full run (with the 5 network suites; `--fast` runs the other 76) on Windows 11 (Python 3.15), 11 Dec 2026, and on Linux (Ubuntu, Python 3.11) and inside the Docker image on GitHub Actions (edge-tts 7.4.2 there, 7.3.1 here: both pass). **Every feature live**, 2 Dec 2026, on isolated copies with the real Gemini keys and Microsoft's voices: 371 checks in 15 runs, all passing. Then, for the Glossary's check, the repaired short lines, the audiobook player and the checklist's safeguards: The Black Cat translated English → Greek with its suggestions checked after it, the check with real Gemini on known right and wrong Greek forms (all wrong ones marked, no right one, a Greek better form for each), headings left in English and in Greek translated again and a Latin motto kept, one book narrated with two voices (each served, 304 when unchanged), and in Chrome the page compressed (177 KB sent for 683 KB of scripts and styles) and revalidated on reload (about 300 bytes a file), the monthly limit saved from the 🔑 window in both languages, the 41st job request in 10 minutes refused with 429, robots.txt; and the daily check of models and voices with the real lists (Google: 23 text models for the keys, every model the code uses among them; Microsoft: 121 voices of the eight languages), twice a day apart with nothing dropped wrongly, and its notice in Chrome in both languages with an added voice in the voice choice; and in Chrome the user's report replayed (Russian chosen as the target, then turned off: the target back to Greek, the translation into Greek, its audiobook in the Audiobook tab with Greek and Nestoras; Russian left chosen refused with nothing started), a Dutch book refused in the Translation tab and in Book Insights, a French book with French turned off declined and then accepted, and every tab and window button opening its own tab or window and closing (38 checks): every check passing. Then a whole series in Book Insights, two English books with the real keys: its Greek summary (each book's synopsis made first and kept with it, the second request answered at once from the stored result), the English synopsis book by book, the characters (people of both books with both numbers, one only in the second), the timeline, the map, the series so far up to a page of book 2, questions (answered from book 2 with its page; up to book 1 nothing of book 2; a follow-up), PDF export, the narrated MP3, the names to the Glossary; in Chrome the series chosen in the tab (its card instead of the book's, the ask box asking the series, questions, glance and latest result shown), each book's page reference opening that book in the reader, both languages, ✕ back to a book, no script error; deleting the series deleting its results; with accounts, another user's series not found anywhere and a user without a key refused, no one else's key used (31 checks, all passing). Then, 3 Dec 2026, the 🏛️ Library and what came with it, live on isolated copies: every tab and window button (the Library's too), a real translation and its audiobook, uploads refused or asked about (39); the Library with the real keys: uploads in every format and language, what each format allows, 🌐 into the Translation tab and a real translation put back on request, 🎧 into the Audiobook tab, a Dutch book refused there, edit, delete, the e-reader catalogue, English, phone widths, and with accounts the limit, another user's books never seen and the administrator seeing and deleting everything (30); a Session History click while the Library is open (8); the Translation tab's file card at 1280, 390 and 360 px (7); Session History's pages and Hide / Show (17); the series' and the upload card's phone layouts (16): 117 checks, all passing. Then the Library's series, the same day, live in Chrome on isolated copies: a book recognized as it comes in (the very file of a job of a series under another name, at the job's place; a series the EPUB names in other capitals, with its number), suggestions (a new series the EPUB names; a name like a series book's) taken and dismissed with clicks (the new series in 📚 Σειρές too), the series list (one series by number, the books in none), the ✏️ form (a new series by name with 2,5, one of the user's), 🌐 placing the new job in the book's series at its number and the Translation tab showing it, switched off: no series, English, 390 and 360 px, the catalogue's series folder with its books numbered and downloading, a series deleted leaving its books in none and its folder gone; with accounts a book in its owner's series by name, another user's same name only suggested, another user's series refused, the administrator's form getting each owner's series and their new series made for the owner (32); the Library's checks again with the ✏️ form and a real translation (30), a Session History click (8), the file card (7): 77 checks, all passing. Found live and fixed: the form's number was a number field, which a browser whose locale writes decimals with a point empties for *2,5*, so the number was dropped without a word; it is a text field now, taking 2,5 and 2.5 and refusing anything else with a message. Then, the same day, the queue's 🏆 Maximum quality, the Library's page size, a phone's tab bar and Library cards and the footer, live with the real keys on an isolated copy (25 checks): three books queued in Chrome (a PDF and an EPUB with the box ticked, a PDF without; the PDF's line "🏆 2ο πέρασμα AI", the EPUB's "🏆 όχι σε EPUB→EPUB"), the server stopped before the start as an update does, the queue back paused with each book's setting and the box refilled, **▶️ Συνέχιση ουράς** pressed: all three translated, the 2nd pass run on the PDF (revised), skipped on the EPUB kept as EPUB (its usual rule), none on the third; 23 books in the Library, 10 a page, 20 chosen and kept after a reload, 50 on one page; the footer's Greek and English lines with their links (the Wikipedia pages not opened); at 390, 370, 360 and 320 px in the light theme the tab bar's four columns and 🔑 row, the book cards' full-width buttons with short labels, nothing past the screen; a wide screen as before. Found on the way and fixed: queued books never got the 2nd pass (the queue left it off), and nothing said that EPUB→EPUB and DOCX→DOCX skip it; on a phone the tab bar's second row started with a gap (Glossary's inline margin), the suggestion line spaced «» away from the series name, and the form's 💾 button took the whole width. Then, the same day, Gemini not answering during real translations, live on an isolated copy with the real keys, the real free engine, the queue and Chrome, Gemini's own 503 answer injected for the translation batches only (27 checks, all passing): with "wait", Gemini overloaded twice and then back, EPUB→EPUB and DOCX→PDF showed `⏳ Gemini is not answering right now … asking again in 3 s. Nothing is given to the free engine.`, then Gemini translated all of it (no note, nothing to the free engine in the log); Gemini never answering stopped the book with its own message, resumable and not a quota stop, and Resume with Gemini back finished it; with "fallback" the free engine translated and the finished book, Session History (in Greek and English) and the queue said `The free engine (Google), not Gemini, translated 100% of the text (9 passages). Gemini was not answering …`; a queued book with "wait" ended in error rather than waiting for a quota, and Retry finished it. Found by the user and fixed: "wait" covered only the daily limit, so per-minute limits on every key, overloads and timeouts handed batches to the free engine without a word; the older tests had asserted that hand-off as correct and never raised anything but the daily limit. The Black Cat: upload, preview, estimate, sample and whole translation, every format (32); every Book Insights kind in Greek, stored results reused, questions, exports, audio, glossary (30); audiobook, cover, EPUB options, series, glossary, search, e-reader link, reading sync, backup and restore (a deleted book back, none twice), queue, cancel, cleanup (55); the PDF's logo read from its picture, characters, relations, one chapter (13); the page in Chrome: the keys button, the Help's contents in both languages, a phone (33). The languages: into and out of all six, pairs, audiobooks, files, editor, queue, search, e-reader catalogue, Insights of a French and a Russian book, the page's language logic (30 + 28 + 11). The load test, the voice check, accounts in Chrome, the logo page, lines left in English, French and Russian typography (31); series names in every direction with an editor correction (8, twice); Book Insights' key ideas, study guide answers, follow-ups and page links (10); the unsupported-language warning (12); per-user Gemini keys and their messages (55 + 20 + 3). Live findings fixed on the way: a one-chapter account whose paragraphs all opened with '## ' came out empty (39 characters); a series' corrected spelling was ignored once (the prompt now says it is mandatory). Earlier: **`72/72 PASS`** in the full run (with the 5 network suites; `--fast` runs the other 67) on Windows 11 (Python 3.15), 1 Dec 2026. Live checks with the real Gemini keys passed the same day, each on an isolated copy: The Black Cat (Poe) translated into all six new languages, from each of them (French → Greek, Russian → English, German → English, Spanish → French, Italian → Greek, Portuguese → Russian), with AI Polish, Maximum quality, the free engine, a DOCX translated in place, the queue, search, the e-reader catalogue and Book Insights of a French book and of a Russian one in Basic mode, audiobooks in all six with their own voices, English → Greek as before (its Glossary names, a Greek audiobook) (58 checks); the page in Chrome on a computer and a phone: the 🌍 window, a French upload in Basic and Advanced mode, a French book in an English → Greek batch, a French translation reopened in the Audiobook tab, a Russian book there (26); every user's own keys (55 checks); the real upgrade, a `git clone` of the version before own keys set up with the setup code and then `git pull` (38); 20 users at once (33); a key whose every model reached its daily limit, met through Google's own refusals (13); the key messages at phone width, 390 and 360 px, Greek and English (60); the users window over plain `http://` on a server name (12); and the optional paid engines (26): the real Anthropic and OpenAI APIs with keys that do not exist (refused before any work, nothing charged: the key check, the 🧪 cost test, a translation and a question stop with the company's own reason, never Google's), and in headless Chrome with Claude's answers faked in the server: the 🔑 engine section, the 💳 notes, badge and estimate, the cost test asking first with its price and turning the estimate from rough to measured, the cost after a job, the phone width and the editor in the light theme. Every user's own Gemini keys were also checked live (a copy of the app with accounts on, a shared key in `config/settings.json`, an administrator and a user, driven in headless Chrome): the shared key became the administrator's own and left `config/settings.json`; the user saw the 🔑 window with its note (in Greek and English), none of the administrator's keys, saved a key of their own, and the administrator did not see it. The reader's features were also tested live (a copy of the app, the real Gemini keys, Blindsight and two Greek documents, driven in headless Chrome); what those tests found is fixed and covered by suite 69. The full run last passed on Linux (Ubuntu 20.04 under WSL, Python 3.11, bsdtar instead of 7-Zip) at 62 suites.


### Live checks (`tests/live/`)

Last run: 11 Dec 2026, **core 47/47, accounts 31/31** (after the UI/UX pass); 9 Dec 2026, **features 35/35, visual 17/17, languages 30/30, upgrade 13/13** (Windows 11, the real Gemini, Google's free engine and Microsoft's voices).

The suites above replace Gemini, Google's free engine and Microsoft's voices with stand-ins. The live checks use the
real ones, on a real server and the real page in headless Chrome, so they also catch what stand-ins cannot (real
answers, timing, the layout, a real upgrade). They use the daily allowance of the keys in `config/settings.json`
(never printed), so they are not part of `run_all_tests.py`; each runs on an isolated copy of the project (in the
system's temp folder, or `BOOKAPP_LIVE_WORK`), deleted at the end. The project's data, settings and running server
are never touched.

```bash
python tests/live/run_live.py                 # all of them (a few minutes)
python tests/live/run_live.py core upgrade    # only these: core, accounts, features, visual, languages, upgrade
```

* **core** (no user accounts): translations with the free engine, with AI page by page (DOCX → PDF) and in place
  (EPUB → EPUB); the second chance (a passage Gemini blocks on its first attempt, a paragraph handed back in English:
  `tests/live/inject.py` changes Gemini's answers inside the server); an audiobook with Microsoft's voices; Session
  History and the downloads; 💾 Storage and the cache's cleanup; the e-reader catalogue (translations and Library,
  the Library only, a Library book's download); reading-position sync; Cancel; the page in Greek and English and at
  phone width (the four tabs in one row, the top bar's icons in one row, the upload card on the first screen, Session
  History in the page's language), with no script errors.
* **accounts** (`BOOKAPP_AUTH=1`): an administrator made with `python -m backend.auth create-admin`, two users who
  choose their own passwords; a user's own Gemini key that no other user nor the administrator sees or uses; each
  user's books and catalogue (and its choice); 💾 Storage for administrators only; the page for a user and for an
  administrator.
* **features**: the batch queue (three books, one with the 🏆 2nd AI pass, which must end `revised` or `verified_clean`) and its ZIP; the bilingual edition (EPUB, PDF, DOCX); Book Insights (the analysis, the book at a glance, a summary in Greek, a question answered from the book, a PDF export); the series' Book Insights (a series of two books, its summary); a backup restored into another server (the books there, a translation downloading); the Claude and OpenAI keys checked with keys that do not exist (the companies refuse them: nothing is charged, and their reason never holds the key) and the 🔑 window's engine choice with its cost warning. The books are two short stories written for the checks (`tests/live/livebooks.py`).
* **visual**: a scanned book (page images of printed text, read by Gemini Vision, then translated), a digital comic (real text in its balloons) and a scanned comic (balloons in a picture), drawn by the check itself; each must end with every balloon in Greek in its PDF, and the comics also download as CBZ and EPUB.
* **languages**: all eight languages turned on; English into French, German, Spanish, Italian, Portuguese and Russian by AI, each recognised in its language and with its typography (French spaces and « », Russian « »); a French and a German book recognised at upload and translated into Greek and English; an audiobook in German.
* **upgrade**: a git checkout at an older version used for a real AI translation, then `git pull` to today's version
  (the working tree, committed in a throw-away clone) and a restart: the job, its files and the cache come through
  (the cache gets `last_used`), `git status` stays clean, and translating again reuses the cache.

Logs and screenshots: `<temp>/bookapp-live/logs` and `/shots`. Chrome is found where it is installed (or `CHROME`).

### Tests on Linux (GitHub Actions)

BookApp is developed on Windows and runs on Linux in its Docker image. `.github/workflows/tests.yml` runs on every push
to `master` and every pull request (and by hand: *Actions → Tests on Linux → Run workflow*), with no API keys and no
paid service. It also runs **once a week, on Monday at 05:00 UTC**, with nothing changed: `requirements.txt` gives
minimum versions, so each run installs the latest releases (and the image's latest Python 3.11), and a release that
breaks something (edge-tts 7.4 reported a cut stream its own way) turns the run red before the server is rebuilt with
it. GitHub emails a failed scheduled run to whoever last changed the schedule in the workflow file, and pauses the
schedule after 60 days without any activity in the repository (*Actions → Tests on Linux → Enable workflow* turns it
back on).

* **secrets:** `scripts/secret_scan.py --history` over every version of every file (the whole history is checked
  out): no key, no secret, no settings or database file. Its findings are annotations on the run's page.
* **linux:** the full suite on Ubuntu with Python 3.11 (the image's), Node.js (the page tests) and the image's packages
  (FFmpeg, bsdtar, DejaVu and Liberation fonts).
* **docker:** builds the image, runs the full suite inside it, then starts it as docker-compose does (`data`, `config`,
  `temp` mounted) and checks that it answers, serves the page and copes with 1 and 3 users at once
  (`scripts/load_test.py` inside the container, with its memory measured).

The result is on the repository's *Actions* tab and as the badge at the top of the README. A red run names the failing
suite; its log is under the job's *Test suite* step.

---

## 7. Technical Troubleshooting

| Symptom | Probable Cause | Resolution |
|---|---|---|
| **Question mark symbols (`[?]`) in DOCX bullets** | Non-standard Private Use Area (PUA) characters from Wingdings/Symbol fonts in source file. | Fully resolved: Backend converts PUA glyphs into standard Unicode bullets (`•`) and applies native Word `List Bullet` paragraph styling. |
| **Gemini refusals on dark/mature fiction (`PROHIBITED_CONTENT` / `SAFETY`)** | Content safety filters triggered by fictional violence, horror, or mature themes. | Fully resolved: `ai_polisher.py` sets `BLOCK_NONE` thresholds and catches `PROHIBITED_CONTENT` / `SAFETY` finish reasons instantly with `_ContentBlockedError`. Bypasses candidate model looping and executes recursive page/paragraph bisection, using Google Translate fallback only for the isolated flagged paragraph while keeping 99%+ of the book in full Gemini Flash. |
| **Download button serves original format instead of newly selected format** | Download endpoint was not receiving dynamic format parameter. | Fully resolved: `GET /api/download/{job_id}?format=pdf|docx|epub|txt|cbz|cbr` dynamically converts and serves any file on demand. The UI embeds instant 1-click download pills (`PDF`, `DOCX`, `EPUB`, `TXT`) directly in the result card. |
| **HTTP 404 on download (`Job not found`)** | Server reboot with loss of in-memory dictionary state. | Fully resolved: Jobs persist in SQLite (`data/bookapp.db`) and `job_manager.py` automatically recovers output files from disk. |
| **`NoAudioReceived` error during audiobook generation** | Edge-TTS voice dictionary gaps on complex technical acronyms. | Fully resolved: Primary default voice set to **Nestoras** with automatic fallback handling. |
| **🔇 banner: Microsoft's voices do not answer** | Microsoft's service is down, or changed so that this edge-tts no longer works. | Wait a few hours, then **🔄 Check now**; if it lasts, update edge-tts: [Microsoft Voices](#microsoft-voices-daily-check--updating-edge-tts). |
| **A PDF's title page or logo loses words** | Text in a font without its character map (glyph numbers) is left out. | With AI the pages are read from their picture first (Gemini Vision); without a key the readable text stays as before. |
| **The player plays the earlier voice after a book was narrated again with another one** | The player's address was the same for every audiobook of the book, and the browser played the copy it already had (the download was right). | Fixed: each audiobook of a book is played and downloaded from an address of its own (`&v=` its time), and downloads are sent with `Cache-Control: no-cache` and their ETag, so a browser checks for a newer file (304 when its copy is current). After updating, reload the page once (**🔄**). |
| **Progress bar stays at 0%** | Proxy server or firewall is buffering Server-Sent Events (SSE). | Ensure `proxy_buffering off;` and `proxy_read_timeout 86400s;` are configured in Nginx. |
| **Scanned PDFs / Graphic Novels have no extracted text** | Document consists purely of bitmap artwork without vector text. | Fully resolved: `detect_is_graphic_novel()` auto-detects scanned PDFs on upload, locks the UI to comic formats, and routes pages to **Gemini Vision AI** workers with opaque background fill and comic lettering. A scanned PDF chosen as a **Book** (`read_scanned_text`) has its page text read by Gemini Vision first (`backend/scan_reader.py`) and is then translated as text; audiobooks and Book Insights read it too when needed. As a **Comic** it takes the Vision balloon path. Both need a Gemini key: `translate_comic_document` refuses image-only pages without one, and `_read_scanned_book` stops with a message. |
| **HTTP 429 rate limit during translation** | Temporary Google GTX rate limit on heavy batch translation. | Fully resolved: `translator.py` features a **20s 429 Circuit Breaker**, fallback to MyMemory, and **automatic failover to Gemini Flash**. Single-Pass AI Polish also bypasses Google Translate entirely. |
| **Claude or OpenAI: "needs the Python package «anthropic»" (or «openai»)** | The server was updated without installing the new requirements. | Docker: `docker compose up -d --build`. Without Docker: `pip install -r requirements.txt` in BookApp's virtual environment, then restart. |
| **Claude or OpenAI: a job stops with 💳 no credit / ⏳ a limit / ❌ key rejected** | The user's own account with that company: no credit left, a spending or request limit, or a key that was revoked. BookApp does not retry by itself (each retry would cost). | The user adds credit, raises the limit or replaces the key in 🔑, then starts the job again; or picks ✨ Gemini (free). |
| **Queue stalls on Gemini Free Tier daily quota limit** | Used up Google's free daily allowance, which is set per model and can be small (e.g. 20 requests/day for `gemini-3.5-flash`). | Fully resolved: `ai_polisher.py` implements a **Gemini Daily Quota Circuit Breaker** (`DailyQuotaExhaustedError`, `get_gemini_quota_info`). It fails fast in <1ms without sleeping over candidate models. The **Multi-Key Pool** automatically rotates to backup keys (Slots 2–4). When all keys are exhausted, `wait` mode pauses safely at disk checkpoint while `fallback` mode continues with free engines. |
| **Slow AI Polish or timeouts on large books** | Low concurrency, sleep inside semaphore, or hidden thinking token overhead in Gemini 2.5 Flash. | Fully resolved: Upgraded to **5 parallel workers** (`Semaphore(5)`), `thinkingBudget: 0`, HTTP keep-alive connection pooling, and smart multi-page batching, achieving **4x–8x acceleration**. |
| **M4B download returns HTTP 501** | No FFmpeg is available. | Run `pip install -r requirements.txt` in BookApp's virtual environment, then restart. |
| **Saving in the Editor returns HTTP 409** | The document is open in another program, or the edit can't be placed in the format-preserved file safely. | Close the file and retry, or edit the downloaded document directly. Nothing was changed. |
| **Cover image downloaded instead of book document** | `cover_image.jpg` was erroneously selected during job recovery. | Fully resolved: Image formats (`.jpg`, `.png`, `.webp`) are strictly excluded from document download candidates. |
| **Lost front matter on initial PDF pages (Table of Contents, Dedication, Prologue)** | Legacy block-level header filtering discarded entire text blocks containing header lines. | Fully resolved: `_clean_page_blocks` filters headers strictly on a line-by-line basis, keeping 100% of front matter text intact. |
| **Garbage such as ``7^WYS`f7Taa]e`` in a translation, its audiobook or search (a PDF's logo or title)** | The PDF draws that text in a font embedded without its character map (Windows' printer driver names them `MSTT31…`): its characters are glyph numbers, not letters. | Fully resolved: `parsers._glyph_coded_fonts` leaves out a page's fonts whose text is 5 % or more control characters (glyph 3 is the space; real text never holds them), also on a page that holds nothing else; a stray control character in real text keeps it (live finding, The Black Cat from Elegant Ebooks). Upload the PDF again to translate it without the garbage. |
| **Audiobook voice stumbles on foreign names** | Neural Greek voice reads Latin characters letter-by-letter. | Fully resolved: Enable **AI Polish for Spoken Audio (style="audiobook")**, which phonetically transcribes names into Greek (`Keeton` ➔ `Κίτον`) and fully writes out numbers and acronyms. |
| **Empty white speech balloons in Graphic Novels** | Dense Greek translations did not fit within `5.0pt` with `insert_textbox` and were silently omitted. | Fully resolved: Two-pass renderer (`_plan_balloon_layout` + `_draw_planned_balloon_text`) draws all inpainting backgrounds first, then renders centered text scaling down to `3.0pt` with `Arial Narrow` fallback. |
