# Xhamia Pirok — management app (context for Claude Code)

Django app that runs the finances of the Pirok mosque (North Macedonia): ~1150 member households
("shtëpi"), yearly membership fees (antarësia), cemetery fees (varrezat), donations to the mosque fund
(fondi), expenses (harxhimet), invoices, SMS/email notices and debt letters. It replaced the old
"Masjid Manager" web app; the staff are used to that app's screens, so the "Puna e përditshme" pages
mimic it on purpose.

## Working with the user
- The user (admin of the app, not a professional developer) writes in **Albanian, often without
  diacritics** — always answer in Albanian, short and step by step. Code identifiers, comments,
  templates and UI text are in Albanian too; keep that style (e.g. `shtepia`, `pagesat`, `borxhi`).
- Workflow for every change: implement → run the full test suite → commit → push to GitHub →
  give the **full deploy block** below (never just `git pull`).
- The GitHub repo is **PUBLIC**: never commit names, phone numbers, emails of members, PDFs,
  Excel/CSV data files, `db.sqlite3`, passwords or API keys. Member data lives only in the
  production DB and in local data files outside the repo; imports go through upload pages in the app.
- Production data is on PythonAnywhere. The local `db.sqlite3` is only a copy (e.g. restored from a
  backup) — analysis done locally is indicative; real corrections are made through app pages
  (preview first, then the user confirms).
- Don't guess about payment status: payments registered in the app always win over old notebooks /
  imported lists.

## Deploy (PythonAnywhere free tier, account `xhamiapirok`)
Project in `~/xhamia-pirok`, plain venv inside it. After pushing, give the user exactly:
```bash
cd ~/xhamia-pirok
source venv/bin/activate
git pull
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check
deactivate
```
…then **Web tab → green Reload** (the app does not reload on its own). Tell them to run the lines
one by one (pasting the block several times once froze the console; fix = close it under Consoles
and open a new Bash console). Free tier: requests must be fast — avoid heavy work per request
(e.g. xhtml2pdf took 68 s for 1150 rows; large PDFs are built with reportlab directly).

## Stack and commands
- Django 5.2, SQLite, Python 3.10 on the server (local is 3.13!): no 3.12+ f-string syntax — no `\` and no
  same-type quotes inside `{…}` of an f-string; no 3.11+ APIs (`datetime.UTC`, `tomllib`, `StrEnum`). A SyntaxError
  only shows on the server as "Something went wrong" (error log on the Web tab). `requirements.txt` is **UTF-16 encoded** — edit it
  with an encoding-aware script, not with plain `echo >>`.
- PDF: xhtml2pdf (invoices, letters) and reportlab (big tables); Excel: openpyxl; Word: python-docx;
  PDF reading: pypdf.
- Windows dev machine: run commands with `venv/Scripts/python.exe manage.py …`; use
  `PYTHONIOENCODING=utf-8` when printing Albanian text. PDF font warnings in tests on Windows are harmless.
- Tests: `venv/Scripts/python.exe manage.py test xhamia` (all must pass before commit; ~2–3 min).
  Since Dec 2026 Windows Smart App Control blocks `python-bidi`'s compiled .pyd (ImportError "Application Control
  policy"): run tests with a stub package on PYTHONPATH (a `bidi/__init__.py` with `get_display(s, *a, **k): return s`,
  kept outside the repo). Do not weaken the OS policy; the Linux server is unaffected.
- Management commands: `backup_automatik [--email]`, `rikthe_backup <zip> --po`, `fillo_nga_zero --po`,
  `llogarite_stafit`, `vendos_kategorite [--provo]`.

## Domain rules (important)
- **Roles** (`ProfilStafi.rol`): ADMIN, STAF (may register payments if allowed), MONITORUES (view only).
  Helpers in views: `është_admin`, `mund_shikoje`, `mund_regjistrojë`.
  MONITORUES = "vetëm shikim" (imam, council chairman, every new staff member — default role): `MonitoruesMiddleware`
  in `xhamia/middleware.py` allows only `FAQET_E_MONITORUESIT` (Puna: Antarësia, hyrëse, dalëse · Dashboard: Antarësia,
  Fondi, Varrezat, Buxheti · Shtëpitë & pagesat lists/details/invoices · Blloqet e Myftinisë incl. the yearly Muftiate
  overview + document) and blocks every POST; sidebar hides the rest. A deputy with full rights = another ADMIN account
  (every payment is saved with its own `arktar`).
- **House accounts** (username `sh####`, `ProfilShtepi`): `xhamia/middleware.py` restricts them to the
  house portal and their own invoice PDFs only — keep this whitelist tight (it was a real security bug).
