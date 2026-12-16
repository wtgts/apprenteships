# South West Degree Apprenticeship Scanner

This program finds **Level 5, 6 and 7 apprenticeships in South West England**: higher apprenticeships at
foundation-degree / HND level (5), degree apprenticeships (6) and master's-level apprenticeships (7).
It keeps only ones that ask for **BBC / 112 UCAS points or less** and suit **A levels in Economics, Business and Geography**.
It tells you when a new one appears, when one is about to close, and when an employer's scheme is about to open.

It comes with an **iPhone app** that shows every open advert and sends you a notification each time a new
one appears. The scanner runs on GitHub's free servers every hour, so your phone and computer can be off.
Setting it up takes about 15 minutes, once: see **The phone app** below.

## Where it looks

| Source | What it covers | Needs |
|---|---|---|
| **GOV.UK Find an Apprenticeship API** | The official national database. Almost every employer posts here. Also pulls in **NHS Jobs** and **Civil Service Jobs** apprenticeships. | Free key (recommended) |
| GOV.UK Find an Apprenticeship website | The same data, read from the public search pages (filtered to levels 5, 6 and 7). Used automatically if you have no key. | Nothing |
| NHS Jobs | NHS trusts in the South West, which run finance, project and management degree apprenticeships | Nothing |
| Reed, Adzuna, Jooble | Big job boards, for employers who skip the government site | Free keys (optional) |
| UCAS apprenticeship search (South West), Higherin (formerly RateMyApprenticeship) degree and higher apprenticeship searches | Listings built by JavaScript | Playwright (optional) |
| Apprenticetrack, Gradify, ICAEW, Prospects, DWP Find a Job (degree and higher apprenticeships, 7 counties), Totaljobs, University of Exeter, City of Bristol College, Devon & Cornwall Training Provider Network | Aggregators and provider vacancy pages. (GetMyFirstJob is listed but switched off: its pages only show categories.) | Nothing |
| **Employer watchlist** (33 entries) | Early-careers pages of employers with South West degree schemes: GES Economist, Environment Agency, UK Hydrographic Office, Met Office, DE&S, Lloyds, KPMG, PwC, EY, Deloitte, Rolls-Royce, Savills, AtkinsRéalis, police forces and more. Alerts when a page says applications are **open**, or reaches the month it usually opens. This is how you hear about **upcoming** schemes early. | Nothing |

Add or remove pages any time in `data/pages.yaml` and `data/watchlist.yaml`.

---

## The phone app (iPhone, set up once, about 15 minutes)

The app lives on a free GitHub website that the scanner updates every hour. You add it to your
Home Screen from Safari and it then works like any other app: its own icon, full screen, works offline with
the last results, and notifications on your lock screen. It needs iOS 16.4 or later (an iPhone 17 is fine).

**What you get**
- **Adverts**: every open Level 5–7 advert that fits, strongest first, with the company, closing date and
  entry grades. Tap one for the details and the **Open the advert** button. Save it, or tick **I've applied**.
- **Deadlines**: everything by closing date. **Opening soon**: employer schemes due to open in the next three months.
- **Notifications** for each new apprenticeship, a reminder 5 days before a deadline, and an alert when an
  employer's careers page changes to "open". Tap a notification to go straight to that advert.

**Setting it up.** Steps 1–3 are easiest on a computer (a school or library one is fine).

1. **Put the scanner on GitHub.** Create a free account at https://github.com/signup. Click **+ → New repository**,
   give it a name (for example `apprenticeships`), choose **Public** and click **Create repository**.
   On the next page click **uploading an existing file** and drag in *everything inside* this folder,
   then click **Commit changes**. Don't upload `.env` if you made one.
   - It has to be **public**: GitHub's free plan only publishes websites and runs unlimited scans for public
     repositories (hourly scans use more than the 2,000 free minutes a month a private one gets). Anyone with the
     link can see the program, your settings (subjects, UCAS limit) and the results. Your **secrets** (step 6)
     are never shown to anyone, and nobody will find the app's address unless you share it.
   - The `.github` folder is hidden on Mac (press **Cmd + Shift + .** in Finder to show it) and must be uploaded
     too. If the **Actions** tab later shows no "Apprenticeship scan", it's missing. Click **Add file → Create
     new file**, type the name `.github/workflows/scan.yml`, paste in that file's contents and commit.
