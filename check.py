#!/usr/bin/env python3
"""Permit check: Windsor, Ontario address -> what the zoning by-law says about adding units.

Usage:  python3 check.py "1234 EXAMPLE AVE"
Data:   city map service (mappmycity.ca) + official Zoning By-law 8600 PDF in official/
Every rule line carries an exact quote that is re-checked against the PDF page on each run.
A quote that is not found is withheld. No AI model is used, so a run costs nothing.
Information only. Not legal, planning or investment advice.
"""
import datetime, json, math, re, sys, urllib.parse, urllib.request
from pathlib import Path
import pypdf

HERE = Path(__file__).parent
PDF = HERE / "official" / "bylaw8600.pdf"
PDF_URL = ("https://www.citywindsor.ca/documents/city-hall/by-laws-online/"
           "City%20of%20Windsor%20Consolidated%20Zoning%20By-law%208600%20%202026%20April.pdf")
MAP = "https://mappmycity.ca/arcgis/rest/services/open_data_services/"
PARCELS, PLAN = MAP + "propertyparcels/MapServer/", MAP + "planningdevelopment/MapServer/"
# Zones whose single-house table this test reads. Anything else is "ask the city".
ZONES = {"RD1.1": "10.1", "RD1.2": "10.2", "RD1.3": "10.3", "RD1.4": "10.4", "RD1.5": "10.5", "RD2.1": "11.1"}
FT = 0.3048