- **Membership status** of a house = registered payments (`PagesaAntaresia`, each covers `viti..viti_deri`)
  + historical fields `viti_fillimit_antaresise` (debt counted from this year) and `paguar_deri_viti`
  (paid up to this year, from imports/notebooks). Central logic: `xhamia/gjendja.py`
  (`gjendja_e_shtepive`) and `_tabela_vjetore` in `views.py`.
- Minimum tariff: 50 € for past years, 70 € for the current year (`KonfigurimiSistemit`).
- Category with yearly amount 0 € (e.g. "E Liruar") = **gratis**: no membership debt, no letters.
- **House categories 1–4** (`xhamia/kategorite.py`): `Kategoria.shuma_vjetore` (€) + `shuma_vjetore_mkd` (den)
  are thresholds; categories with amount > 0 are numbered 1.. from the highest. A year's payment gets the
  highest category whose threshold it reaches (7000 den → 1, 4999 den / 79 € → 4); mixed €+den counts
  `eur/kufiri_eur + den/kufiri_den ≥ 1`. Defaults: 120/7000, 100/6000, 80/5000, 70/4000.
  `caktoje_nga_pagesa` runs after every new membership payment: sets `kategoria_pageses` and changes the
  house's category (also from "E Liruar") only if the payment covers its latest paid year (old-debt payments
  don't lower it). Houses known only from history (`paguar_deri_viti`, no amount) are set by hand in the
  Antarësia list (Kategoria column, admin only). One-off fill: `python manage.py vendos_kategorite [--provo]`.
- **Membership payments** can be in two currencies — in the form it is the 5th choice "Euro + Denar"
  (`EURO_DENAR='EUR_MKD'` → saved as `monedha='EUR'` + `monedha_2='MKD'`/`shuma_monedhe_2`, e.g. 150 € + 3.700 den;
  the Muftiate accepts only € and den; CHF/$ are exchanged and recorded in den;
  `shuma_mkd`/`shuma_paguar` hold the total) and can store an amount per year in `vitet_shumat`
  (`{"2024": {"EUR": "50", "MKD": "1233"}}`, totals must match; empty = equal split) — see
  `PagesaAntaresia.shumat_e_viteve()`, UI in `static/js/vitet_shumat.js`
  (years pre-filled with the tariffs, the user edits; the totals above are filled from the years).
- Cemetery fee is obligatory only from **2027** (`viti_fillimit_varrezave` default 2027).
- **Invoices**: paper receipt books from the Muftiate — `blloku` (4 digits) + `nr_fatures` (6 digits),
  shown as "Bllok 1100 nr 046386"; unique together; `sugjero_faturen` suggests the next one.
- **Money**: payments in MKD/EUR/CHF/USD (`MonedhaMixin`), always also stored in € (`FUSHA_EUR`); every conversion
  uses the rates in `KonfigurimiSistemit` (page "⚙️ SMS & Email"), which are the exchange-office BUYING rates;
  display with `formato_shumen` ("75.000 den", "69,92 €").
- Every new payment automatically emails the invoice ONLY to the official addresses (`EMAILET_ZYRTARE`:
  xhamia, kryetari i këshillit, imami) — staff personal emails never receive it (field removed); the payer
  gets email/SMS only via buttons on the payment page.