2. **Turn on the website.** In the repository: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. **Run the first scan.** Open the **Actions** tab (click **I understand… enable them** if asked), choose
   **Apprenticeship scan → Run workflow → Run workflow**. The first scan checks every source and takes
   10–20 minutes. When it has a green tick, click it: the app's address is under **app**. It looks like
   `https://your-name.github.io/apprenticeships/`.
4. **Add the app to your iPhone.** Open that address in **Safari**, tap **Share** (the square with an arrow),
   then **Add to Home Screen**. Leave **Open as Web App** on and tap **Add**.
5. **Turn on notifications.** Open **Apprentices** from your Home Screen (not from Safari) → **Alerts** tab →
   **Turn on notifications** → **Allow**. The app then shows this phone's code. Tap **Copy the code**.
6. **Give the code to your scanner.** Tap **Open GitHub to paste it** (or, on GitHub: **Settings → Secrets and
   variables → Actions → New repository secret**). Name: `PUSH_SETUP`. Secret: paste the code. **Add secret**.
7. **Test it.** **Actions → Apprenticeship scan → Run workflow**, choose **send a test notification**, and run.
   A few minutes later your phone shows "Your scanner can reach this phone", and the app's Alerts tab says
   **Connected** once that run has finished.

That's it. Every hour it does a quick check of Find an Apprenticeship and NHS Jobs, where most adverts appear.
About every six hours it does a full scan of every source, including employer careers pages. New finds are on
your phone a few minutes later.

**Good to know**
- GitHub sometimes starts the hourly run 5–30 minutes late, and occasionally skips one when it's busy.
- Notifications are sent for strong matches, likely ones (grades not stated) and "worth a look" ones (something
  unclear, such as a national scheme). For fewer, change `buckets:` in `config.yaml` to `[match, likely]`.
- If you delete the app or turn its notifications off, the code stops working and the Alerts tab says so.
  Turn them on again and replace `PUSH_SETUP` with the new code. To use two phones, put both codes in
  `PUSH_SETUP` on separate lines.
- Saved adverts and "I've applied" ticks are kept on your phone only.
- A public repository with no commits for 60 days has its schedule paused by GitHub. The scan commits its
  results table whenever it changes, and makes an empty commit once a month otherwise, so this shouldn't happen.
- The full report (every advert, including the ones filtered out and why) is linked at the bottom of the Alerts tab.

---

## 1. Quick start on a computer (about 10 minutes)

1. Install **Python 3.9 or newer** from https://www.python.org/downloads/. On Windows, tick **"Add Python to PATH"**.
2. Unzip this folder somewhere, for example `Documents/apprenticeship-scanner`.
3. Open a terminal in the folder (Windows: right-click the folder, then **Open in Terminal**).
4. Install the libraries it needs:
   ```
   pip install -r requirements.txt
   ```
5. Try the offline demo to see what results look like. It uses the real adverts found while this tool was
   built (from `data/leads.yaml`), but doesn't go online to re-check them, so run a real scan (step 6) for
   today's picture:
   ```
   python -m scanner --demo
   ```
   Then open `output-demo/report.html` in your browser.
6. Run a real scan:
   ```
   python -m scanner
   ```
   The results are in **`output/report.html`**. The first scan reports everything currently open. Later scans only report new things.

On Windows you can also double-click **`run_scan.bat`**. On Mac or Linux, run `./run_scan.sh`.

## 2. Other ways to get alerts (optional)

The phone app above is the main way. If you'd also like alerts somewhere else (or you're on Android and
prefer a notification app), ntfy is free and takes 2 minutes:

1. Install the **ntfy** app (iPhone or Android).
2. Tap **+** and subscribe to a long, hard-to-guess topic name, for example `sw-apprenticeships-k8f3m2q9x`.
   Anyone who knows the name can read it, so don't use your own name.
