"""Central settings for Dirt Report.

Everything you might want to tweak (counties, trades, scoring weights) lives here,
so the rest of the code does not need to change.
"""

# ---------------------------------------------------------------------------
# Counties
# ---------------------------------------------------------------------------
# County name -> Texas Comptroller county code.
# Comptroller codes are (federal FIPS county code + 1) / 2, e.g. Harris FIPS 201 -> 101.
# Verified against live Comptroller records for Harris (101), Brazos (021),
# Montgomery (170) and Waller (237).
COUNTIES = {
    "Austin": "008",
    "Brazoria": "020",
    "Brazos": "021",
    "Burleson": "026",
    "Chambers": "036",
    "Colorado": "045",
    "Fayette": "075",
    "Fort Bend": "079",
    "Galveston": "084",
    "Grimes": "093",
    "Harris": "101",
    "Houston": "113",
    "Leon": "145",
    "Liberty": "146",
    "Madison": "157",
    "Matagorda": "161",
    "Montgomery": "170",
    "Polk": "187",
    "Robertson": "198",
    "San Jacinto": "204",
    "Trinity": "228",
    "Walker": "236",
    "Waller": "237",
    "Washington": "239",
    "Wharton": "241",
}
COMPTROLLER_CODE_TO_COUNTY = {code: name for name, code in COUNTIES.items()}
# Federal FIPS county codes (used by USAspending): FIPS = Comptroller code * 2 - 1
COUNTY_FIPS = {name: f"{int(code) * 2 - 1:03d}" for name, code in COUNTIES.items()}

# ---------------------------------------------------------------------------
# Data sources (all on data.texas.gov, the official Texas open data portal)
# ---------------------------------------------------------------------------
SOCRATA_DOMAIN = "https://data.texas.gov"

SOURCES = {
    "txdot_bids": {
        "name": "TxDOT Bid Tabulations",
        "agency": "Texas Department of Transportation",
        "dataset": "de7b-7dna",
        "page": "https://data.texas.gov/d/de7b-7dna",
        "what": "Every company that bid on a TxDOT-let project in the last 24 months, its rank, and the bid items.",
    },
    "txdot_awards": {
        "name": "TxDOT Contract Awards (Transportation Commission)",
        "agency": "Texas Department of Transportation",
        "dataset": None,
        "page": "https://www.txdot.gov/about/leadership/texas-transportation-commission.html",
        "what": "The monthly list of which TxDOT bids were awarded, rejected or deferred, and the company that got the contract.",
    },
    "txdot_bonding": {
        "name": "TxDOT Contract Bonding (awarded contracts)",
        "agency": "Texas Department of Transportation",
        "dataset": "jrm5-pjax",
        "page": "https://data.texas.gov/d/jrm5-pjax",
        "what": "Awarded TxDOT contracts with the prime contractor, including smaller maintenance contracts that are not on the monthly award list.",
    },
    "txdot_recap": {
        "name": "TxDOT Recapitulation (contracts under way)",
        "agency": "Texas Department of Transportation",
        "dataset": "h3h6-qwdh",
        "page": "https://data.texas.gov/d/h3h6-qwdh",
        "what": "The contractor on each TxDOT contract that is signed or under way. Used only to confirm who was awarded a bid.",
    },
    "txdot_projects": {
        "name": "TxDOT Project Information",
        "agency": "Texas Department of Transportation",
        "dataset": "drau-zphx",
        "page": "https://data.texas.gov/d/drau-zphx",
        "what": "Upcoming and recently let TxDOT projects: work type, location, estimated cost and letting dates.",
    },
    "txdot_planholders": {
        "name": "TxDOT Plan Holders",
        "agency": "Texas Department of Transportation",
        "dataset": "jd6h-b87p",
        "page": "https://data.texas.gov/d/jd6h-b87p",
        "what": "Companies that requested plans for projects that are open for bids right now.",
    },
    "comptroller": {
        "name": "Active Sales Tax Permit Holders",
        "agency": "Texas Comptroller of Public Accounts",
        "dataset": "jrea-zgmq",
        "page": "https://data.texas.gov/d/jrea-zgmq",
        "what": "Active businesses by industry code (NAICS) and county, with the date their permit was issued.",
    },
    "tceq_concrete": {
        "name": "TCEQ Water Quality General Permits (concrete plants)",
        "agency": "Texas Commission on Environmental Quality",
        "dataset": "6pm5-am5m",
        "page": "https://data.texas.gov/d/6pm5-am5m",
        "what": "Concrete production facilities (permit TXG11xxxx), which typically run loaders.",
    },
    "tceq_industrial": {
        "name": "TCEQ Industrial Stormwater Permits (new facilities)",
        "agency": "Texas Commission on Environmental Quality",
        "dataset": "6pm5-am5m",
        "page": "https://data.texas.gov/d/6pm5-am5m",
        "what": "Industrial facilities granted stormwater coverage (permit TXR05xxxx) in the last 2 years, e.g. recycling, mulch, materials and construction yards.",
    },
    "tceq_wastewater": {
        "name": "TCEQ Wastewater Permits (new plants)",
        "agency": "Texas Commission on Environmental Quality",
        "dataset": "7fq8-wig2",
        "page": "https://data.texas.gov/d/7fq8-wig2",
        "what": "New domestic wastewater treatment permits from the last 2 years. A new plant usually signals a new subdivision or development.",
    },
    "usaspending": {
        "name": "Federal Contract Awards (USAspending)",
        "agency": "U.S. Department of the Treasury",
        "dataset": None,
        "page": "https://www.usaspending.gov/search",
        "what": "Federal construction and landscaping contracts performed in these counties in the last 2 years.",
    },
    "houston_plats": {
        "name": "City of Houston Subdivision Plats",
        "agency": "City of Houston Planning & Development",
        "dataset": None,
        "page": "https://houstontx.gov/planning/developregs/dev-reports",
        "what": "Subdivision plats going to the Planning Commission (Houston and its 5-mile ETJ, which reaches into "
                "Fort Bend, Montgomery and other counties), with developer, lot count and acreage.",
    },
    "franchise_tax": {
        "name": "Active Franchise Tax Permit Holders (company addresses)",
        "agency": "Texas Comptroller of Public Accounts",
        "dataset": "9cir-efmm",
        "page": "https://data.texas.gov/d/9cir-efmm",
        "what": "Registered companies (LLCs, corporations, partnerships) and their mailing address. Used only to add "
                "an address to companies already found in the sources above.",
    },
    "state_vendors": {
        "name": "Texas State Vendor List (CMBL/HUB, company phones)",
        "agency": "Texas Comptroller of Public Accounts",
        "dataset": None,
        "page": "https://www.comptroller.texas.gov/purchasing/downloads/",
        "what": "Companies registered to sell to the State of Texas, with their business address and phone. Used only "
                "to add a phone and address to companies already found in the sources above. Contact person names, "
                "emails and owner details in this file are never stored.",
    },
    "houston_permits": {
        "name": "City of Houston Weekly Permits",
        "agency": "City of Houston",
        "dataset": None,
        "page": "https://houstontx.gov/planning/publications/listsrv/webereport",
        "what": "Weekly building and demolition permits. Kept only for site work, new construction and demolition. No company names are published.",
    },
}

