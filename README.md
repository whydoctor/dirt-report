# Dirt Report

**Compact-loader sales and rental prospects in 25 Southeast Texas counties, built from public government records.**

Dirt Report finds companies doing the kind of work where skid-steers, compact track loaders and small
articulated loaders get used — site prep, drainage, earthwork, landscaping, flatwork, demolition — and ties
every lead to the public record behind it.

> Independent portfolio project. Not affiliated with any equipment dealer or manufacturer.
> A permit, bid or registration is evidence of business activity, not proof that a company will buy or rent equipment.

---

## What it uses (all free, official, no login)

| Source | Agency | What it adds |
|---|---|---|
| Bid Tabulations | TxDOT | Every company bidding on TxDOT work in the area, winners, and bid items like *Excavation* or *Riprap* |
| Transportation Commission award lists | TxDOT | Which bids were awarded, rejected or deferred, and who got the contract (monthly) |
| Contract Bonding and Recapitulation | TxDOT | The contractor on signed contracts, which confirms awards the monthly lists don't cover |
| Project Information | TxDOT | Upcoming and recent projects, work types, locations, letting dates |
| Plan Holders | TxDOT | Companies preparing bids right now |
| Active Sales Tax Permit Holders | Texas Comptroller | Businesses by trade and county, including brand-new ones |
| Water Quality General Permits | TCEQ | Concrete plants, and new industrial facilities (yards, recycling, mulch, materials) |
| Water Quality Individual Permits | TCEQ | New wastewater plants — usually a new subdivision or development |
| Federal contract awards | USAspending.gov | Federal construction and landscaping contracts performed in these counties |
| Subdivision plat reports | City of Houston | New subdivisions with developer, lots and acreage (Houston and its ETJ) |
| Weekly permit report | City of Houston | Site work, new construction and demolition permits (addresses only; no company names) |
| Active Franchise Tax Permit Holders | Texas Comptroller | Mailing address for registered companies (LLC, Inc., LP) found above |
| State vendor lists (CMBL/HUB) | Texas Comptroller | Business phone and address for companies found above (registered companies only; contact names and emails are never stored) |

All are free official sources. The app updates itself every morning.

---

## One-time setup (about 20 minutes, no coding)

You need: your GitHub account, and the `dirt-report` folder from the zip file (unzip it first).

### Step 1 — Create the repository
1. Go to **github.com** and sign in.
2. Click the **+** in the top-right corner → **New repository**.
3. Repository name: `dirt-report`. Choose **Public** (public repositories get free automatic updates).
4. Leave everything else as is and click **Create repository**.

### Step 2 — Upload the files
1. On the new, empty repository page, click the link **uploading an existing file**.
2. Open the unzipped `dirt-report` folder on your computer, select **everything inside it**, and drag it onto the GitHub page.
   - **Important:** two folders start with a dot (`.github` and `.streamlit`) and may be hidden.
     - **Mac:** in Finder press **Command + Shift + . (period)** to show hidden folders.
     - **Windows:** in File Explorer choose **View → Show → Hidden items**.
3. Wait until all files finish uploading, then click **Commit changes** at the bottom.
4. Check that you can see a `.github` folder in the file list. If it's missing, see *Troubleshooting* below.

### Step 3 — Allow the daily update to save data
1. In your repository, click **Settings** (top menu) → **Actions** (left menu) → **General**.
2. Scroll to **Workflow permissions**, choose **Read and write permissions**, and click **Save**.

### Step 4 — Run the first data update
1. Click the **Actions** tab. If GitHub asks, click **I understand my workflows, go ahead and enable them**.
2. Click **Update data** on the left, then **Run workflow** → **Run workflow**.
3. Wait 3–10 minutes. A **green check** means it worked. A **red X** means something failed — click it,
   click **update**, copy the red error text, and paste it to Claude.
4. Back on the **Code** tab you should now see a `data/tables` folder. That's the real data.

### Step 5 — Put the app online (free)
1. Go to **share.streamlit.io** and click **Continue with GitHub**. Approve the access request.
2. Click **Create app** → **Deploy a public app from GitHub**.
3. Repository: `your-username/dirt-report` · Branch: `main` · Main file path: `streamlit_app.py`.
4. Under **App URL**, type something like `dirt-report` (if it's free you'll get `dirt-report.streamlit.app`).
5. Click **Deploy**. The first start takes a few minutes.

### Step 6 — Add it to your Cloudflare website
Simplest: add a link or button to your site pointing to your app address.

To show the app *inside* a page, add this HTML (replace the address with yours):

```html
<iframe src="https://dirt-report.streamlit.app/?embed=true"
        style="width:100%; height:900px; border:0;" title="Dirt Report"></iframe>
```

### Optional — free data token (fewer slow-downs)
data.texas.gov allows more requests with a free app token:
1. Create a free account at **data.texas.gov** → your profile → **Developer Settings** → **Create New App Token**.
2. In GitHub: **Settings → Secrets and variables → Actions → New repository secret**.
   Name: `SOCRATA_APP_TOKEN` · Secret: paste the token → **Add secret**.

---

## Day-to-day

- **Nothing to do.** GitHub collects fresh data every morning; the app picks it up automatically.
- **Check health** on the app's **Data & methods** page: every source shows its last successful update.
- **Export leads** from the **Leads** page with the *Download* button (opens in Excel).

## Troubleshooting

| Problem | Fix |
|---|---|
| App says "No data has been collected yet" | Do Step 4 (run the update) and wait for the green check. |
| A source shows **FAILED** on *Data & methods* | The other sources still update. Copy the error message and paste it to Claude. |
| App shows "This app has gone to sleep" | Normal for free apps with no visitors for a while. Click the button to wake it (about 30 seconds). |
| Updates stopped | GitHub pauses scheduled jobs in repositories with no activity for 60 days. The daily data saves normally count as activity, but if it happens: **Actions → Update data → Enable workflow**. |
| `.github` folder didn't upload | In the repository click **Add file → Create new file**, type the name `.github/workflows/update-data.yml`, paste the contents of that file from the zip, and click **Commit changes**. |

---

## How it works (for the curious)

```
data.texas.gov ──► GitHub Actions (daily) ──► data/tables/*.csv ──► Streamlit app
                    run_update.py                (saved in repo)       streamlit_app.py
```

| File | Role |
|---|---|
| `dirt/collectors.py` | One collector per source; a broken source never stops the others |
| `dirt/db.py` | Storage with history: records are never deleted when they drop out of a source |
| `dirt/relevance.py` | Rules that decide when work is loader-relevant, with plain-language reasons |
| `dirt/build.py` | Links companies across sources and calculates the sales and rental scores |
| `dirt/settings.py` | Counties, trades and **score weights** — the place to tune things |
| `streamlit_app.py` | The web app |
| `tests/` | Automated checks, run before every update. Fixtures are real records copied from data.texas.gov |

**Privacy.** Only business information is shown. Plat applicants' personal names and phone numbers are never stored, and developers listed under a person's name are skipped. For businesses registered to an individual owner, only a business
name that differs from the owner's name is kept; the owner's name, taxpayer number and street address are never stored.

**Run locally (optional):** `pip install -r requirements.txt`, then `python run_update.py`, then `streamlit run streamlit_app.py`.