3. Copy `.env.example` to a new file called `.env` and set:
   ```
   NTFY_TOPIC=sw-apprenticeships-k8f3m2q9x
   ```
4. Test it:
   ```
   python -m scanner --test-notify
   ```

Email, Telegram and Discord also work. The instructions are in `.env.example`.

## 3. Get the free official API key (recommended)

The website fallback works without a key, but the API is more reliable and gives the structured
entry requirements (for example "A Level, Any, grade C"). It also includes NHS and Civil Service adverts.

1. Go to https://developer.apprenticeships.education.gov.uk and create an account.
2. Subscribe to the **Display Advert API** and copy your key.
3. Add it to `.env`:
   ```
   FAA_API_KEY=your-key-here
   ```

Optional extra keys: Reed (https://www.reed.co.uk/developers/jobseeker), Adzuna (https://developer.adzuna.com) and Jooble (https://jooble.org/api/about).

## 4. Make it run by itself

### Option A: GitHub (recommended; works when your computer is off)
Follow **The phone app** steps above. That's all it needs. Afterwards:
- Add `FAA_API_KEY` (and any other keys from `.env`, such as `NTFY_TOPIC`) under **Settings → Secrets and
  variables → Actions → New repository secret**.
- It runs every hour (`.github/workflows/scan.yml`): a quick check of Find an Apprenticeship and NHS Jobs,
  and a full scan of every source about every 6 hours (change this under `schedule:` in `config.yaml`).
  **Run workflow** lets you start a scan, a full scan or a test notification by hand.
- The results table is saved in the repository at `output/opportunities.csv`, and the app shows everything else.
  (Optional: to include the UCAS search, go to **Settings → Variables**, add `USE_PLAYWRIGHT` and set it to `true`.)
- The scanner's database is kept in GitHub's Actions cache between runs. GitHub deletes a cache that hasn't been
  used for 7 days, so `state/notified.txt` is also saved in the repository. That way you are never sent the same
  apprenticeship twice, even if the cache is lost.

### Option B: your own computer
- Keep a terminal open: `python -m scanner --loop 6` scans every 6 hours.
- **Windows Task Scheduler**: create a task that runs `run_scan.bat` daily.
- **Mac/Linux cron**: run `crontab -e` and add
  `0 8,14,20 * * * cd ~/apprenticeship-scanner && ./run_scan.sh >> scan.log 2>&1`

## 5. Settings (`config.yaml`)

```yaml
profile:
  a_levels: [Economics, Business, Geography]
  max_ucas_points: 112      # raise to 120 if your predictions go up to BBB
  levels: [5, 6, 7]         # remove 5 to see degree-level (6-7) only
  gcse: {maths: 6, english: 5}   # optional: flags adverts needing higher GCSEs
  min_fit: possible         # strong / good / possible / any
notify:
  buckets: [match, likely, check]   # remove check for fewer alerts
schedule:
  full_every_hours: 6       # with --auto (used by GitHub every hour): how often to check every source
```

## 6. How it decides

Every advert goes into one group. The report shows them all, and for filtered ones it shows *why*.

- **match**: Level 5, 6 or 7, in the South West, requirement found and ≤ 112 UCAS, and a good fit for your subjects.
- **likely**: the same, but the advert doesn't state grades. Most adverts don't, so these are worth a look.
- **check**: something is unclear, for example a "recruiting nationally" advert or no level given.
- **filtered out**: closed, **advert link dead or says it has closed**, outside the South West, below Level 5 (or below the lowest level in `levels`),
  needs more than 112 points,
  **requires an A level you don't take** (for example Maths), needs an existing degree, internal staff only,
  or a poor fit (for example nursing or engineering).

How each check works:
- **Grades**: reads "BBC", "AAB", "A*AA", "112 UCAS points", "3 A levels at grade C", "UCAS points in: any (grade 96)",
  BTEC "DMM", and the government's structured qualification list. It uses the lowest route in.
  Old-style tariffs (for example "300 points") are ignored.
- **Subjects**: "Maths A level required" is filtered out. "Maths, Economics or Geography" and "Maths preferred" are not.
  GCSE Maths requirements are never mistaken for A-level ones.
- **Location**: uses the postcode first (BA, BS, DT, EX, GL, PL, TA, TQ, TR, BH, SN, SP, minus the Hampshire and
  Oxfordshire districts), then map position, then town names.
- **Link check**: before an advert is shown or sent to you, the scanner opens its link. It drops it if the page
  is gone (not found, or now redirects to a search or home page), says it has closed or expired, or its closing date
  has passed. Closed adverts are remembered; live ones are re-checked about once a day. If a site blocks the check,
  the advert stays in the report marked "couldn't check link". Find an Apprenticeship and NHS results skip this
  because those searches only list open adverts.
- **Company**: every alert and report card starts with the company name. It's read from the advert's own data
  where possible, so job-board finds show the real employer rather than the job board.
- **Fit**: weights economics, finance, accounting, business management, project and supply chain, surveying,
  planning, geospatial, environment and policy. Law and policing accept any subjects, so they count as possible.

**Always read the full advert before applying.** Requirements are read automatically and can be wrong.
Many employers accept slightly lower grades or make contextual offers, so if you're close, apply.

## 7. When South West schemes usually open (from research, Dec 2026)

| Month | What to watch |
|---|---|
| Sep–Oct | Big 4 accountancy (KPMG, PwC, EY, Deloitte), Lloyds, law firms (Burges Salmon), Airbus, Rolls-Royce |
| Nov–Jan | **Government Economic Service economist apprenticeship** (2027 round open 9 Dec 2026 – 6 Jan 2027), Savills, solicitor apprenticeships (VWV), surveying firms (Arcadis, Dalcour Maclaren, AtkinsRéalis). In Dec 2026 all of these surveying and law adverts **closed weeks before their advertised date** – apply in the first few days |
| Jan–Mar | Environment Agency (Environmental Practitioner, asks for **BBC, Geography ideal**), UK Hydrographic Office (geospatial), Met Office, DE&S. Plymouth defence employers (Babcock, Cavendish Nuclear) post Level 5 and degree adverts in Dec that close Jan–Mar |
| Rolling | Police Constable Degree Apprenticeship (Avon & Somerset needs 2 A levels at any grade), councils |

The report's **Open adverts found during research** section lists the company, role, direct advert link and
closing date for each advert found while this tool was built (from `data/leads.yaml`, every link opened and
checked on 16 Dec 2026). Adverts that have closed since are moved to **No longer available** automatically.

## 8. Limits

- **Indeed and LinkedIn** block automated searches, so they aren't scanned. Their best adverts are usually also on Find an Apprenticeship.
- The **UCAS** and **Higherin** search pages need Playwright: `pip install playwright` then `python -m playwright install chromium`.
- If a site shows an error or bot-check page instead of its listings, the report says so under **Sources** rather than
  quietly finding nothing. Some sites (for example DWP Find a Job) refuse cloud servers but work from a home connection.
- If a website changes its layout, that one source may stop finding things. The "Sources this scan" table in the report
  shows any that failed. Pages marked "URL not verified" in `data/watchlist.yaml` may need their address updated.
- Everything runs on your machine or your GitHub account. Nothing is sent anywhere except the alerts you set up.
  Phone notifications go through Apple's push service, encrypted so that only your phone can read them.

## Files

```
config.yaml            your settings
.env                   your keys and notification details (create from .env.example; keep private)
data/watchlist.yaml    employer pages watched for "applications open"
data/pages.yaml        job-board and provider listing pages
data/leads.yaml        live adverts found during research (company, role, direct link, closing date).
                       The report hides closed ones and you get a reminder 5 days before each one closes.
data/ruled_out.yaml    adverts checked by hand and ruled out (never shown or sent), each with the reason
scanner/               the program  (scanner/app/ is the phone app)
output/report.html     latest results  ·  output/opportunities.csv  spreadsheet version
output/app/            the phone app with the latest results (GitHub publishes this every hour)
state/scanner.db       what has been seen (delete it, and notified.txt, to start fresh)
state/notified.txt     the adverts you've already been told about
state/push_status.json whether the last phone notification got through (shown in the app)
tests/                 automated tests:  python -m pytest -q
```
