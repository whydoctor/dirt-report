/* Dirt Report — GitHub Pages version.
 *
 * A plain web page (no server). It reads the CSV files the daily update saves in
 * data/tables/ on GitHub, so it stays current without being republished.
 */
"use strict";

// ---------------------------------------------------------------------------
// Settings (copied from dirt/settings.py — keep in step if those change)
// ---------------------------------------------------------------------------
const REPO = "whydoctor/dirt-report";
const BRANCH = "main";
const LOCAL = ["localhost", "127.0.0.1", ""].includes(location.hostname);
// On your own computer the page reads the files next to it; online it reads them from GitHub.
const DATA_URL = LOCAL ? "../data/tables/" : `https://raw.githubusercontent.com/${REPO}/${BRANCH}/data/tables/`;

const COUNTIES = ["Austin", "Brazoria", "Brazos", "Burleson", "Chambers", "Colorado", "Fayette", "Fort Bend",
  "Galveston", "Grimes", "Harris", "Houston", "Leon", "Liberty", "Madison", "Matagorda", "Montgomery", "Polk",
  "Robertson", "San Jacinto", "Trinity", "Walker", "Waller", "Washington", "Wharton"];

const SOURCES = {
  txdot_bids: { name: "TxDOT Bid Tabulations", agency: "Texas Department of Transportation", page: "https://data.texas.gov/d/de7b-7dna",
    what: "Every company that bid on a TxDOT-let project in the last 24 months, its rank, and the bid items." },
  txdot_awards: { name: "TxDOT Contract Awards (Transportation Commission)", agency: "Texas Department of Transportation", page: "https://www.txdot.gov/about/leadership/texas-transportation-commission.html",
    what: "The monthly list of which TxDOT bids were awarded, rejected or deferred, and the company that got the contract." },
  txdot_bonding: { name: "TxDOT Contract Bonding (awarded contracts)", agency: "Texas Department of Transportation", page: "https://data.texas.gov/d/jrm5-pjax",
    what: "Awarded TxDOT contracts with the prime contractor, including smaller maintenance contracts that are not on the monthly award list." },
  txdot_recap: { name: "TxDOT Recapitulation (contracts under way)", agency: "Texas Department of Transportation", page: "https://data.texas.gov/d/h3h6-qwdh",
    what: "The contractor on each TxDOT contract that is signed or under way. Used only to confirm who was awarded a bid." },
  txdot_projects: { name: "TxDOT Project Information", agency: "Texas Department of Transportation", page: "https://data.texas.gov/d/drau-zphx",
    what: "Upcoming and recently let TxDOT projects: work type, location, estimated cost and letting dates." },
  txdot_planholders: { name: "TxDOT Plan Holders", agency: "Texas Department of Transportation", page: "https://data.texas.gov/d/jd6h-b87p",
    what: "Companies that requested plans for projects that are open for bids right now." },
  comptroller: { name: "Active Sales Tax Permit Holders", agency: "Texas Comptroller of Public Accounts", page: "https://data.texas.gov/d/jrea-zgmq",
    what: "Active businesses by industry code (NAICS) and county, with the date their permit was issued." },
  tceq_concrete: { name: "TCEQ Water Quality General Permits (concrete plants)", agency: "Texas Commission on Environmental Quality", page: "https://data.texas.gov/d/6pm5-am5m",
    what: "Concrete production facilities (permit TXG11xxxx), which typically run loaders." },
  tceq_industrial: { name: "TCEQ Industrial Stormwater Permits (new facilities)", agency: "Texas Commission on Environmental Quality", page: "https://data.texas.gov/d/6pm5-am5m",
    what: "Industrial facilities granted stormwater coverage (permit TXR05xxxx) in the last 2 years, e.g. recycling, mulch, materials and construction yards." },
  tceq_wastewater: { name: "TCEQ Wastewater Permits (new plants)", agency: "Texas Commission on Environmental Quality", page: "https://data.texas.gov/d/7fq8-wig2",
    what: "New domestic wastewater treatment permits from the last 2 years. A new plant usually signals a new subdivision or development." },
  usaspending: { name: "Federal Contract Awards (USAspending)", agency: "U.S. Department of the Treasury", page: "https://www.usaspending.gov/search",
    what: "Federal construction and landscaping contracts performed in these counties in the last 2 years." },
  houston_plats: { name: "City of Houston Subdivision Plats", agency: "City of Houston Planning & Development", page: "https://houstontx.gov/planning/developregs/dev-reports",
    what: "Subdivision plats going to the Planning Commission (Houston and its 5-mile ETJ, which reaches into Fort Bend, Montgomery and other counties), with developer, lot count and acreage." },
  franchise_tax: { name: "Active Franchise Tax Permit Holders (company addresses)", agency: "Texas Comptroller of Public Accounts", page: "https://data.texas.gov/d/9cir-efmm",
    what: "Registered companies (LLCs, corporations, partnerships) and their mailing address. Used only to add an address to companies already found in the sources above." },
  state_vendors: { name: "Texas State Vendor List (CMBL/HUB, company phones)", agency: "Texas Comptroller of Public Accounts", page: "https://www.comptroller.texas.gov/purchasing/downloads/",
    what: "Companies registered to sell to the State of Texas, with their business address and phone. Used only to add a phone and address to companies already found in the sources above. Contact person names, emails and owner details in this file are never stored." },
  houston_permits: { name: "City of Houston Weekly Permits", agency: "City of Houston", page: "https://houstontx.gov/planning/publications/listsrv/webereport",
    what: "Weekly building and demolition permits. Kept only for site work, new construction and demolition. No company names are published." },
};

const LEAD_TYPES = {
  "Project activity": "Has public records of real work: bid on or won a contract, holds plans for an open bid, or was granted a permit or subdivision plat.",
  "New business": "Registered with the state in the last 12 months in a loader-heavy trade, with no project records yet. New companies often need their first machines.",
  "Business listing": "An existing business registered in a loader-heavy trade (landscaping, site prep, utilities, concrete…) with no project records yet. Useful for prospecting by trade.",
};

// "Contract bids" holds every bid and federal contract; "Lowest bids" only TxDOT awards, low bidders still waiting on a decision, and federal contracts.
const RECORD_GROUPS = {
  txdot_bids: "Contract bids", usaspending: "Contract bids", txdot_planholders: "Bidding now",
  tceq_industrial: "New permits", tceq_wastewater: "New permits", tceq_concrete: "New permits",
  comptroller: "New businesses", houston_plats: "New subdivisions",
};
const FEED_GROUPS = ["New permits", "New subdivisions", "Contract bids", "Lowest bids", "Bidding now"];
const FIT_COLORS = { High: "#EE863D", Medium: "#F0A573", Low: "#6B7280", None: "#6B7280" };

const TABLES = ["companies", "evidence", "company_counties", "txdot_projects", "txdot_let_projects", "project_relevance",
  "txdot_bids", "txdot_results", "txdot_planholders", "tceq_industrial", "tceq_wastewater", "site_permits", "source_runs"];