if not PDF.exists():                              # first run: fetch the official by-law PDF from the city's own site
    PDF.parent.mkdir(exist_ok=True); print("Downloading the official zoning by-law PDF from the city (one time)...", file=sys.stderr)
    _rq = urllib.request.Request(PDF_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(_rq, timeout=120) as _r: PDF.write_bytes(_r.read())
_reader = pypdf.PdfReader(str(PDF))
_pages = {}

def squash(s):
    return re.sub(r"\s+", " ", s).strip()

def page(n):
    if n not in _pages:
        _pages[n] = squash(_reader.pages[n - 1].extract_text())
    return _pages[n]

def find(quote, after=None):
    """PDF page number holding the exact quote (optionally only on or after a heading), else None."""
    q = squash(quote)
    for n in range(1, len(_reader.pages) + 1):
        t = page(n)
        if q in t and (after is None or squash(after) in t):
            return n
    return None

def get_json(url, form=None):
    data = urllib.parse.urlencode(form).encode() if form else None
    with urllib.request.urlopen(url, data=data, timeout=40) as r:
        d = json.load(r)
    if "error" in d:
        raise RuntimeError(f"city map error: {d['error'].get('message')}")
    return d

def query(layer, **p):
    p.setdefault("f", "json"); p.setdefault("outFields", "*")
    return get_json(layer + "/query", p).get("features", [])

def at(layer, geom, kind="esriGeometryPoint", geo=False):
    return query(layer, geometry=json.dumps(geom), geometryType=kind, inSR=26917,
                 spatialRel="esriSpatialRelIntersects", returnGeometry="true" if geo else "false")

def ring_area(r):
    return sum(r[i][0] * r[i + 1][1] - r[i + 1][0] * r[i][1] for i in range(len(r) - 1)) / 2

def inside(pt, rings):
    x, y = pt; hit = False
    for r in rings:
        for i in range(len(r) - 1):
            (x1, y1), (x2, y2) = r[i][:2], r[i + 1][:2]
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                hit = not hit
    return hit

def centroid(r):
    a = ring_area(r)
    if abs(a) < 1e-6:
        return r[0][:2]
    cx = sum((r[i][0] + r[i+1][0]) * (r[i][0]*r[i+1][1] - r[i+1][0]*r[i][1]) for i in range(len(r)-1)) / (6*a)
    cy = sum((r[i][1] + r[i+1][1]) * (r[i][0]*r[i+1][1] - r[i+1][0]*r[i][1]) for i in range(len(r)-1)) / (6*a)
    return cx, cy

def lookup(address):
    a = squash(address).upper().replace("’", "'").rstrip(".")
    pts = query(PARCELS + "0", where="property_address='%s'" % a.replace("'", "''"))
    if not pts:
        num = a.split()[0]
        near = []
        if num.isdigit() and len(a.split()) > 1:
            word = re.sub(r"[^A-Z]", "", a.split()[1])
            same = query(PARCELS + "0", where=f"address_number={num}")
            plain = lambda x: re.sub(r"[^A-Z0-9]", "", x or "")
            pts = [f for f in same if plain(f["attributes"]["property_address"]) == plain(a)]
            near = sorted({f["attributes"]["property_address"] for f in same
                           if word and word in re.sub(r"[^A-Z]", "", f["attributes"]["property_address"] or "")})
    if len(pts) == 1:
        a = pts[0]["attributes"]["property_address"]
    if not pts:
        raise SystemExit(f"Address not found in the city address list: {a}\n" + ("Did you mean: " + "; ".join(near) if near else
                         "Use the city's format, for example 123 MAIN ST."))
    pt = pts[0]["geometry"]
    parcels = at(PARCELS + "4", pt, geo=True)
    if len(parcels) != 1:
        raise SystemExit(f"The map returned {len(parcels)} parcels for this address (condo or shared lot?). Ask the city.")
    p = parcels[0]
    zones = at(PLAN + "18", pt)
    b = at(PARCELS + "2", p["geometry"], "esriGeometryPolygon", geo=True)
    rings = p["geometry"]["rings"]
    foot = []
    for f in b:
        outer = max(f["geometry"]["rings"], key=lambda r: abs(ring_area(r)))
        if inside(centroid(outer), rings):
            foot.append(sum(-ring_area(r) for r in f["geometry"]["rings"]))
    return {"address": a, "legal": p["attributes"].get("legal_description") or "",
            "area": abs(sum(ring_area(r) for r in rings)), "zones": sorted({z["attributes"]["zone_number"] for z in zones}),
            "s20": [z["attributes"] for z in at(PLAN + "12", p["geometry"], "esriGeometryPolygon")],
            "coa": [z["attributes"] for z in at(PLAN + "17", p["geometry"], "esriGeometryPolygon")],
            "heritage": [z["attributes"] for z in at(PLAN + "10", pt) + at(PLAN + "9", pt)],
            "footprints": sorted((abs(x) for x in foot), reverse=True)}

class Report:
    def __init__(self):
        self.lines, self.quotes, self.withheld = [], [], 0
    def h(self, t):
        self.lines += ["", "## " + t, ""]
    def say(self, t):
        self.lines.append("- " + t)
    def rule(self, plain, section, quote, after=None, where=None):
        """where = (page, zone block text): the quote must sit inside that zone's own table."""
        n = (where[0] if squash(quote) in where[1] else None) if where else find(quote, after)
        if not n:
            self.withheld += 1
            self.say(f"**Not shown.** The quote for s.{section} was not found in the by-law PDF. Ask the city.")
            return False
        self.quotes.append((section, n, squash(quote)))
        self.lines += [f"- {plain}", f"  > “{squash(quote)}”",
                       f"  > By-law 8600, s.{section}, [PDF page {n}]({PDF_URL}#page={n})"]
        return True

def exception_text(number):
    """Exact words of a Section 20(1) paragraph, with its PDF page. None if it cannot be cut out cleanly."""
    m = re.search(r"(\d+)\D*$", str(number))
    if not m:
        return None
    head = squash("SECTION 20 – SPECIFIC ZONING EXCEPTIONS")
    start = next((n for n in range(80, len(_reader.pages) + 1) if head in page(n) and "SITE SPECIFIC PROVISIONS" in page(n)), None)
    if not start:
        return None
    for n in range(start, len(_reader.pages) + 1):
        hit = re.search(rf"(?<![\d.]){m.group(1)}\. (?=For |[A-Z]{{3,}})(.*?\[ZDM[^\]]*\])", page(n))
        if hit and len(hit.group(0)) < 1800:
            return hit.group(0), n
    return None

def zone_table(zone):
    """Rows of the zone's provision table, single unit dwelling column. Returns (rows, pdf page)."""
    sec = ZONES[zone]
    head = f"{sec} RESIDENTIAL DISTRICT {zone[2:]} ({zone})"
    n = find(head, after=f"{sec}.1 PERMITTED USES")
    if not n:
        return None, None
    t = page(n); t = t[t.index(squash(head)):]
    nxt = re.search(r"\d+\.\d+ RESIDENTIAL DISTRICT \d\.\d \(", t[20:])
    if nxt:
        t = t[:nxt.start() + 20]
    rows = {}
    for m in re.finditer(r"\.(\d+) (Lot Width|Lot Area|Lot Coverage|Main Building Height|Front Yard Depth|Rear Yard Depth|"
                         r"Side Yard Width|Gross Floor Area)(.*?)(?=\.\d+ [A-Z]|\(B/L|$)", t):
        quote = squash(m.group(0))
        vals = re.findall(r"(\d+(?:\.\d+)?) ?(m2|m|%)(?![a-zA-Z])", m.group(3))
        # three-column tables run Duplex, Semi-detached, Single unit: take the last column
        three = "Duplex Dwelling Semi-" in t
        if (three and len(vals) == 3) or (not three and len(vals) == 1):
            rows[m.group(2)] = (m.group(1), quote, float(vals[-1][0]), vals[-1][1])
        else:
            rows[m.group(2)] = (m.group(1), quote, None, None)
    permitted = re.search(re.escape(f"{sec}.1 PERMITTED USES") + r"(.*?)Any use accessory to (the preceding uses|a Single Unit Dwelling)", t)
    return (rows, squash(permitted.group(0)) if permitted else None, (n, t)), n

def build(d):
    r = Report()
    zone = d["zones"][0] if len(d["zones"]) == 1 else None
    r.lines += [f"# What can be built at {d['address']}?", "",
                f"Checked {datetime.date.today():%d %b %Y} against Windsor Zoning By-law 8600 (April 2026 copy) and the city map.", "",
                "**Information only. Not legal, planning or investment advice. Zoning can change weekly. Confirm with the City of Windsor "
                "(planningdept@citywindsor.ca) before you spend money.**", "",
                "Assumes: one detached house on the lot today."]

    if d["s20"]:
        r.lines += ["", "**WARNING: this lot has a site-specific exception. It applies on top of the zone rules, and where the two conflict "
                    "the exception wins. Read section 0 first.**"]
        r.h("0. Your site-specific exception")
        for x in d["s20"]:
            t = exception_text(x["zone_number"])
            if t:
                r.rule(f"Exception {x['zone_number']}, in the by-law's words (this test does not interpret it):", "20(1)", t[0], where=(t[1], page(t[1])))
            else:
                r.say(f"**{x['zone_number']}: this test could not cut out the text. Read Section 20 of the by-law or ask the city.**")

    r.h("1. Your lot (from the city map, not a survey)")
    r.say(f"Zone: **{', '.join(d['zones']) or 'not found'}**" + ("" if zone else " — ask the city which zone applies"))
    r.say(f"Lot area from map shape: about **{d['area']:.0f} m²**")
    frontage = re.search(r"([\d.]+)FR", d["legal"]); depth = re.search(r"([\d.]+)D\b", d["legal"])
    if frontage:
        r.say(f"City parcel record: {frontage.group(1)} ft frontage" + (f", {depth.group(1)} ft depth" if depth else "")
              + f" (about {float(frontage.group(1))*FT:.1f} m wide)")
    fp = d["footprints"]
    if fp:
        r.say(f"Buildings seen on the map: {len(fp)} — " + ", ".join(f"{x:.0f} m²" for x in fp)
              + f" ({sum(fp)/d['area']:.0%} of the lot). Outlines may be old and are not the legal coverage measure.")
    else:
        r.say("Buildings on the map: none found")
    r.say("Site-specific exception: " + (", ".join(f"**{s['zone_number']}** (see section 0)" for s in d["s20"]) if d["s20"] else "none found on the map layer"))
    r.say("Heritage: " + ("**found on the map layer — ask the city**" if d["heritage"] else "none found on the map layer"))
    r.say("Committee of Adjustment files on the lot: " + (f"**{len(d['coa'])} found — ask the city what was decided**" if d["coa"] else "none found on the map layer"))
    r.say("Flood plain: **not checked** — ask the city or the Essex Region Conservation Authority")

    table = None
    if zone in ZONES:
        table, tp = zone_table(zone)
    unit = bool(re.match(r"[A-Z0-9]+-\d", d["address"]))
    if unit or not (table and table[1] and "Single Unit Dwelling" in table[1]):
        r.h("Stop: this test cannot answer for this address — ask the city")
        r.say("It looks like a unit in a larger building." if unit else
              f"It only reads zones {', '.join(ZONES)}. Yours: {', '.join(d['zones']) or 'not found'}.")
        return r
    r.h("2. How many homes")
    r.rule(f"Zone {zone} permits a single house (it may also permit other house types, listed in the quote).", ZONES[zone] + ".1", table[1], where=table[2])
    r.rule("**Up to 3 homes on the lot** (the house plus 2 more), if the lot is “urban residential land”.", "5.99.80.1.1.a",
           "this provision permits a maximum of three dwelling units in total on a parcel of urban residential land")
    r.rule("The 2 extra homes: both inside the house, or 1 inside and 1 in a separate building.", "5.99.80.1.1.a",
           "Two additional dwelling units within the primary dwelling unit located in the main building, or ii) One additional dwelling unit "
           "in the primary dwelling unit located in the main building and one additional dwelling unit in a building accessory to said dwelling.")
    r.rule("“Urban residential land” mainly means residential use is permitted and city sewer and water serve it. Confirm yours.", "3",
           "URBAN RESIDENTIAL LAND means a parcel of land that is within an area of settlement on which residential use, other than ancillary residential use, is permitted by by-law and which is served by municipal sewer and municipal drinking water services")
    r.rule("With 2 homes in the house and 1 in a backyard building, no more can be added anywhere.", "5.99.80.3.c",
           "one dwelling unit is located in an accessory building, an additional dwelling unit in any building is prohibited.")
    r.rule("A minimum lot area set per home does not apply to the added homes.", "5.99.80.5.c.1",
           "Where the minimum lot area is expressed on a per dwelling unit basis, the minimum lot area provision shall not apply to the additional dwelling unit")

    r.h("3. A backyard home (separate building)")
    r.say("Height and size lines below are for a building **constructed to include** a home. For converting an existing garage, ask the city which limits apply.")
    r.rule("The building must be completely detached from the house.", "3", "ACCESSORY BUILDING means a completely detached building used for an accessory use of the lot")
    r.rule("It needs a direct walking route to a street or lane (“highway” in the by-law).", "5.99.80.5.b.1", "There shall be direct pedestrian access between said dwelling unit and a highway.")
    r.rule("It needs city sewer, water and power.", "5.99.80.5.b.2",
           "Municipal sanitary sewer, municipal electrical service and municipal water service shall be provided to said dwelling unit.")
    r.rule("Largest size: 100 m² (about 1,076 sq ft), basement included.", "5.99.80.5.b.7",
           "For any accessory building, which is constructed to include an additional dwelling unit, the maximum gross floor area of the additional dwelling unit shall be 100 m2 inclusive of a basement or cellar.")
    r.rule("New building or new addition: at least 1.2 m from side and rear lot lines. Parts of an existing building that you do not alter are exempt.", "5.99.80.5.b.3",
           "any accessory building which is new construction or a new addition to an existing accessory building to include an additional dwelling unit, shall have a minimum separation of 1.20 m from a rear lot line or side lot line. This minimum separation does not apply to any portion of an existing building which is not being altered.")
    r.rule("Between it and the house: 1.2 m. Only one outbuilding of 10 m² or less is exempt.", "5.10.3",
           "For one accessory building having a gross floor area of equal to or less than 10.0 m2, no minimum separation between the closest wall of that one accessory building and the closest wall of the dwelling located on the same lot is required. More than one accessory building having a minimum separation of less than 1.20 m from the closest wall of the dwelling located on the same lot is prohibited. Attaching the accessory building to the dwelling is prohibited.")
    r.rule("Between it and the house, any other outbuilding:", "5.10.3.3",
           "the minimum separation between the closest wall of that accessory building and the closest wall of a dwelling located on the same lot shall be 1.20 m.")
    r.rule("Side or rear yard, with lot-line and eaves distances. (The April 2026 text reads “15.0 m2” with no “or more”, and how the eaves rule fits the home rule above is unclear: ask the city.)", "5.10.7.1",
           "an accessory building having a gross floor area of 15.0 m2 shall be permitted in a rear yard or a side yard and shall have a minimum separation of 1.20 m from a rear lot line or side lot line. Any eaves or gutters on the accessory building shall have a minimum separation of 0.60 m from a rear lot line or side lot line.")
    r.rule("Up to 6.0 m high for these roofs: flat, under 20 degrees, under 4/12 pitch, or lower slope steeper than the upper one.", "5.99.80.5.b.4",
           "with a flat roof, a roof having a slope of less than 20.0 degrees, less than 4/12 roof pitch, or a roof with at least two contiguous slopes where the lowest slope is greater than the uppermost slope, the maximum building height shall be 6.0 m from grade.")
    r.rule("Any other roof: up to 8.0 m high.", "5.99.80.5.b.5", "a roof other than described in Section 5.10.9.1, the maximum building height shall be prohibited from exceeding 8.0 m from grade.")
    r.rule("Its height may not exceed the house's height. The by-law measures some pitched house roofs only to mid-slope, so ask the city how to compare.", "5.99.80.5.b.6",
           "The maximum building height for an accessory building which contains an additional dwelling unit is prohibited from exceeding the building height of the main building.")

    r.h("4. Is there room? (ground area, rough estimate)")
    cov = table[0].get("Lot Coverage")
    if cov and cov[2]:
        r.rule("All outbuildings together: up to 10% of the lot.", "5.10.9.10", "The maximum lot coverage for all accessory buildings shall be 10% of the lot area.")
        small = d["area"] < 400
        if small:
            r.rule("Your lot looks under 400 m²: outbuildings may cover 40 m², and count as at most 10% against the house.", "5.10.9.15",
                   "on a lot having a lot area of less than 400.0 m2, the maximum lot coverage for all accessory buildings on such lot shall equal 40.0 m2. For the purpose of calculating the percentage of lot coverage available for a main building, the percentage of lot coverage for accessory buildings is either the percent of actual lot area covered by accessory buildings, or 10%, whichever is lesser.")
        r.rule("Outbuildings also count inside the zone's total coverage limit (see section 7).", "5.10.9.10",
               "In any DRD1., RD1. or RD2. zoning district, the percent coverage of all accessory buildings is included in the total lot coverage permitted on a lot.")
        r.rule("Legal coverage also counts roof overhangs and projections such as porches, with listed exclusions.", "3",
               "the percentage of lot area covered by the vertical downward projection of all roofs, cantilevered building walls and other projecting features exclusive of the following: balconies; chimney breasts; cornices; decks; eaves; fire escapes; steps and ramps; a swimming pool open to the sky; the first 15.0 m2 of a sunroom.")
        cap = 40.0 if small else 0.10 * d["area"]
        total = cov[2] / 100 * d["area"]
        if fp:
            main_, others = fp[0], sum(fp[1:])
            counted = min(others, 0.10 * d["area"]) if small else others
            by_out, by_total = cap - others, total - main_ - counted
            room = min(by_out, by_total)
            r.say(f"Outbuilding limit: about {cap:.0f} m². Outlines other than the biggest: about {others:.0f} m².")
            r.say(f"Total limit ({cov[2]:g}%): about {total:.0f} m². All outlines: about {sum(fp):.0f} m² ({sum(fp)/d['area']:.0%}).")
            if sum(fp) > total:
                r.say("**The map outlines already exceed the total limit. Ask the city before planning any new outbuilding.**")
            elif abs(by_out) <= 0.10 * cap:
                r.say("**Outbuildings look to be at about the limit already. The gap is smaller than map error: get a survey.**")
            elif room <= 0:
                r.say(f"**No new ground area on this estimate; the {'outbuilding' if by_out <= by_total else 'total'} limit is the one that blocks it.**")
            else:
                r.say(f"**Rough new ground area: up to about {room:.0f} m²** (the {'outbuilding' if by_out <= by_total else 'total'} limit binds). Porches and overhangs may reduce it.")
            r.say("This assumes the biggest outline is the house. Converting a building does not change the ground it covers. "
                  "Removing one frees area only within both limits.")
        else:
            r.say(f"Outbuilding limit: about {cap:.0f} m². No building outlines on the map, so room left is unknown.")
    else:
        r.say("Not worked out for this zone. Ask the city.")

    r.h("5. A basement home")
    r.rule("Not allowed in a flood plain.", "5.99.80.3.b", "Where a dwelling is located in a floodplain, an additional dwelling unit within a basement or cellar is prohibited.")
    r.rule("Outside a flood plain: downspouts disconnected from the sewer.", "5.99.80.5.a.1", "Downspouts shall be disconnected from the municipal sewer system and splash to grade")
    r.rule("A sump pump, with foundation drains connected to it.", "5.99.80.5.a.2",
           "A sump pump is required. Foundation drains shall be disconnected from the municipal sewer and shall be connected to the sump pump")
    r.rule("A backflow valve in the basement unit, all approved by the City Engineer or Chief Building Official.", "5.99.80.5.a.3",
           "A sanitary backflow valve shall be installed in the dwelling unit located within the basement or cellar; all to the satisfaction of the City Engineer or Chief Building Official.")

    r.h("6. Parking and doors")
    r.rule("1 space for the first home.", "5.99.80.5.c.3.a", "One parking space for the first dwelling unit")
    r.rule("1 space for the second home, **unless the lot is inside this area**: south of the river, west of Cadillac St / Henry Ford Centre Dr (and lots on Cadillac's east side), north of Tecumseh Rd, east of Prince Rd. This test does not check which side you are on.", "5.99.80.5.c.3.b",
           "One parking space for the second dwelling unit on a parcel of urban residential land except for a second dwelling unit on a parcel of urban residential land located south of the Detroit River, west of Cadillac Street or Henry Ford Centre Drive, including any lot abutting the east side of Cadillac Street or Henry Ford Centre Drive, north of Tecumseh Road, and east of Prince Road")
    r.rule("No space for the third home.", "5.99.80.5.c.3.c", "No parking space for the third dwelling unit on the parcel of urban residential land.")
    r.rule("A space is at least 5.5 m by 2.5 m (3.5 m wide beside a wall or fence).", "24.20.10.1",
           "Each parking space shall have a minimum length of 5.5 m and a minimum width of 2.5 m, except where one side of the parking space is flanked by a wall or fence, each parking space shall have a minimum length of 5.5 m and a minimum width of 3.5 m.")
    r.rule("Hard surface in the required front yard is capped (50%, more on narrow lots).", "24.28.1.3",
           "the total area of the required front yard occupied by a hard surface for the purpose of a walkway, driveway, access area or a parking space or any combination thereof cannot exceed")
    r.rule("At most one extra front door on each side that faces a street.", "5.99.80.5.c.4",
           "A maximum of one additional pedestrian entrance for each single detached dwelling, semi-detached dwelling unit, duplex dwelling, or townhouse dwelling unit may be permitted on each street line façade.")

    r.h("7. Rules for the main house (matters for additions)")
    r.say("Where a quoted row has three numbers, they are: duplex, semi-detached, single house. The bold figure is the single house.")
    w_ft = float(frontage.group(1)) * FT if frontage else None
    mins = {k: v[2] for k, v in table[0].items()}
    if (mins.get("Lot Area") and d["area"] < mins["Lot Area"]) or (w_ft and mins.get("Lot Width") and w_ft < mins["Lot Width"]):
        r.rule("**Your lot looks smaller than the minimum.** Additions to an existing single house then need at least 275 m² of lot area.", "5.20.1.5",
               "minimum lot frontage or minimum lot area is less than required by this by-law, an addition to such dwelling may be erected provided that the minimum lot area is 275.0 m2 and that the addition is in compliance with all other provisions in this by-law.")
        if d["area"] < 275:
            r.say(f"**The map shows about {d['area']:.0f} m², under 275. An addition may not be allowed without relief. Get a survey and ask the city.**")
    if table:
        for name, (num, quote, val, unit) in table[0].items():
            shown = f"{name}: **{val:g}{'' if unit == '%' else ' '}{ {'m2': 'm²'}.get(unit, unit)}**" if val is not None else f"{name}: read the quoted row"
            if name == "Gross Floor Area" and unit != "m2":
                shown, val = f"{name}: read the quoted row (the unit printed there looks wrong; ask the city)", None
            ok = r.rule(shown + (" (maximum)" if name in ("Lot Coverage", "Main Building Height", "Gross Floor Area") else " (minimum)"),
                        f"{ZONES[zone]}.5.{num}", quote, where=table[2])
            if ok and name == "Lot Area" and val:
                r.say(f"Your lot, about {d['area']:.0f} m², is **{'above' if d['area'] >= val else 'BELOW'}** this minimum (map estimate).")
            if ok and name == "Lot Width" and val and frontage:
                w = float(frontage.group(1)) * FT
                r.say(f"Parcel record frontage, about {w:.1f} m, is **{'above' if w >= val else 'BELOW'}** this figure. The by-law measures width its own way.")
        missing = [n for n in ("Lot Width", "Lot Area", "Lot Coverage", "Main Building Height", "Front Yard Depth", "Rear Yard Depth", "Side Yard Width") if n not in table[0]]
        if missing:
            r.say("Not found by this test: " + ", ".join(missing) + ". Ask the city.")
    else:
        r.say(f"This test does not read the table for zone {', '.join(d['zones']) or 'unknown'}. Ask the city.")

    r.h("Not found here — ask the city")
    for q in ["Floodway, floodplain and drain or watercourse setbacks (s.5.40), which can affect any building.",
              "Corner lots and through lots have extra setback rules (s.5.10.1, s.5.15).", "Further parking layout rules (s.24.24 onward), porches, decks and other yard encroachments (s.5.30).",
              "Building Code items (fire access path, fire separation, ceiling height).", "Servicing capacity, utility easements, trees, drainage.",
              "Permit fees, development charges, and how long approval takes.", "Grants or loan programs.",
              "Rental licensing or registration.", "By-law amendments passed after the April 2026 copy."]:
        r.say(q)
    r.lines += ["", f"---", f"{len(r.quotes)} rule quotes matched the by-law PDF word for word. {r.withheld} withheld. "
                "A matching quote proves the words are in the by-law. It does not prove the rule applies to your lot."]
    return r

def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    d = lookup(" ".join(sys.argv[1:]))
    r = build(d)
    out = HERE / "reports"; out.mkdir(exist_ok=True)
    f = out / (re.sub(r"\W+", "-", d["address"].lower()).strip("-") + ".md")
    f.write_text("\n".join(r.lines) + "\n")
    print(f"{f}\nquotes matched: {len(r.quotes)}, withheld: {r.withheld}")

if __name__ == "__main__":
    main()