# Company names that point to a specialty trade with little loader use. These companies
# often bid on projects that include earthwork, but do not do the earthwork themselves,
# so their loader relevance is capped at Low.
SPECIALTY_NAME_PATTERN = (
    r"TRAFFIC|BARRICADE|STRIP(E|ING)|PAVEMENT MARK|\bSIGNS?\b|SIGNAL|LIGHTING|ELECTRIC|"
    r"\bSTEEL\b|REBAR|GUARDRAIL|TELECOM|FIBER|ENGINEER|CONSULT|SURVEY|TESTING|LABORATOR|"
    r"PAINT|ATTENUATOR|MESSAGE|SAFETY"
)

# ---------------------------------------------------------------------------
# Trades (NAICS industry codes) and how relevant each is to compact loaders
# relevance: 3 = high, 2 = medium, 1 = low
# ---------------------------------------------------------------------------
NAICS = {
    238910: ("Site preparation contractors", 3),
    561730: ("Landscaping services", 3),
    237110: ("Water and sewer line construction", 3),
    238110: ("Poured concrete / flatwork contractors", 3),
    237310: ("Highway, street and bridge construction", 2),
    237990: ("Other heavy and civil construction", 2),
    238990: ("Other specialty trade contractors (fencing, paving, etc.)", 2),
    236115: ("New single-family home builders", 2),
    236220: ("Commercial building construction", 2),
    562119: ("Waste collection (other)", 2),
    115112: ("Soil preparation, planting and cultivating", 2),
    113310: ("Logging", 2),
    327320: ("Ready-mix concrete", 2),
}

# Comptroller organization types treated as registered business entities.
# Anything else (for example individual sole owners) is handled in privacy mode:
# only a business name that differs from the owner's name is kept, and the
# owner's name, taxpayer number and street address are never stored.
BUSINESS_ORG_TYPES = {"CL", "CT", "PL"}

# A business counts as "new" if its permit was issued within this many days.
NEW_BUSINESS_DAYS = 365

# ---------------------------------------------------------------------------
# Scoring weights (points out of 100). Change these to re-balance the scores.
# ---------------------------------------------------------------------------
SALES_WEIGHTS = {
    "wins": 30,            # TxDOT projects won (scaled, max at 10 wins)
    "bids": 10,            # TxDOT bids submitted (scaled, max at 20 bids)
    "relevance": 25,       # how loader-heavy the documented work or trade is
    "recency": 15,         # how recent the latest documented activity is
    "multi_county": 5,     # active in several counties (scaled, max at 4)
    "new_business": 15,    # new businesses often need their first machines
    "concrete_plant": 10,  # concrete plants run loaders year-round
    "recent_permit": 10,   # granted a facility/wastewater permit in the last 12 months
}

RENTAL_WEIGHTS = {
    "recent_short_win": 30,  # won a short job (<=120 working days) in the last 180 days
    "recent_win": 20,        # won any job in the last 180 days (used if no short win)
    "few_wins": 15,          # only 1-2 wins: one-off jobs suit renting
    "relevance": 25,
    "very_new_business": 20, # permit issued within 180 days: may rent before buying
    "bidding_now": 10,       # currently holds plans for an open letting
    "recent_permit": 15,     # new site starting: equipment needed for a set period
}

# ---------------------------------------------------------------------------
# Company contact details (address and phone)
# ---------------------------------------------------------------------------
# Download links for the Comptroller's state vendor files (free, updated nightly).
STATE_VENDOR_FILES = {
    "CMBL": "https://comptroller.texas.gov/auto-data/purchasing/web_name.csv",
    "HUB": "https://comptroller.texas.gov/auto-data/purchasing/hub_name.csv",
}

# True: phones and vendor-list addresses are shown only for registered companies
# (LLC, Inc., LP, Ltd. and similar). Sole owners often list a personal cell phone or
# home address, so they are skipped. Change to False to include them too.
CONTACTS_FOR_REGISTERED_COMPANIES_ONLY = True