const NUMBER_COLS = ["sales_score", "rental_score", "txdot_wins_24m", "federal_awards_24m", "recent_permits", "amount",
  "relevance", "rank", "bid_amount", "estimated_cost", "engineer_estimate", "working_days", "latitude", "longitude", "rows"];

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------
const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const blank = (v) => v === null || v === undefined || v === "" || (typeof v === "number" && isNaN(v));
const str = (v) => (blank(v) ? "" : String(v));
const fmtInt = (n) => (blank(n) ? "—" : Math.round(n).toLocaleString("en-US"));
const fmtMoney = (n) => (blank(n) ? "" : "$" + Math.round(n).toLocaleString("en-US"));
const money = (x) => (blank(x) ? "—" : x >= 1e6 ? `$${(x / 1e6).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}M` : `$${Math.round(x).toLocaleString("en-US")}`);
const isWon = (v) => ["1", "1.0", "true"].includes(String(v ?? "").trim().toLowerCase());
const todayISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
const daysAgoISO = (n) => { const d = new Date(); d.setDate(d.getDate() - n); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
const label = (kind) => ({ fact: '<span class="badge fact">Public record</span>', derived: '<span class="badge derived">Calculated</span>',
  inference: '<span class="badge inference">Inference</span>' }[kind]);
const html = (s) => { const t = document.createElement("template"); t.innerHTML = s.trim(); return t.content.firstElementChild; };
const frag = (s) => { const t = document.createElement("template"); t.innerHTML = s; return t.content; };

function shortCounties(text) {
  const parts = str(text).split(",").map((p) => p.trim()).filter(Boolean);
  if (!parts.length) return "—";
  return parts.length === 1 ? parts[0] : `${parts[0]} +${parts.length - 1}`;
}

/** Sort a copy by several columns, all descending; blanks go last. */
function sortDesc(rows, keys) {
  return rows.slice().sort((a, b) => {
    for (const k of keys) {
      const x = a[k], y = b[k];
      if (blank(x) && blank(y)) continue;
      if (blank(x)) return 1;
      if (blank(y)) return -1;
      if (x < y) return 1;
      if (x > y) return -1;
    }
    return 0;
  });
}

function groupBy(rows, key) {
  const m = new Map();
  for (const r of rows) { const k = r[key]; if (!m.has(k)) m.set(k, []); m.get(k).push(r); }
  return m;
}

function uniqueBy(rows, keyFn) {
  const seen = new Set();
  return rows.filter((r) => { const k = keyFn(r); if (seen.has(k)) return false; seen.add(k); return true; });
}

// Source links: the data stores exact-record API links (raw JSON). For people, send them
// to the dataset's normal web page and show the number to search for there.
const RECORD_FIELDS = { permit_no: "Permit", permit_number: "Permit", taxpayer_number: "Taxpayer",
  controlling_project_id_ccsj: "CCSJ", project_id: "Project" };
function readableSource(url) {
  if (blank(url)) return [null, ""];
  let u;
  try { u = new URL(url); } catch { return [url, ""]; }
  if (!u.pathname.startsWith("/resource/") || !u.pathname.endsWith(".json")) return [url, ""];
  const page = `${u.protocol}//${u.host}/d/${u.pathname.slice(10, -5)}`;
  for (const [field, value] of u.searchParams) if (RECORD_FIELDS[field] && value) return [page, `${RECORD_FIELDS[field]} ${value}`];
  return [page, ""];
}

function metrics(items) {
  return `<div class="metrics">${items.map(([l, v]) => `<div class="metric"><div class="m-label">${esc(l)}</div><div class="m-value">${esc(v)}</div></div>`).join("")}</div>`;
}

function disclaimer() {
  return `<p class="disclaimer">Dirt Report is an independent project using public government records. Rankings point to leads worth
    investigating; a permit, bid or contract is evidence of activity, <b>not</b> proof that a company will buy or rent equipment.
    Not affiliated with any dealer or manufacturer.</p>`;
}

// Turns the score notes ("+10 submitted 58 TxDOT bid(s)") into plain facts ("Submitted 58 TxDOT bids").
// Point values, loader-relevance lines and scoring opinions are left out; the scores themselves stay hidden.
function activityList(c) {
  const out = [];
  const seen = new Set();
  for (const raw of [...str(c.sales_reasons).split(" | "), ...str(c.rental_reasons).split(" | ")]) {
    let t = raw.trim().replace(/^[+-]?\d+(\.\d+)?\s+/, "").replace(/\s*\(×[^)]*\)$/, "");
    if (!t || t === "nan" || /loader relevance$/.test(t) || /^very new business/.test(t) || /one-off work suits renting/.test(t)) continue;
    let m;
    if ((m = t.match(/^activity (\d+) days? ago$/))) t = m[1] === "0" ? "Latest public record is from today" : `Latest public record ${m[1]} day${m[1] === "1" ? "" : "s"} ago`;
    else if ((m = t.match(/^new business \(permit (\d+) days? ago\)$/))) t = `Registered as a new business ${m[1]} days ago`;
    else if (/^new permitted site in the last/.test(t)) t = t.replace(/^new permitted site/, "new permit or subdivision plat").replace(/\s*\(.*\)$/, "");
    t = t.replace(/(\d+) ([A-Za-z]+(?: [A-Za-z]+)?)\(s\)/g, (_, n, w) => `${n} ${w}${n === "1" ? "" : "s"}`)
      .replace(/ in (\d+) months/, " in the last $1 months").replace(/≤(\d+) working days/, "$1 working days or less");
    t = t.charAt(0).toUpperCase() + t.slice(1);
    if (!seen.has(t.toLowerCase())) { seen.add(t.toLowerCase()); out.push(t); }
  }
  return `<ul class="dr-reasons">${(out.length ? out : ["No recent public activity found yet"]).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`;
}

function reasonList(text) {
  const items = str(text).split(" | ").filter((r) => r.trim() && r !== "nan");
  return `<ul class="dr-reasons">${(items.length ? items : ["No positive signals"]).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`;
}

// ---------------------------------------------------------------------------
// Data
// ---------------------------------------------------------------------------
const D = {};

async function loadTable(name) {
  const res = await fetch(DATA_URL + name + ".csv");
  if (!res.ok) return [];
  const text = await res.text();
  const rows = Papa.parse(text, { header: true, skipEmptyLines: true }).data;
  for (const r of rows) {
    for (const c of NUMBER_COLS) {
      if (c in r) r[c] = r[c] === "" ? null : Number(r[c]);
    }
  }
  return rows;
}

async function loadAll() {
  const tables = await Promise.all(TABLES.map((t) => loadTable(t).catch(() => [])));
  TABLES.forEach((t, i) => (D[t] = tables[i]));
  D.companyByKey = new Map(D.companies.map((c) => [c.company_key, c]));
  D.resultOf = new Map(D.txdot_results.map((a) => [`${a.ccsj}|${a.let_date}`, a]));
  D.countiesOf = new Map();
  for (const r of D.company_counties) {
    if (!D.countiesOf.has(r.company_key)) D.countiesOf.set(r.company_key, new Set());
    D.countiesOf.get(r.company_key).add(r.county);
  }
  for (const c of D.companies) {
    if (blank(c.trade)) c.trade = "—";
    c.county_short = shortCounties(c.counties);
  }
}

function companiesIn(counties) {
  const set = new Set(counties);
  return D.companies.filter((c) => { const cs = D.countiesOf.get(c.company_key); return cs && [...cs].some((x) => set.has(x)); });
}

function inRecordGroups(e, picked) {
  if (picked.includes(RECORD_GROUPS[e.source])) return true;
  const waiting = ["TxDOT low bidder", "TxDOT low bid (deferred)"].includes(e.role);
  if (picked.includes("Lowest bids")) return (e.source === "txdot_bids" && (isWon(e.won) || waiting)) || e.source === "usaspending";
  return false;
}

// ---------------------------------------------------------------------------
// County picker (sidebar). Empty means all 25 counties.
// ---------------------------------------------------------------------------
let picked = [];
try { picked = JSON.parse(localStorage.getItem("dr-counties") || "[]").filter((c) => COUNTIES.includes(c)); } catch { picked = []; }
const selectedCounties = () => (picked.length ? picked : COUNTIES);

function renderCountyFilter() {
  const box = $("#county-filter");
  box.innerHTML = `
    <div class="label">Choose counties ${picked.length ? '<button class="clear" type="button">Clear</button>' : ""}</div>
    <div class="summary">${picked.length ? esc(picked.join(", ")) : "Showing all counties"}</div>
    <div class="county-list">${COUNTIES.map((c) => `<label><input type="checkbox" value="${esc(c)}" ${picked.includes(c) ? "checked" : ""}>${esc(c)}</label>`).join("")}</div>`;
  box.querySelectorAll("input").forEach((i) => i.addEventListener("change", () => {
    picked = [...box.querySelectorAll("input:checked")].map((x) => x.value);
    localStorage.setItem("dr-counties", JSON.stringify(picked));
    renderCountyFilter();
    route();
  }));
  const clear = box.querySelector(".clear");
  if (clear) clear.addEventListener("click", () => { picked = []; localStorage.removeItem("dr-counties"); renderCountyFilter(); route(); });
}

// ---------------------------------------------------------------------------
// Tables: sortable, click a row to open it, long lists show in pages of 200
// ---------------------------------------------------------------------------
function scoreCell(v, rental = false) {
  const n = blank(v) ? 0 : Math.max(0, Math.min(100, v));
  return `<div class="score${rental ? " rental" : ""}"><span class="bar"><i style="width:${n}%"></i></span><span class="n">${blank(v) ? "" : Math.round(v)}</span></div>`;
}

// Record column: a colored tag for the kind of record, with "+N more" in small type (looks only)
function recordTag(v) {
  if (blank(v)) return "";
  const m = String(v).match(/^(.*?)\s*\(\+(\d+) more\)$/);
  const text = m ? m[1] : String(v);
  const t = text.toLowerCase();
  const kind = t.includes("subdivision") ? "subdivision" : /bid/.test(t) ? "bid" : t.includes("contract awarded") ? "awarded" : t.includes("contract") ? "contract" : t.includes("permit") ? "permit" : "";
  return `<span class="record${kind ? " " + kind : ""}"><b>${esc(text)}</b>${m ? `<small>+${m[2]} more</small>` : ""}</span>`;
}

const COL = {
  name: { label: "Company", cls: "name" },
  county_short: { label: "Counties" },
  county: { label: "County" },
  lead_type: { label: "Lead type" },
  relevance_level: { label: "Loader fit" },
  sales_score: { label: "Sales", type: "score" },
  rental_score: { label: "Rental", type: "score" },
  date: { label: "Date", nowrap: true },
  role: { label: "Record", type: "record" },
  detail: { label: "Details", type: "clip" },
  trade: { label: "Trade" },
  url: { label: "Source", type: "link" },
  record_no: { label: "Record no.", nowrap: true },
  amount: { label: "Amount", type: "money" },
};
const cols = (...keys) => keys.map((k) => (typeof k === "string" ? { key: k, ...COL[k] } : { ...COL[k.key], ...k }));