- **SMS** via SMSGate ("SMS Gateway for Android", api.sms-gate.app — on PythonAnywhere's whitelist),
  sent from the mosque's phone. Credentials, SIM choice and the Gmail app password are entered in the
  app page "⚙️ SMS & Email" (`KonfigurimiSistemit`), not in files. For SMS failures, read the gateway's
  per-message error (the app shows "SMSGate e refuzoi (…)").
- Names: `emri_kryefamiljarit` + `emri_prindit` + `mbiemri_kryefamiljarit` (`emri_i_plote`). Searches
  normalize ë→e, ç→c and highlight matches.

## Main parts (where to look)
- Sidebar (`templates/base.html`) is grouped by task, each group collapsible (state in localStorage, the group of the
  active page always open): Puna e përditshme · Shtëpitë & pagesat · Blloqet e Myftinisë · Fletoret & raportet ·
  Dashboard (analiza, + Power BI) · Njoftimet & borxhi · Administrata. Keep the role checks when moving links.
- Payment lists (Pagesat hyrëse, Pagesat antarësia/fondi/varrezat) are ordered **block by block** (blocks in the order
  they were first used, invoice nr ascending inside; `xhamia/renditja.py` `sipas_bllokut`) with a separator row
  "📦 Blloku X · nr a–b · N pagesa"; `?rendi=data` gives the old newest-first order. Display only.
- **Evidenca e personave** dashboard (`dashboard/personat/`, `xhamia/personat.py`, not for MONITORUES): houses with
  phone / valid SMS number (`sms.normalizo_numrin`) / email / none, portal accounts, sporadic contacts, phone country
  prefixes, categories, how debtors (2+ years) can be reached, and fix-lists (ABC + Excel): no contact, no phone,
  no email, invalid phone, shared phone/email, no parent name, no category.
- Houses are shown in **Albanian ABC order** (emri, prindi, mbiemri; `fletorja.rendit_abc`) in the Antarësia list,
  Shtëpitë list and the house select of payment forms (label "Emri Prindi Mbiemri — #0589"), not by number.
- `xhamia/views.py` — most pages (houses, payments, dashboards, letters, backup, SMS…).
- `xhamia/views_puna.py` — "Puna e përditshme": Antarësia list (the user's main screen, speed matters: search →
  + (or Enter when one row is left) opens a small dialog with ✏️ Edito, 📋 Antarësia, 🤲 Fondi, ⚰️ Varrezat, 🏠 Kartela;
  each link carries `next=<list ?q=…&hap=<pk>>`, so after saving the list reopens the same house's dialog with the
  "U regjistrua … Hap pagesën" banner. Forms opened with `next` load only that house in the select
  (`_vetem_shtepia_e_zgjedhur`); GZipMiddleware shrinks the 1 MB list to ~50 KB. Kategoria column) and "Paguar deri"
  column, Pagesat hyrëse/dalëse, Llojet e pagesave (`LlojiPageses`), Fletorja, Evidenca.
  Speed: the 1150 table rows are built in Python (`views_puna._rreshtat_e_listes`, same HTML as the old template loop,
  ~3.5× faster) and the house `<select>` of payment forms renders its options directly (`ZgjedhjaShtepise.render`);
  keep them in sync with the template/JS when changing columns. PythonAnywhere free = 1 web worker, so "send after the
  response" does not help; staff emails stay synchronous with `EMAIL_TIMEOUT = 10`.
- House ledger downloads (Word print / PDF / Excel, `fletorja.plotëso_qelizat`): Albanian alphabet order
  (`celesi_shqip`), columns Nr · Emri · Prindi · Mbiemri · Kat. · Borxh (unpaid years before the first column, '/' none)
  · years (payment category, else house category, else '+'; blank unpaid). The old Paguar/Borxh PDF is kept as
  `fletorja/krahasim/` because `lexo_fletoren` reads that format.
- `xhamia/raporti.py` — register (Antarësia/Fondi/Varrezat): block, month, quarter, cumulative 3/6/9 months, year;
  `statistika_vjetore` month-by-month table; Excel (+ "Statistika" sheet) and PDF.
- Block ledger (`regjistri/blloku/`, `raporti.fletorja_e_bllokut`): one invoice block of ONE type (Antarësia or
  Varrezat — handed to the Muftiate block by block), sorted by invoice nr, totals den/€, missing numbers; PDF/Excel.
- Fund ledger (`regjistri/fondi/`, `xhamia/fondi.py`): any period via `?periudha=m|t|g|v|sh&viti=&nr=&viti_nga=`
  (month, quarter, half-year, year, several years; old `?muaji=` links still work) → `fondi.periudha()`: opening balance,
  income (PagesaFondi) / expenses (Harxhimi burimi=FONDI), balance, closing per currency + €, zekat; month-by-month table
  (year view with cumulative 3/6/9), income per invoice block, income/expenses by type ("për çka"), and per month the
  detail with incomes block by block (separator rows, `renditja.sipas_bllokut`). `pdf_periudhe` / `excel_periudhe`.
- **Muftiate yearly account** (`LlogariaMyftinise`, one per year: salaries + contributions of the hoxhas in den + scanned
  document in MEDIA faturat/myftinia/, served by `dokumenti_myftinise`): admin enters it on the blocks page (Antarësia);
  "Pasqyra e vitit me Myftininë" shows collected → delivered den → 5% returned → salaries/contributions; also in the
  yearly blocks PDF.
- **Expenses (daljet)**: `Harxhimi.nr_fatures` is the yearly voucher number "43/26" (`Harxhimi.nr_i_radhes(viti)`,
  restarts at 1/27; blloku no longer used), `marresi` (firm / person, required), `qyteti`, `llogaria`; A4 voucher
  "ARKA TË PAGUAJË" (`xhamia/fletepagesa.py`, amount in words via `xhamia/fjalet.py`), with signatures and stamp
  place; the supplier's fiscal invoice is stapled to it. Fund ledger year view has cumulative 3/6/9-month rows.
- **Scanned invoices** of expenses: `Harxhimi.dokumenti` FileField in MEDIA_ROOT/faturat/<year>/ (NOT in the DB),
  served only to staff by `dokumenti_harxhimit`; `xhamia/dokumentet.py`: PDF ≤ 3 MB, photos re-encoded to JPG ≤ 1800 px;
  Backup page shows used space vs the ~512 MB free-tier quota, a per-year ZIP and "remove from server" (record stays).
  Files are not in the JSON backup. Deleting/replacing an expense deletes its file.
- **Kasafortat** (`kasafortat/`, `xhamia/kasafortat.py`, `views_kasafortat.py`): donation safes, not houses (one profile:
  the money of both safes is counted together). Each opening (`HapjaKasafortes`, yearly nr 1/26, who counted) = ONE
  `PagesaFondi` = one invoice (type "Kasaforta", FK `hapja`, no surname), also with several currencies: the first in
  `monedha`/`shuma_monedhe`, the rest in JSON `monedha_te_tjera` (read via `shumat_sipas_monedhes()` / `pjeset()`;
  `shuma` and `shuma_mkd` = total). The form pre-fills the current fund block + next nr; blank = internal `KAS-26-01`.
  Admin edits at `?hapja=<pk>` (the normal fund edit redirects there; old values noted in `shenime`). Printable minutes.
- **Zekati**: `PagesaFondi.eshte_zekat` (auto for type "Zeqati") and `Harxhimi.nga_zekati`
  — money dedicated to the mekteb (Qur'ans, pupils); the fund ledger shows the zekat balance and "Fondi i lirë" separately.
- **Njoftime & Urime** (`njoftime/`, `xhamia/njoftimet.py`, model `Njoftim`, admin only): one SMS to every active house
  phone or one email (optional inline photo, recipients in BCC) to every email, deduplicated; test send first; sent in
  waves (200 SMS via `sms.dergo_sms_shumeve`, 20 numbers per SMSGate request / 100 emails, Gmail ~450/day);
  `Njoftim.derguar` remembers who got it so "Vazhdo dërgimin" never sends twice.
- Admin can correct a membership payment (`ndrysho_pagese_antaresia`, e.g. 4300 den → 50 € + 1300 den): same form,
  no new email, old amount noted in `shenime`, category recomputed.
- Admin can also correct a fund donation (`ndrysho_pagese_fondi`: block/nr, house, type, zekat, name, phone, amount,
  date; old values noted in `shenime`); type "Zeqati" always sets `eshte_zekat`.
- **Spoiled invoices** (`FaturaEPrishur`, lloji antaresia/varrezat/fondi): marked on the block ledger page (one nr or a
  range ≤ 100); shown in red as "E PRISHUR" (screen/PDF/Excel), not counted as missing; payment forms refuse that number
  (`ShumaMonedhaMixin.clean`).
- **Dashboards Antarësia + Fondi** (interactive, Power BI style): the server sends compact facts
  (`analiza.faktet_antaresia/faktet_fondi`, no names for membership) in a `json_script`; `static/js/bi.js` (shared parts:
  slicers, KPI + sparkline, gauge, heat matrix, treemap, ranked bars, 100% bar, tooltip, Chart.js defaults, selective labels)
  + `dashboard_antaresia.js` / `dashboard_fondi.js` filter in the browser (year, months, currency, category / type, zekat)
  with cross-filter clicks; `static/css/bi.css`. Validated palette (blue #2a78d6, orange #eb6834, aqua…), one y-axis only,
  previous year in gray. Fund: income vs expenses, balance "bridge" (waterfall), types treemap, expenses, top donors, zekat.
- **Muftiate blocks** (`BllokuFaturave`, page `blloqet/`, `xhamia/blloqet.py`): yearly list like the paper report
  handed to the Muftiate ("Bloki Nr. X data <taken> (<handed in>)", antar, den, €, total). Per block: date taken / handed in,
  figures "sipas listës" (whole block, incl. before the app; imported from Excel with preview → confirm) kept SEPARATE from
  payments registered in the app ("para aplikacionit" = list − app); stats (total, members, €/member, days to fill a block,
  year vs year), yearly coverage table, PDF (+ payments of each block) / Excel. The Excel with the 2025/2026 lists lives
  outside the repo (user's Desktop folder `xhamiapirok`). Coverage stats rule: a house that paid a later year counts as
  paid for all earlier years (`analiza.antaresia` mbulimi).
- **Block pages** (one view `blloqet_faqja(pamja=…)`, templates `dashboard/blloqet/<pamja>.html` extending `baza.html` with
  tabs, CSS `static/css/blloqet.css`): `blloqet/` Në dorë (mbushur / perdorim / rezerve columns) · `blloqet/i-ri/` new block,
  phone-first (type tiles, big nr input, dedikimi `qellimi` chips, "Ruaj dhe shëno edhe një") · `blloqet/lista/` yearly list
  like the paper (+ Muftiate overview) · `blloqet/arkivi/` every block as a card with client-side search/filters → block page
  with its payments · `blloqet/statistika/` · `blloqet/plotesimi/` paper figures + Excel import. POSTs/exports work on any
  of them. Monitorues: dore, lista, arkivi, statistika only. Block type **'fond'** = fund block taken without knowing its
  use: suggested to both fund and cemetery payment forms (`blloku_i_radhes`), becomes 'fondi' or 'varrezat' with its first
  payment (`models._krijo_bllokun`); fund/cemetery/fond share one number series (duplicate check in `BllokMarrjaForm`).
- **Block life cycle** (`blloqet.gjendja`): taken → "rezerve" (registered with lloji, nr, first/last invoice nr, date
  taken) → "perdorim" (has app payments) → "mbushur" (all numbers in range used/spoiled, or closed by hand) → "dorezuar"
  (date handed in + den from exchanging the € + total den handed in + 5% returned, page `blloqet/<pk>/`). A block is
  auto-created (post_save) when the first payment uses a new block nr. Payment forms suggest the next reserve block when
  the current one is full; the payment message announces "Blloku X u mbush … Pagesa e radhës: blloku Y". Year of the list =
  `viti` if typed (old imported lists) else year of handing in (undelivered → current year). Block PDF ("Evidenca për
  Myftininë", `raporti.blloku_pdf`) ends with totals den / € for exchange, exchange/5% lines and signatures.
  Only **Antarësia** money goes to the Muftiate: **Fondi and Varrezat blocks** are handed in empty, the money stays in the
  mosque → their block page/PDF is an internal record for the council (no exchange/5%, signatures Arkëtari / Kryetari).
  Block page shows years paid in the block and, once the € exchange is entered, the total in den.
- Antarësia list (Puna e përditshme) has a **Borxh** column (years + €), a "Borxh 1+/2+/3+/5+ vite" filter and
  "📄 Word: borxhlinjtë" (`borxhlinjte_word`: full name "Emri Prindi Mbiemri", phone, paid up to, years, debt).
- **Power BI** (`xhamia/powerbi.py`, page `powerbi/`, admin): CSV tables (shtepite, antaresia, antaresia_vitet, fondi,
  varrezat, harxhimet) at `powerbi/<name>.csv?celesi=…`, no login but secret key `KonfigurimiSistemit.celesi_powerbi`
  (create / regenerate / close); no phones/emails in them.
- `xhamia/fletorja.py` — membership ledger: build rows, read a ledger PDF, compare with the app
  (`krahaso`: corrections / conflicts with old debt / name suggestions), apply chosen fixes.
- `xhamia/word.py` — Word documents: ledger (A4) and "Informim" debt letters (2 per A4 page).
- `xhamia/evidenca.py` — statistics by first letter of the name (A, B, … I-Y, L-LL, SH, XH, Z):
  members / paid / unpaid / gratis per chosen year, PDF.
- `xhamia/letrat.py` — debt letter texts and selection: "at least N years" or exact year counts chosen as boxes
  (`vite` = e.g. 1 only, or 2+3+4; 10 = 10+, `perputhet`). Word letters (2 per A4, fixed 13.6 cm frames) use 13 pt text,
  11.5 pt Vërejtje, header on one line — check that longer custom texts still fit the frame.
- `xhamia/importi_pdf.py`, `importi_excel.py` — house imports (Masjid Manager PDFs, Excel).
- `xhamia/sms.py`, `utils.py` (emails), `backup.py`, `duplikatet.py`, `kerkimi.py`, `raporti.py`.

## Open / planned
- The user is checking the ledger corrections manually before trusting them 100%.
- Later: the user will type old handwritten notebooks (2020–2026 donations and memberships) into Excel
  and we will import them as historical records (no emails/SMS, no invoice number required, marked as
  "from the old notebook"). Ask for a 5–10 row sample before building the import.
- Deferred idea: WhatsApp reminders.