function dataTable(rows, columns, { onClick, canClick = () => true, height, page = 200 } = {}) {
  const wrap = html(`<div><div class="table-wrap"${height ? ` style="max-height:${height}px"` : ""}></div><div class="more"></div></div>`);
  let sortKey = null, asc = false, shown = page;
  const draw = () => {
    let list = rows;
    if (sortKey) {
      list = sortDesc(rows, [sortKey]);
      if (asc) { const filled = list.filter((r) => !blank(r[sortKey])).reverse(); list = filled.concat(list.filter((r) => blank(r[sortKey]))); }
    }
    const head = columns.map((c) => `<th data-k="${c.key}" class="${["score", "money", "num"].includes(c.type) ? "num" : ""}"${c.width ? ` style="width:${c.width}"` : ""}>${esc(c.label)}${sortKey === c.key ? `<span class="arrow">${asc ? "↑" : "↓"}</span>` : ""}</th>`).join("");
    const body = list.slice(0, shown).map((r, i) => `<tr data-i="${i}"${onClick && canClick(r) ? ' class="clickable"' : ""}>${columns.map((c) => {
      const v = r[c.key];
      if (c.type === "score") return `<td>${scoreCell(v, c.key === "rental_score")}</td>`;
      if (c.type === "record") return `<td>${recordTag(v)}</td>`;
      if (c.type === "money") return `<td class="num">${fmtMoney(v) || c.empty || ""}</td>`;
      if (c.type === "num") return `<td class="num">${blank(v) ? "" : fmtInt(v)}</td>`;
      if (c.type === "link") return `<td>${v ? `<a href="${esc(v)}" target="_blank" rel="noopener">Open</a>` : ""}</td>`;
      if (c.type === "clip") return `<td class="clip" title="${esc(v)}">${esc(v)}</td>`;
      return `<td class="${c.cls || ""}"${c.nowrap ? ' style="white-space:nowrap"' : ""}>${esc(blank(v) ? "" : v)}</td>`;
    }).join("")}</tr>`).join("");
    wrap.firstElementChild.innerHTML = `<table class="dt"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
    // Phones show each row as a card (see "phone cards" in app.css); each cell carries its column name for that view.
    wrap.firstElementChild.querySelectorAll("tbody tr").forEach((tr) => [...tr.children].forEach((td, i) => { td.dataset.k = columns[i].key; }));
    wrap.firstElementChild.querySelectorAll("th").forEach((th) => th.addEventListener("click", () => {
      const k = th.dataset.k;
      if (sortKey === k) asc = !asc; else { sortKey = k; asc = !["score", "money", "num"].includes(columns.find((c) => c.key === k).type) && k !== "date"; }
      draw();
    }));
    if (onClick) wrap.firstElementChild.querySelectorAll("tbody tr.clickable").forEach((tr) => tr.addEventListener("click", (e) => {
      if (e.target.closest("a")) return;
      onClick(list[Number(tr.dataset.i)]);
    }));
    const more = wrap.lastElementChild;
    more.innerHTML = list.length > shown ? `<button class="btn" type="button">Show ${Math.min(page, list.length - shown)} more (of ${list.length.toLocaleString()})</button>` : "";
    if (more.firstElementChild) more.firstElementChild.addEventListener("click", () => { shown += page; draw(); });
  };
  draw();
  return wrap;
}

// ---------------------------------------------------------------------------
// Small controls
// ---------------------------------------------------------------------------
function pills(options, selected, onChange, { multi = true } = {}) {
  const box = html(`<div class="pills"></div>`);
  const draw = () => {
    box.innerHTML = options.map((o) => `<button type="button" class="pill${selected.includes(o) ? " on" : ""}">${esc(o)}</button>`).join("");
    box.querySelectorAll("button").forEach((b, i) => b.addEventListener("click", () => {
      const o = options[i];
      if (multi) selected = selected.includes(o) ? selected.filter((x) => x !== o) : [...selected, o];
      else selected = [o];
      draw();
      onChange(selected);
    }));
  };
  draw();
  return box;
}

function select(labelText, options, value, onChange, fmt = (x) => x) {
  const f = html(`<label class="field">${labelText ? `<span>${esc(labelText)}</span>` : ""}<select>${options.map((o) => `<option value="${esc(o)}"${String(o) === String(value) ? " selected" : ""}>${esc(fmt(o))}</option>`).join("")}</select></label>`);
  f.querySelector("select").addEventListener("change", (e) => onChange(e.target.value));
  return f;
}

// ---------------------------------------------------------------------------
// Pop-up dialog with a back button for nested views (project -> company)
// ---------------------------------------------------------------------------
const dialog = $("#dialog");
const dialogStack = [];
function openDialog(render) {
  dialogStack.push(render);
  if (!dialog.open) dialog.showModal(); // open first: some browsers (Safari) keep the old scroll position on a closed dialog
  drawDialog();
}
function drawDialog() {
  const body = $("#dialog-body");
  body.innerHTML = "";
  if (dialogStack.length > 1) {
    const back = html(`<button class="back" type="button">← Back</button>`);
    back.addEventListener("click", () => { dialogStack.pop(); drawDialog(); });
    body.appendChild(back);
  }
  dialogStack[dialogStack.length - 1](body);
  dialog.scrollTop = 0; // every profile opens at the top
  requestAnimationFrame(() => { dialog.scrollTop = 0; });
}
dialog.addEventListener("close", () => { dialogStack.length = 0; $("#dialog-body").innerHTML = ""; dialog.scrollTop = 0; });
$(".dialog-close").addEventListener("click", () => dialog.close());
dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
const openCompany = (key) => openDialog((body) => companyDetail(body, key, true));
const openProject = (ccsj) => openDialog((body) => projectDetail(body, ccsj));

// ---------------------------------------------------------------------------
// Company profile
// ---------------------------------------------------------------------------
// Top of the profile: address, phone and counties in one tidy list, with where the address and phone came from underneath.
function profileFacts(c) {
  const rows = [];
  const sources = [];
  if (!blank(c.address)) {
    rows.push(["Address", esc(c.address)]);
    const [page] = readableSource(c.address_url);
    const src = esc(str(c.address_source) || "public record");
    sources.push(page ? `<a href="${esc(page)}" target="_blank" rel="noopener">${src}</a>` : src);
  }
  if (!blank(c.phone)) {
    const digits = str(c.phone).replace(/\D/g, "");
    rows.push(["Phone", `<a href="tel:+1${digits}">${esc(c.phone)}</a>`]);
    sources.push(`<a href="${SOURCES.state_vendors.page}" target="_blank" rel="noopener">${esc(str(c.phone_source) || "public record")}</a>`);
  }
  if (!rows.length) rows.push(["Contact", '<span class="dr-note">No publicly listed business address or phone found yet.</span>']);
  if (!blank(c.counties)) rows.push(["Counties", esc(c.counties)]);
  return `<dl class="profile-facts">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
    ${sources.length ? `<p class="profile-source">${label("fact").replace('class="badge', 'class="badge first')} ${sources.length > 1 ? "Address and phone" : rows[0][0]} from ${sources.join(" and ")}</p>` : ""}`;
}

function companyDetail(root, key, inDialog = false) {
  const c = D.companyByKey.get(key);
  if (!c) { root.appendChild(html(`<div class="info">Company not found.</div>`)); return; }
  const ev = sortDesc(D.evidence.filter((e) => e.company_key === key), ["date"]).map((e) => {
    const [page, rec] = readableSource(e.url);
    return { ...e, date: str(e.date).slice(0, 10), url: page, record_no: rec };
  });
  const hasProject = (e) => !blank(e.ccsj) && (D.txdot_projects.some((p) => p.ccsj === e.ccsj) || D.txdot_let_projects.some((p) => p.ccsj === e.ccsj));
  const meta = [c.trade, c.city].filter((x) => !blank(x) && x !== "—");
  const loader = !blank(c.relevance_reasons) ? c.relevance_reasons : "No loader-related work found in the public records yet.";
  root.appendChild(frag(`
    ${inDialog ? '<p class="dr-note" style="margin:0 0 0.5rem">Company profile</p>' : ""}
    <h2 class="title" style="margin:0">${esc(c.name)}</h2>
    ${meta.length ? `<p class="profile-sub">${esc(meta.join(" · "))}</p>` : ""}
    ${profileFacts(c)}
    ${metrics([["TxDOT wins (24 mo)", fmtInt(c.txdot_wins_24m || 0)], ["TxDOT bids (24 mo)", fmtInt(c.txdot_bids_24m || 0)],
      ["Federal awards (24 mo)", fmtInt(c.federal_awards_24m || 0)], ["New permits (12 mo)", fmtInt(c.recent_permits || 0)]])}
    <div class="cols-2">
      <div><b>What they've been up to</b>${activityList(c)}</div>
      <div><b>Why a compact loader may fit</b>${reasonList(loader)}</div>
    </div>
    <p class="caption">Loader fit shows possible equipment uses based on the documented work, not a confirmed need.
      Dirt Report has no information about this company's fleet or purchase plans.</p>
    <p style="margin:1.5rem 0 0.5rem"><b>Public records</b></p>
    ${ev.some(hasProject) ? '<p class="caption">Click a TxDOT record to see the project.</p>' : ""}`));
  root.appendChild(dataTable(ev.map((e) => ({ ...e, role: e.role })), cols("date", "role", "county", { key: "detail", label: "Details" }, "amount", "url", "record_no"),
    { canClick: hasProject, onClick: (e) => openProject(e.ccsj) }));
  root.appendChild(html(`<p class="caption">Source opens the public dataset's web page. Search there for the record number to find this entry.</p>`));
}

// ---------------------------------------------------------------------------
// Project details (TxDOT)
// ---------------------------------------------------------------------------
// TxDOT's award lists and contract records decide who won; until then the lowest bid is only a "Low bidder".
const resultOf = (b) => D.resultOf.get(`${b.ccsj}|${b.let_date}`);
function bidRole(b) {
  const award = resultOf(b);
  const low = b.rank === 1;
  if (award && award.decision === "Awarded" && b.company_key === award.company_key) return "Contract awarded";
  if (award && low) return award.decision === "Awarded" ? "Low bid (not awarded)" : `Low bid (${award.decision.toLowerCase()})`;
  return low ? "Low bidder" : blank(b.rank) ? "Bidder" : `Bidder (rank ${b.rank})`;
}

function awardLine(a) {
  if (a.decision === "Awarded" && a.confirmed_by !== "txdot_awards") return `Awarded to ${a.contractor}.${blank(a.award_date) ? "" : ` Contract signed ${a.award_date}.`}`;
  if (a.decision === "Awarded") return `Awarded to ${a.contractor} on ${a.award_date}${isWon(a.conditional) ? ". The award depended on conditions such as outside funding" : ""}.`;
  return a.decision === "Rejected" ? `TxDOT rejected the bids on ${a.award_date}.` : `TxDOT put off the award decision on ${a.award_date}.`;
}

function projectDetail(root, ccsj) {
  const rows = D.txdot_projects.filter((p) => p.ccsj === ccsj);
  const letRows = D.txdot_let_projects.filter((p) => p.ccsj === ccsj);
  const fromProjects = rows.length > 0;
  const p = rows[0] || letRows[0];
  if (!p) { root.appendChild(html(`<div class="info">Project not found.</div>`)); return; }
  const rel = D.project_relevance.find((r) => r.ccsj === ccsj);
  const let_ = !blank(p.actual_let_date);
  const when = let_ ? p.actual_let_date : (p.estimated_let_date || p.let_date);
  const facts = [p.type_of_work, p.highway, p.city, p.status].filter((x) => !blank(x));
  const [page, record] = readableSource(p.source_url);
  root.appendChild(frag(`
    <p class="dr-note" style="margin:0 0 0.5rem">Project details</p>
    <h2 class="title">${esc(p.project_name || ccsj)}</h2>
    ${!blank(p.description) ? `<p>${esc(p.description)}</p>` : ""}
    ${metrics([["County", p.county || "—"], [let_ ? "Let date" : "Est. letting", str(when).slice(0, 10) || "—"],
      ["Est. cost", money(fromProjects ? p.estimated_cost : p.engineer_estimate)], ["Working days", blank(p.working_days) || !p.working_days ? "—" : fmtInt(p.working_days)]])}
    ${facts.length ? `<p class="caption">${esc(facts.join(" · "))}</p>` : ""}
    ${rel && !blank(rel.reasons) ? `<p><b>Why a compact loader may fit</b> ${label("inference")}</p><ul>${rel.reasons.split("; ").map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
    ${page ? `<p><a href="${esc(page)}" target="_blank" rel="noopener">Open the TxDOT dataset</a>${record ? ` and search for ${esc(record)}` : ""}</p>` : ""}
    <p style="margin:1.25rem 0 0.5rem"><b>Companies on this project</b> ${label("fact")}</p>`));
  const bids = D.txdot_bids.filter((b) => b.ccsj === ccsj).sort((a, b) => (a.rank ?? 1e9) - (b.rank ?? 1e9));
  const holders = D.txdot_planholders.filter((h) => h.ccsj === ccsj);
  const award = bids.map(resultOf).filter(Boolean).sort((a, b) => (a.let_date < b.let_date ? 1 : -1))[0]; // newest decision
  const rebid = award && bids.map((b) => str(b.let_date)).sort().pop() > award.let_date ? ` It was bid again on ${bids.map((b) => str(b.let_date)).sort().pop()}.` : "";
  if (award) root.appendChild(html(`<p class="caption">${esc(awardLine(award) + rebid)} <a href="${esc(award.source_url)}" target="_blank" rel="noopener">${award.confirmed_by === "txdot_awards" ? "See TxDOT's award list</a>" : `See TxDOT's contract records</a> and search for ${esc(award.confirmed_by === "txdot_bonding" ? ccsj.replace(/-/g, "") : ccsj)}`}</p>`));
  let people = [
    ...bids.map((b) => ({ company_key: b.company_key, name: b.vendor_name, amount: b.bid_amount,
      role: bidRole(b) })),
    ...holders.map((h) => ({ company_key: h.company_key, name: h.vendor_name, amount: null, role: "Holds plans (bidding now)" })),
  ];
  if (!people.length) {
    root.appendChild(html(`<p class="caption">No companies are named yet. Bidders appear once TxDOT advertises the project for bids.</p>`));
    return;
  }
  people = uniqueBy(people, (r) => r.company_key).map((r) => ({ ...r, sales_score: D.companyByKey.get(r.company_key)?.sales_score ?? null }));
  root.appendChild(html(`<p class="caption">Click a company to see its profile.</p>`));
  root.appendChild(dataTable(people, cols("name", "role", { key: "amount", label: "Bid" }), { onClick: (r) => openCompany(r.company_key) }));
}

// ---------------------------------------------------------------------------
// Map (Leaflet). OpenStreetMap's free tiles need no key; app.css darkens them to match the theme.
// ---------------------------------------------------------------------------
function makeMap(el, points, { color, tooltip, onClick }) {
  const map = L.map(el, { scrollWheelZoom: false, preferCanvas: true });
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 19, className: "dark-tiles",
  }).addTo(map);
  const latlngs = [];
  for (const p of points) {
    const ll = [p.latitude, p.longitude];
    latlngs.push(ll);
    L.circleMarker(ll, { radius: 6, color: "#151515", weight: 1, fillColor: color(p), fillOpacity: 0.9 })
      .bindTooltip(tooltip(p), { className: "dr-tip", direction: "top" })
      .on("click", () => onClick(p))
      .addTo(map);
  }
  if (latlngs.length) map.fitBounds(latlngs, { padding: [30, 30], maxZoom: 12 });
  else map.setView([30.0, -95.6], 7);
  map.on("focus", () => map.scrollWheelZoom.enable());
  return map;
}

// ---------------------------------------------------------------------------
// Pages
// ---------------------------------------------------------------------------
const S = { // page settings kept while you move around
  feedGroups: ["New permits", "New subdivisions", "Lowest bids"], feedOrder: "Newest first", feedDays: 90,
  county: "Harris",
  leadTypes: ["Project activity", "New business"], rankBy: "Best sales leads", fit: ["High", "Medium"], search: "",
  companySearch: "", company: null,
  layer: "TxDOT projects", timing: ["Upcoming", "Let"], projFit: ["High", "Medium"], hasContact: true,
  seasonType: "TxDOT lettings",
};

/** Newest registered businesses table, shown on the Overview and Companies pages. */
function newBusinesses(main, comp) {
  main.appendChild(frag(`<h2>New businesses</h2><p class="caption">Businesses in loader-heavy trades that registered in the last 12 months —
    new companies often need their first machines. Newest first.</p>`));
  const nb = sortDesc(comp.filter((c) => c.lead_type === "New business"), ["permit_date", "sales_score"]).slice(0, 50)
    .map((c) => ({ ...c, permit_date: str(c.permit_date).slice(0, 10) }));
  main.appendChild(dataTable(nb, cols({ key: "permit_date", label: "Registered", nowrap: true }, "name", "trade", "county_short"),
    { height: 380, onClick: (r) => openCompany(r.company_key) }));
}

function pageOverview(main) {
  const counties = selectedCounties();
  const set = new Set(counties);
  const comp = companiesIn(counties);
  const today = todayISO();
  const proj = D.txdot_projects.filter((p) => set.has(p.county));
  const upcoming = proj.filter((p) => blank(p.actual_let_date) && str(p.estimated_let_date) >= today);
  main.appendChild(frag(`
    <h1>Overview</h1>
    <p>Compact-loader prospects in Southeast Texas, built from public records.</p>
    ${metrics([["Companies identified", fmtInt(comp.length)], ["With project activity", fmtInt(comp.filter((c) => c.lead_type === "Project activity").length)],
      ["New businesses (12 mo)", fmtInt(comp.filter((c) => c.lead_type === "New business").length)], ["Upcoming TxDOT projects", fmtInt(upcoming.length)]])}
    <h2>Recent public records</h2>
    <p class="caption">New permits, subdivision plats, contract wins and bids tied to a named company — signs a company may be in the market.
      Click a company to open its profile.</p>`));
  const feedBox = document.createElement("div");
  const drawFeed = () => {
    feedBox.innerHTML = "";
    const groups = S.feedGroups.length ? S.feedGroups : FEED_GROUPS;
    const start = daysAgoISO(S.feedDays);
    const compByKey = new Map(comp.map((c) => [c.company_key, c]));
    let feed = [];
    for (const e0 of D.evidence) {
      if (!set.has(e0.county)) continue;
      const e = { ...e0 };
      if (e.source === "txdot_planholders") e.date = today; // open lettings are current activity
      const d = str(e.date);
      if (!(d >= start && d <= today)) continue;
      if (!inRecordGroups(e, groups)) continue;
      const c = compByKey.get(e.company_key);
      if (!c || !["High", "Medium"].includes(c.relevance_level)) continue;
      feed.push({ ...e, date: d.slice(0, 10), sales_score: c.sales_score, rental_score: c.rental_score });
    }
    feed = uniqueBy(feed, (e) => `${e.company_key}|${e.source}|${e.date}`);
    const counts = new Map();
    feed.forEach((e) => counts.set(e.company_key, (counts.get(e.company_key) || 0) + 1));
    feed = uniqueBy(sortDesc(feed, ["date"]), (e) => e.company_key).map((e) => {
      const more = counts.get(e.company_key) - 1;
      return { ...e, role: e.role + (more > 0 ? ` (+${more} more)` : "") };
    });
    const sortCols = { "Best sales leads first": ["sales_score", "date"], "Best rental leads first": ["rental_score", "date"], "Newest first": ["date", "sales_score"] }[S.feedOrder];
    feed = sortDesc(feed, sortCols);
    feedBox.appendChild(html(`<p class="count">${fmtInt(feed.length)} companies with new records</p>`));
    feedBox.appendChild(dataTable(feed, cols("date", "name", "role", { key: "amount", empty: "—" }, "county"), { height: 420, onClick: (r) => openCompany(r.company_key) }));
  };
  main.appendChild(pills(FEED_GROUPS, S.feedGroups, (v) => { S.feedGroups = v; drawFeed(); }));
  const row = html(`<div class="row"></div>`);
  row.appendChild(select("", ["Newest first", "Best sales leads first", "Best rental leads first"], S.feedOrder, (v) => { S.feedOrder = v; drawFeed(); }));
  row.appendChild(select("", [30, 60, 90, 180], S.feedDays, (v) => { S.feedDays = Number(v); drawFeed(); }, (d) => `Last ${d} days`));
  main.appendChild(row);
  main.appendChild(feedBox);
  drawFeed();

  newBusinesses(main, comp);

  main.appendChild(html("<hr>"));
  const two = html(`<div class="cols-2"><div><h3>Top sales leads</h3></div><div><h3>Top rental leads</h3></div></div>`);
  two.children[0].appendChild(dataTable(sortDesc(comp, ["sales_score"]).slice(0, 10), cols("name", "county_short"), { onClick: (r) => openCompany(r.company_key) }));
  two.children[1].appendChild(dataTable(sortDesc(comp, ["rental_score"]).slice(0, 10), cols("name", "county_short"), { onClick: (r) => openCompany(r.company_key) }));
  main.appendChild(two);
  main.appendChild(frag(disclaimer()));
}

function pageCounty(main) {
  main.appendChild(html(`<h1>Leads by County</h1>`));
  main.appendChild(select("County", COUNTIES, S.county, (v) => { S.county = v; route(); }));
  const county = S.county;
  const comp = companiesIn([county]);
  const fit = new Map(comp.map((c) => [c.company_key, c.relevance_level]));
  const ev = D.evidence.filter((e) => e.county === county);
  main.appendChild(frag(`<h2>Recent public records</h2><p class="caption">Newest records tied to a company in this county (High and Medium loader fit).
    Click a company to open its profile and source links.</p>`));
  if (!ev.length) { main.appendChild(html(`<div class="info">No public records found for ${esc(county)} County in the current sources.</div>`)); return; }
  const today = todayISO();
  const recent = sortDesc(ev.filter((e) => str(e.date) <= today && ["High", "Medium"].includes(fit.get(e.company_key))), ["date"])
    .slice(0, 60).map((e) => ({ ...e, date: str(e.date).slice(0, 10) }));
  main.appendChild(dataTable(recent, cols("date", "name", "role", "detail"), { height: 380, onClick: (r) => openCompany(r.company_key) }));

  const two = html(`<div class="cols-2" style="margin-top:2rem"><div><h3>Top sales leads</h3></div><div><h3>Top rental leads</h3></div></div>`);
  two.children[0].appendChild(dataTable(sortDesc(comp, ["sales_score"]).slice(0, 12), cols("name", "relevance_level"), { onClick: (r) => openCompany(r.company_key) }));
  two.children[1].appendChild(dataTable(sortDesc(comp, ["rental_score"]).slice(0, 12), cols("name", "relevance_level"), { onClick: (r) => openCompany(r.company_key) }));
  main.appendChild(two);
  const proj = D.txdot_projects.filter((p) => p.county === county);
  const sp = D.site_permits.filter((p) => p.county === county);
  main.appendChild(frag(`<p style="margin-top:2rem"><b>Data coverage in ${esc(county)} County</b> ${label("derived")}</p>
    ${metrics([["Companies", fmtInt(comp.length)], ["Public records", fmtInt(ev.length)], ["TxDOT projects", fmtInt(proj.length)], ["City permits (site work)", fmtInt(sp.length)]])}
    ${disclaimer()}`));
}

function pageLeads(main) {
  const comp = companiesIn(selectedCounties());
  main.appendChild(frag(`<h1>Leads Search</h1>
    <p>${label("inference").replace('class="badge', 'class="badge first')} Leads are ranked from public records (wins, bids, permits, how recent
      and how close the work is to compact-loader work), best first. Select a lead to see what the company has been up to.</p>
    <p style="margin-bottom:0"><b>Which companies to include</b></p>`));
  const results = document.createElement("div");
  const draw = () => {
    results.innerHTML = "";
    const types = S.leadTypes.length ? S.leadTypes : Object.keys(LEAD_TYPES);
    const sortCol = S.rankBy === "Best sales leads" ? "sales_score" : "rental_score";
    const q = S.search.trim().toLowerCase();
    const view = sortDesc(comp.filter((c) => types.includes(c.lead_type) && S.fit.includes(c.relevance_level)
      && (!q || str(c.name).toLowerCase().includes(q))), [sortCol]);
    results.appendChild(html(`<p class="count">${fmtInt(view.length)} leads</p>`));
    results.appendChild(dataTable(view, cols("name", "lead_type", "county_short", "relevance_level"),
      { height: 460, onClick: (r) => openCompany(r.company_key) }));
    const btn = html(`<button class="btn" type="button" style="margin-top:0.75rem">Download these leads (CSV, opens in Excel)</button>`);
    btn.addEventListener("click", () => {
      const fields = Object.keys(D.companies[0] || {}).filter((k) => !["company_key", "county_short", "address_url"].includes(k));
      const csv = Papa.unparse({ fields, data: view.map((r) => fields.map((f) => r[f] ?? "")) });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob(["\ufeff" + csv], { type: "text/csv" }));
      a.download = `dirt-report-leads-${todayISO()}.csv`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    results.appendChild(btn);
  };
  main.appendChild(pills(Object.keys(LEAD_TYPES), S.leadTypes, (v) => { S.leadTypes = v; draw(); }));
  main.appendChild(html(`<ul class="lead-types">${Object.entries(LEAD_TYPES).map(([k, v]) => `<li><b>${esc(k)}</b> — ${esc(v)}</li>`).join("")}</ul>`));
  const row = html(`<div class="row"></div>`);
  const rank = html(`<div class="field"><span>Rank by</span><div class="row" style="margin:0;gap:1rem">${["Best sales leads", "Best rental leads"].map((o) =>
    `<label class="toggle"><input type="radio" name="rank" value="${o}"${S.rankBy === o ? " checked" : ""}>${o}</label>`).join("")}</div></div>`);
  rank.querySelectorAll("input").forEach((i) => i.addEventListener("change", () => { S.rankBy = i.value; draw(); }));
  row.appendChild(rank);
  const fitField = html(`<div class="field" title="How closely the company's documented work or trade matches compact-loader work."><span>Loader fit</span></div>`);
  fitField.appendChild(pills(["High", "Medium", "Low", "None"], S.fit, (v) => { S.fit = v; draw(); }));
  fitField.lastElementChild.style.margin = "0";
  row.appendChild(fitField);
  main.appendChild(row);
  const search = html(`<label class="field" style="margin-bottom:0.5rem"><span>Search company name</span><input type="search" placeholder="e.g. excavation, landscaping…" value="${esc(S.search)}" style="max-width:520px"></label>`);
  search.querySelector("input").addEventListener("input", (e) => { S.search = e.target.value; draw(); });
  main.appendChild(search);
  main.appendChild(results);
  draw();
  main.appendChild(frag(disclaimer()));
}

function pageCompanies(main) {
  const comp = companiesIn(selectedCounties()).sort((a, b) => str(a.name).localeCompare(str(b.name)));
  main.appendChild(html(`<h1>Companies</h1>`));
  if (!comp.length) { main.appendChild(html(`<div class="info">No companies in the selected counties.</div>`)); return; }
  const box = html(`<div class="field" style="max-width:640px"><span>Find a company</span><input type="search" placeholder="Start typing a name…" value="${esc(S.companySearch)}"><div class="search-results" hidden></div></div>`);
  const input = box.querySelector("input"), list = box.querySelector(".search-results");
  const detail = document.createElement("div");
  detail.style.marginTop = "1.5rem";
  const showList = () => {
    const q = input.value.trim().toLowerCase();
    if (!q) { list.hidden = true; return; }
    const hits = comp.filter((c) => str(c.name).toLowerCase().includes(q)).slice(0, 50);
    list.hidden = false;
    list.innerHTML = hits.length ? hits.map((c, i) => `<button type="button" data-i="${i}">${esc(c.name)} <span class="c">· ${esc(c.county_short)}</span></button>`).join("")
      : `<div class="caption" style="padding:0.5rem 0.75rem;margin:0">No matching company.</div>`;
    list.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      S.company = hits[Number(b.dataset.i)].company_key; input.value = hits[Number(b.dataset.i)].name; S.companySearch = input.value;
      list.hidden = true; drawDetail();
    }));
  };
  const drawDetail = () => {
    detail.innerHTML = "";
    if (S.company && D.companyByKey.has(S.company)) companyDetail(detail, S.company);
    else detail.appendChild(html(`<p class="caption">${fmtInt(comp.length)} companies in the selected counties.</p>`));
  };
  input.addEventListener("input", () => { S.companySearch = input.value; showList(); });
  input.addEventListener("focus", showList);
  main.appendChild(box);
  main.appendChild(detail);
  drawDetail();
  newBusinesses(main, companiesIn(selectedCounties()));
  main.appendChild(frag(disclaimer()));
}

function projectContacts() {
  const out = new Map();
  for (const [ccsj, g0] of groupBy(D.txdot_bids, "ccsj")) {
    const newest = g0.reduce((d, b) => (str(b.let_date) > d ? str(b.let_date) : d), ""); // a rejected project can be bid again
    const g = g0.filter((b) => str(b.let_date) === newest).sort((a, b) => (a.rank ?? 1e9) - (b.rank ?? 1e9));
    const winner = g.find((b) => bidRole(b) === "Contract awarded");
    const low = g.filter((b) => isWon(b.won));
    const pick = winner || low[0] || g[0];
    const role = bidRole(pick);
    const given = resultOf(pick);
    const outsider = !winner && given && given.decision === "Awarded"; // awarded to a company with no saved bid
    const what = winner ? "Awarded" : role.startsWith("Low bid (") ? role : "Low bidder";
    out.set(ccsj, { contact: (outsider ? `Awarded: ${given.contractor}` : `${what}: ${pick.vendor_name}`) + (g.length > 1 ? ` (+${g.length - 1} bidders)` : ""), contact_key: pick.company_key });
  }
  for (const [ccsj, g] of groupBy(D.txdot_planholders, "ccsj")) {
    if (out.has(ccsj)) continue;
    const names = g.map((h) => h.vendor_name);
    out.set(ccsj, { contact: "Plan holders: " + names.slice(0, 2).join(", ") + (names.length > 2 ? ` (+${names.length - 2})` : ""), contact_key: g[0].company_key });
  }
  return out;
}

function pageProjects(main) {
  const counties = new Set(selectedCounties());
  main.appendChild(html(`<h1>Projects Map</h1>`));
  main.appendChild(pills(["TxDOT projects", "New permitted sites", "Houston site permits"], [S.layer], (v) => { S.layer = v[0]; route(); }, { multi: false }));
  const body = document.createElement("div");
  main.appendChild(body);
  if (S.layer === "New permitted sites") permittedSites(body, counties);
  else if (S.layer === "Houston site permits") houstonPermits(body, counties);
  else txdotProjects(body, counties);
}

function txdotProjects(root, counties) {
  if (!D.txdot_projects.length) { root.appendChild(html(`<div class="info">No TxDOT project data yet.</div>`)); return; }
  root.appendChild(frag(`<p>${label("fact").replace('class="badge', 'class="badge first')} TxDOT projects with the companies bidding on them.
    ${label("inference")} Loader fit comes from bid items when available, otherwise the work type.</p>`));
  const rel = new Map(uniqueBy(D.project_relevance, (r) => r.ccsj).map((r) => [r.ccsj, r]));
  const contacts = projectContacts();
  const today = todayISO();
  const proj = D.txdot_projects.filter((p) => counties.has(p.county)).map((p) => {
    const r = rel.get(p.ccsj), c = contacts.get(p.ccsj);
    const relevance = r && !blank(r.relevance) ? Math.round(r.relevance) : 0;
    return { ...p, loader_fit: { 3: "High", 2: "Medium", 1: "Low" }[relevance] || "None", contact: c ? c.contact : "Not advertised yet",
      timing: !blank(p.actual_let_date) ? "Let" : str(p.estimated_let_date) >= today ? "Upcoming" : "Past estimate",
      when: !blank(p.actual_let_date) ? p.actual_let_date : p.estimated_let_date };
  });
  const filters = html(`<div class="row"></div>`);
  const f1 = html(`<div class="field"><span>Status</span></div>`);
  f1.appendChild(pills(["Upcoming", "Let", "Past estimate"], S.timing, (v) => { S.timing = v; draw(); }));
  const f2 = html(`<div class="field"><span>Loader fit</span></div>`);
  f2.appendChild(pills(["High", "Medium", "Low", "None"], S.projFit, (v) => { S.projFit = v; draw(); }));
  [f1, f2].forEach((f) => (f.lastElementChild.style.margin = "0"));
  const f3 = html(`<label class="toggle" style="margin-bottom:0.4rem"><input type="checkbox"${S.hasContact ? " checked" : ""}>Only projects with companies named</label>`);
  f3.querySelector("input").addEventListener("change", (e) => { S.hasContact = e.target.checked; draw(); });
  filters.append(f1, f2, f3);
  root.appendChild(filters);
  const out = document.createElement("div");
  root.appendChild(out);
  let map = null;
  const draw = () => {
    if (map) { map.remove(); map = null; }
    out.innerHTML = "";
    let view = proj.filter((p) => S.timing.includes(p.timing) && S.projFit.includes(p.loader_fit));
    if (S.hasContact) view = view.filter((p) => p.contact !== "Not advertised yet");
    view = sortDesc(view, ["when"]);
    const mapped = view.filter((p) => !blank(p.latitude) && !blank(p.longitude));
    out.appendChild(html(`<p><b>${fmtInt(view.length)} projects</b> · ${fmtInt(mapped.length)} with TxDOT map coordinates · click a point on the map or a project in the table for details</p>`));
    if (mapped.length) {
      out.appendChild(html(`<p class="caption"><span class="dot" style="background:${FIT_COLORS.High}"></span>orange = High loader fit ·
        <span class="dot" style="background:${FIT_COLORS.Medium}"></span>light orange = Medium · hover for details, click for the full project</p>`));
      const el = html(`<div class="map"></div>`);
      out.appendChild(el);
      map = makeMap(el, mapped, { color: (p) => FIT_COLORS[p.loader_fit],
        tooltip: (p) => `<b>${esc(p.project_name || "—")}</b><br>${esc(p.contact)}<br>${esc(p.county)} County · letting ${esc(p.when || "—")}`,
        onClick: (p) => openProject(p.ccsj) });
    }
    out.appendChild(dataTable(view, cols({ key: "project_name", label: "Project", cls: "name" }, { key: "contact", label: "Companies to contact" }, "county",
      { key: "when", label: "Letting", nowrap: true }, { key: "loader_fit", label: "Loader fit" }), { height: 380, onClick: (p) => openProject(p.ccsj) }));
    out.appendChild(frag(disclaimer()));
  };
  draw();
}

function permittedSites(root, counties) {
  root.appendChild(frag(`<p>${label("fact").replace('class="badge', 'class="badge first')} Sites granted a TCEQ permit in the last 2 years, with the company that holds it.
    New wastewater plants usually mean a new subdivision; industrial permits mean a new or expanding yard or plant.</p>`));
  const sites = sortDesc([
    ...D.tceq_wastewater.map((r) => ({ ...r, name: r.permittee, kind: "New wastewater plant" })),
    ...D.tceq_industrial.map((r) => ({ ...r, name: r.operator, kind: "New industrial facility" })),
  ].filter((s) => counties.has(s.county)).map((s) => {
    const c = D.companyByKey.get(s.company_key);
    return { ...s, date: str(s.permit_start).slice(0, 10), sales_score: c ? c.sales_score : null, rental_score: c ? c.rental_score : null };
  }), ["date"]);
  if (!D.tceq_wastewater.length && !D.tceq_industrial.length) {
    root.appendChild(html(`<div class="info">No permitted-site data yet. It appears after the next daily update.</div>`)); return;
  }
  const mapped = sites.filter((s) => !blank(s.latitude) && !blank(s.longitude));
  if (mapped.length) {
    root.appendChild(html(`<p class="caption"><span class="dot" style="background:${FIT_COLORS.High}"></span>orange = new wastewater plant ·
      <span class="dot" style="background:${FIT_COLORS.Medium}"></span>light orange = new industrial facility · click a point or a company for the profile</p>`));
    const el = html(`<div class="map"></div>`);
    root.appendChild(el);
    makeMap(el, mapped, { color: (s) => (s.kind === "New wastewater plant" ? FIT_COLORS.High : FIT_COLORS.Medium),
      tooltip: (s) => `<b>${esc(s.name)}</b><br>${esc(s.site_name || "—")}<br>${esc(s.kind)} · ${esc(s.date || "—")}`,
      onClick: (s) => openCompany(s.company_key) });
  }
  root.appendChild(dataTable(sites, cols("date", "name", { key: "site_name", label: "Site" }, { key: "kind", label: "Permit" }),
    { height: 380, onClick: (s) => openCompany(s.company_key) }));
  root.appendChild(frag(disclaimer()));
}

function houstonPermits(root, counties) {
  root.appendChild(frag(`<p>${label("fact").replace('class="badge', 'class="badge first')} City of Houston weekly permits for site work, new construction and demolition.
    <b>The city does not publish contractor names</b>, so use the address to investigate who is on site. County is matched from the ZIP code.</p>`));
  if (!D.site_permits.length) { root.appendChild(html(`<div class="info">No Houston permit data yet. It appears after the next daily update.</div>`)); return; }
  const sp = sortDesc(D.site_permits.filter((p) => counties.has(p.county)), ["permit_date"]);
  root.appendChild(html(`<p><b>${fmtInt(sp.length)} permits</b> · latest week published: ${esc(sp.length ? sp[0].permit_date : "—")}</p>`));
  root.appendChild(dataTable(sp, cols({ key: "permit_date", label: "Date", nowrap: true }, { key: "address", label: "Address" }, { key: "zip", label: "ZIP" },
    { key: "permit_type", label: "Type", nowrap: true }, { key: "comments", label: "Work described" }), { height: 480 }));
  root.appendChild(frag(disclaimer()));
}

function pageData(main) {
  const runs = D.source_runs || [];
  const rows = Object.entries(SOURCES).map(([key, s]) => {
    const r = runs.filter((x) => x.source === key).sort((a, b) => str(a.run_at).localeCompare(str(b.run_at)));
    const ok = r.filter((x) => x.status === "ok");
    const last = r[r.length - 1];
    return { source: s.name, last_ok: ok.length ? ok[ok.length - 1].run_at.slice(0, 16) + " UTC" : "never",
      status: last ? (last.status === "ok" ? "OK" : `FAILED — ${last.message}`) : "Not run yet",
      rows: ok.length ? ok[ok.length - 1].rows : 0, url: s.page };
  });
  main.appendChild(frag(`<h1>Data</h1><h2>Source status</h2>`));
  main.appendChild(dataTable(rows, cols({ key: "source", label: "Source" }, { key: "last_ok", label: "Last good update", nowrap: true },
    { key: "status", label: "Status" }, { key: "rows", label: "Rows", type: "num" }, { key: "url", label: "Link", type: "link" })));
  main.appendChild(frag(`
    <details class="expander"><summary>What each source provides</summary><ul class="prose">
      ${Object.values(SOURCES).map((s) => `<li><b>${esc(s.name)}</b> (${esc(s.agency)}): ${esc(s.what)}</li>`).join("")}</ul></details>
    <h2>How it works</h2>
    <ul class="prose">
      <li><b>Collection.</b> Every morning an automated job downloads the sources above for these ${COUNTIES.length} counties:
        ${esc(COUNTIES.join(", "))}. If a source fails, the others still update and its last good data is kept.</li>
      <li><b>History.</b> Records are never deleted when they drop out of a source, so company histories grow over time.</li>
      <li><b>Companies.</b> Names are cleaned (punctuation and endings like "LLC" removed) and merged only when the cleaned names
        match <b>exactly</b>, so different businesses are never merged on a guess.</li>
      <li><b>Counties.</b> A company is listed in a county when it bid on, won, holds plans for, or holds a permit for work there,
        or has a registered location there. The issuing agency and the county where the work happens are kept separate.</li>
      <li><b>Loader fit</b> ${label("inference")}. Bid items (e.g. <i>Excavation</i>, <i>Embankment</i>, <i>Riprap</i>, <i>Sodding</i>), project
        descriptions, permit types and registered trades are matched against rules for work where skid-steers and compact
        track loaders are commonly used. Companies whose names point to specialty trades (traffic control, signs, electrical,
        steel) are capped at Low, because they bid on earthwork projects without doing the earthwork.</li>
      <li><b>Ranking</b> ${label("inference")}. Behind the scenes each company gets a sales and a rental score from its activity
        (wins, bids, recency, counties) and loader fit. The scores aren't shown; they only decide which leads appear first.
        Weights are in <code>dirt/settings.py</code>.</li>
    </ul>
    <h2>Privacy</h2>
    <p>Only business information is shown. For businesses registered to an individual owner, only a business name that differs
      from the owner's name is kept; the owner's name, taxpayer number and street address are never stored.</p>
    <p><b>Addresses and phones</b> come only from public state records: the sales tax permit's business location, the franchise
      tax mailing address, and the state vendor list (CMBL/HUB). Phones and vendor-list addresses are shown only for registered
      companies (LLC, Inc., LP, Ltd.), because sole owners often list a personal cell phone or home address. Contact person names,
      emails and owner details in those files are never stored.</p>
    <h2>Known limitations</h2>
    <ul class="prose">
      <li>TxDOT data names <b>prime bidders</b>, not their subcontractors.</li>
      <li>Business registrations show a company <b>exists</b> in a trade, not that it is active or growing.</li>
      <li>Houston permits list addresses only, no companies. Other city and county permits are not included yet.</li>
      <li><b>Low bidder</b> means no award decision is published yet. It changes to <b>awarded</b> or <b>rejected</b>
        once TxDOT's award lists or contract records show it. Only confirmed awards count as wins. Some maintenance contracts never appear in those records, so they stay as low bidder.</li>
      <li>Nothing here reveals a company's existing equipment, fleet size or purchase plans.</li>
    </ul>
    ${disclaimer()}`));
}

// ---------------------------------------------------------------------------
// Busy Months: which months are usually busy or slow, from the dates already in the data.
// TxDOT, permits and federal contracts count every record saved since tracking began (Dec 2024), so each
// month adds history. New businesses use the last 10 years; plats start at their first whole month.
// ---------------------------------------------------------------------------
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SEASON_TYPES = [
  { name: "TxDOT lettings", since: "2024-12", tag: "bid", what: "TxDOT projects opened for bids (let) in these counties",
    rows: () => D.txdot_let_projects.map((r) => ({ date: r.let_date, county: r.county })) },
  { name: "New permits", since: "2024-12", tag: "permit", what: "TCEQ stormwater, wastewater and concrete plant permits granted",
    rows: () => D.evidence.filter((e) => ["tceq_industrial", "tceq_wastewater", "tceq_concrete"].includes(e.source)) },
  { name: "Federal contracts", since: "2024-12", tag: "contract", what: "Federal construction and landscaping contracts that started",
    why: "September is the end of the federal budget year, when agencies rush to spend.",
    rows: () => D.evidence.filter((e) => e.source === "usaspending") },
  { name: "New businesses", tag: "", months: 120, what: "Loader-heavy businesses that got their state sales tax permit",
    rows: () => D.evidence.filter((e) => e.source === "comptroller") },
  { name: "Subdivision plats", tag: "subdivision", months: null, what: "Houston-area subdivision plats submitted",
    rows: () => D.evidence.filter((e) => e.source === "houston_plats") },
];
const ym = (y, m) => `${y}-${String(m + 1).padStart(2, "0")}`;

/** Counts by month for one record type. Uses whole months only, ending with last month. */
function seasonStats(type, counties) {
  const set = new Set(counties);
  const now = new Date();
  const endKey = ym(now.getFullYear(), now.getMonth()); // this month is not finished, so it is left out
  const rows = type.rows().filter((r) => set.has(r.county) && str(r.date).length >= 7);
  let startKey;
  if (type.since) { // the daily update keeps every record it has ever seen, so this history grows each month
    startKey = type.since;
  } else if (type.months) {
    const d = new Date(now.getFullYear(), now.getMonth() - type.months, 1);
    startKey = ym(d.getFullYear(), d.getMonth());
  } else { // no fixed look-back: start at the first whole month the source has
    const all = type.rows().map((r) => str(r.date).slice(0, 7)).filter(Boolean).sort();
    if (!all.length) return null;
    const [y, m] = all[0].split("-").map(Number);
    startKey = ym(y, m); // first month is usually partial, so skip it
  }
  const byMonth = new Map(); // "2025-03" -> count
  for (const r of rows) {
    const k = str(r.date).slice(0, 7);
    if (k >= startKey && k < endKey) byMonth.set(k, (byMonth.get(k) || 0) + 1);
  }
  const cells = MONTHS.map(() => ({ years: [], total: 0 }));
  let [y, m] = startKey.split("-").map(Number); m -= 1;
  let covered = 0;
  while (ym(y, m) < endKey) {
    const n = byMonth.get(ym(y, m)) || 0;
    cells[m].years.push([y, n]); cells[m].total += n; covered++;
    m++; if (m === 12) { m = 0; y++; }
  }
  cells.forEach((c) => { c.avg = c.years.length ? c.total / c.years.length : null; });
  const avgs = cells.map((c) => c.avg).filter((v) => v !== null);
  const mean = avgs.reduce((a, b) => a + b, 0) / (avgs.length || 1);
  cells.forEach((c) => { c.index = c.avg === null || !mean ? null : c.avg / mean; });
  return { cells, covered, mean, total: [...byMonth.values()].reduce((a, b) => a + b, 0), startKey, endKey, byMonth };
}

const monthLabel = (key) => { const [y, m] = key.split("-").map(Number); return `${MONTHS[m - 1]} ${y}`; };
const lastMonthLabel = (endKey) => { const [y, m] = endKey.split("-").map(Number); return m === 1 ? `Dec ${y - 1}` : `${MONTHS[m - 2]} ${y}`; };
const fmtAvg = (v) => (v === null ? "" : v >= 10 ? Math.round(v).toLocaleString("en-US") : v.toFixed(1).replace(/\.0$/, ""));
// A month is "busy" when it usually runs 15% or more above that record type's normal month, "slow" when 15% or more below.
const BUSY = 1.15, SLOW = 0.85;
const outlook = (index) => (index === null ? null : index >= BUSY ? "busy" : index <= SLOW ? "slow" : "normal");

function busySlow(st) {
  const ranked = st.cells.map((c, i) => [i, c.index]).filter(([, v]) => v !== null).sort((a, b) => b[1] - a[1]);
  const name = (list) => list.map(([i]) => MONTH_NAMES[i]).join(" and ");
  return { busy: name(ranked.slice(0, 2)), slow: name(ranked.slice(-2).reverse()) };
}

/** Twelve small bars (Jan–Dec) with a dashed line at a normal month. Above-normal bars are orange. */
function monthBars(st, { mark = [], small = false, value = (c) => c.avg, normal = st.mean } = {}) {
  const vals = st.cells.map(value);
  const top = Math.max(normal, ...vals.filter((v) => v !== null)) || 1;
  const bars = st.cells.map((c, i) => {
    const v = vals[i];
    const o = st.covered >= 12 ? outlook(c.index) : null;
    const tip = c.avg === null ? `${MONTH_NAMES[i]}: no data yet` : `${MONTH_NAMES[i]}: ${c.years.map(([y, n]) => `${n} in ${y}`).join(", ")}`;
    return `<div class="mb-col${mark.includes(i) ? " next" : ""}" title="${esc(tip)}">
      <span class="mb-track"><span class="mb-bar ${o || "none"}" style="height:${v === null ? 0 : Math.max(2, Math.round((v / top) * 100))}%"></span></span>
      <span class="mb-m">${small ? MONTHS[i][0] : MONTHS[i]}</span></div>`;
  }).join("");
  return `<div class="mb${small ? " small" : ""}"><div class="mb-plot">${bars}
    <span class="mb-normal" style="--f:${(normal / top).toFixed(3)}"></span></div></div>`;
}

function pageSeasons(main) {
  const counties = selectedCounties();
  const stats = SEASON_TYPES.map((t) => ({ t, st: seasonStats(t, counties) })).filter((x) => x.st);
  const enough = (st) => st.covered >= 12;
  const now = new Date();

  // TxDOT's own schedule for the months ahead (estimates)
  const set = new Set(counties);
  const planned = new Map();
  for (const p of D.txdot_projects) {
    if (!set.has(p.county) || !blank(p.actual_let_date)) continue;
    const k = str(p.estimated_let_date).slice(0, 7);
    if (k) { const a = planned.get(k) || { n: 0, cost: 0 }; a.n++; a.cost += p.estimated_cost || 0; planned.set(k, a); }
  }

  main.appendChild(frag(`
    <h1>Busy Months</h1>
    <p>Which months usually get busy and which go quiet, from the dates already in the public records.</p>
`));


  // One small bar chart per record type
  main.appendChild(frag(`<h2>Month by month</h2>
    <p class="caption">Each bar is the average for that month. Orange bars are busier than usual, gray are about normal, dark bars are slower.
      The dashed line is a normal month. Hover a bar (on a computer) to see each year.</p>`));
  const charts = html(`<div class="mb-grid"></div>`);
  for (const { t, st } of stats) {
    const ok = enough(st);
    const yrs = Math.round(st.covered / 12);
    const { busy, slow } = ok ? busySlow(st) : {};
    charts.insertAdjacentHTML("beforeend", `<div class="mb-card${ok ? "" : " thin"}">
      <div class="mb-title"><span class="record ${t.tag}"><b>${esc(t.name)}</b></span>
        <small>${ok ? `${yrs} year${yrs === 1 ? "" : "s"} of history` : `Only ${st.covered} months so far: too new to tell`}</small></div>
      ${monthBars(st)}
      <p class="mb-sum">${ok ? `Busiest in <b>${busy}</b>. Slowest in <b>${slow}</b>.${t.why ? " " + esc(t.why) : ""}` : "Check back after a full year of records."}</p>
    </div>`);
  }
  main.appendChild(charts);

  // By county: one row per county with its own small chart
  main.appendChild(frag(`<h2>By county</h2><p class="caption">Each county's own busy and slow months for one record type, busiest county first.
    Counties with no records are left out.</p>`));
  const countyBox = document.createElement("div");
  const drawCounty = () => {
    countyBox.innerHTML = "";
    const t = SEASON_TYPES.find((x) => x.name === S.seasonType) || SEASON_TYPES[0];
    const per = counties.map((c) => ({ c, st: seasonStats(t, [c]) })).filter((x) => x.st && x.st.total > 0)
      .sort((a, b) => b.st.total - a.st.total);
    if (!per.length) { countyBox.appendChild(html(`<p class="caption">No ${esc(t.name.toLowerCase())} in the chosen counties.</p>`)); return; }
    const st0 = per[0].st;
    countyBox.appendChild(html(`<p class="count">${esc(t.what)}, ${monthLabel(st0.startKey)}–${lastMonthLabel(st0.endKey)}</p>`));
    const list = html(`<div class="cty-list"></div>`);
    for (const { c, st } of per) {
      const ok = enough(st) && st.total >= 12; // too few records to call a pattern
      const { busy } = ok ? busySlow(st) : {};
      list.insertAdjacentHTML("beforeend", `<div class="cty-row"><div class="cty-name">${esc(c)}<small>${fmtInt(st.total)} records</small></div>
        ${monthBars(st, { small: true })}
        <div class="cty-busy">${ok ? `Busiest: ${busy.replace(" and ", ", ")}` : '<span class="muted">Too few records to tell</span>'}</div></div>`);
    }
    countyBox.appendChild(list);
  };
  main.appendChild(pills(SEASON_TYPES.map((x) => x.name), [S.seasonType], (v) => { S.seasonType = v[0]; drawCounty(); }, { multi: false }));
  main.appendChild(countyBox);
  drawCounty();

  // Coming up: TxDOT's own letting schedule (estimates) for the next 12 months
  const months = Array.from({ length: 12 }, (_, i) => { const d = new Date(now.getFullYear(), now.getMonth() + i, 1); return ym(d.getFullYear(), d.getMonth()); });
  const top = Math.max(1, ...months.map((k) => (planned.get(k) || { n: 0 }).n));
  main.appendChild(frag(`<h2>Coming up: TxDOT lettings</h2>
    <p class="caption">Not history: this is TxDOT's own schedule of projects it plans to open for bids in the next 12 months.
      Dates are estimates and often slip a month or two. Hover a bar (on a computer) for the estimated dollar total.</p>
    <div class="ahead">${months.map((k) => {
      const a = planned.get(k) || { n: 0, cost: 0 }; const [y, m] = k.split("-").map(Number);
      return `<div class="col" title="${esc(`${MONTH_NAMES[m - 1]} ${y}: ${a.n} projects, about ${money(a.cost)} estimated`)}">
        <span class="track"><span class="n">${a.n || ""}</span><span class="bar" style="height:${Math.round((a.n / top) * 85)}%"></span></span>
        <span class="m">${MONTHS[m - 1]}${m === 1 || k === months[0] ? `<small>${y}</small>` : ""}</span></div>`;
    }).join("")}</div>`));
  main.appendChild(frag(disclaimer()));
}

// ---------------------------------------------------------------------------
// Navigation
// ---------------------------------------------------------------------------
const PAGES = { "": ["overview", pageOverview], "leads-by-county": ["leads-by-county", pageCounty], "leads-search": ["leads-search", pageLeads],
  companies: ["companies", pageCompanies], "projects-map": ["projects-map", pageProjects],
  "busy-months": ["busy-months", pageSeasons], data: ["data", pageData] };

function route() {
  const path = location.hash.replace(/^#\/?/, "");
  const [id, render] = PAGES[path] || PAGES[""];
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === id));
  const main = $("#main");
  const y = window.scrollY;
  const samePage = main.dataset.page === id;
  main.innerHTML = "";
  main.dataset.page = id;
  if (!D.companies || !D.companies.length) {
    main.appendChild(html(`<div class="warn">No data could be loaded. If this keeps happening, check that the daily update on GitHub
      has run (repository → <b>Actions</b> → <b>Update data</b>).</div>`));
    return;
  }
  render(main);
  if (samePage) window.scrollTo(0, y); else window.scrollTo(0, 0);
  $("#sidebar").classList.remove("open");
}

$("#menu-btn").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
window.addEventListener("hashchange", route);
renderCountyFilter();
loadAll().then(route).catch((err) => {
  console.error(err);
  $("#main").innerHTML = `<div class="warn">The public records could not be loaded right now. Please refresh the page in a minute.</div>`;
});
