"""Builds the two equipment-proposal PDFs for the Switchgear and Protection Laboratory.

    python build_proposal.py

Writes, next to this file:
    Switchgear_Lab_Proposal_Estimated.pdf   (indicative prices filled in)
    Switchgear_Lab_Proposal_Blank.pdf       (price cells empty, to fill by hand)

Edit EQUIPMENT below to change items, quantities or estimated prices; both PDFs follow.
Prices are indicative, in Indian rupees, excluding GST.
"""
import os
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

HERE = os.path.dirname(os.path.abspath(__file__))
TITLE = "Switchgear and Protection Laboratory"
DATE = "15 December 2026"
TRANSPORT_PCT = 5   # transport, installation and commissioning
GST_PCT = 18

NAVY = colors.HexColor("#1f3a5f")
LIGHT = colors.HexColor("#e8eef6")
GRID = colors.HexColor("#9aa7b8")

EXPERIMENTS = [
    (1, "Identify various switchgears in the laboratory and write their specifications."),
    (2, "Test HRC fuse by performing the load test."),
    (3, "Test MCB by performing the load test."),
    (4, "Dismantle MCCB/ELCB and identify various parts."),
    (5, "Dismantle ACB/VCB and identify different parts."),
    (6, "Set the plug and time (with PSM, TSM) of induction type electromagnetic relay."),
    (7, "Test electromagnetic over-current relay by performing load test."),
    (8, "Simulate differential protection scheme for transformer with power system simulation kit."),
    (9, "Test the working of the single phasing preventer using a three phase induction motor."),
    (10, "Simulate transmission line protection by using the impedance relay/over current relay "
         "for various faults (on transmission line protection simulation kit)."),
    (11, "Dismantle Thyrite type arrester and identify different parts."),
    (12, "Perform neutral earthing at different substations / locations."),
]

# (group, [(item, specification, experiments, qty, unit estimate in Rs.)])
EQUIPMENT = [
    ("A. Common test and safety equipment", [
        ("Single-phase variac (auto-transformer)", "0-270 V, 10 A, panel mounted, with fuse and meters", "2, 3, 6, 7", 1, 7500),
        ("Resistive load bank (lamp / rheostat type)", "230 V AC, 0-20 A in steps, with switches and MCB", "2, 3, 7", 1, 22000),
        ("Primary current injection test set", "230 V in, 0-200 A out, digital ammeter, built-in timer", "2, 3, 6, 7", 1, 65000),
        ("Digital clamp meter / multimeter", "True RMS, 600 A AC, CAT III", "2, 3, 7, 9, 12", 4, 3000),
        ("Digital stopwatch", "1/100 s resolution", "2, 3, 6, 7", 4, 600),
        ("Heavy-duty connecting leads and lugs set", "2.5 mm² and 6 mm² copper, assorted lengths", "2 to 10", 1, 4500),
        ("Dismantling tool kit", "Spanners, screwdrivers, pliers, Allen keys, torque wrench", "4, 5, 11", 2, 3500),
        ("Electrical safety kit", "1000 V insulating gloves, rubber mats, goggles, first-aid box", "All", 1, 8000),
    ]),
    ("B. Switchgear specimens", [
        ("Switchgear display board / cut-section models", "Fuse, MCB, MCCB, ELCB, isolator, contactor, with name plates", "1", 1, 28000),
        ("HRC cartridge fuse kit with bases", "2 A to 32 A assorted, 415 V, with fuse carriers", "2", 1, 6000),
        ("MCB set with test enclosure", "SP and DP, B and C curve, 6 A, 10 A, 16 A, 32 A", "3", 1, 7500),
        ("MCCB, 3 pole (for dismantling)", "100 A, 415 V, 25 kA, thermal-magnetic", "4", 1, 6500),
        ("ELCB / RCCB, 2 pole (for dismantling)", "40 A, 30 mA sensitivity, 240 V", "4", 2, 2200),
        ("ACB, 3 pole (for dismantling)", "415 V, 630 A, draw-out type. A decommissioned unit from a utility may replace this", "5", 1, 95000),
        ("VCB cut-away demonstration model", "11 kV vacuum interrupter, operating mechanism visible", "5", 1, 55000),
    ]),
    ("C. Relays and protection schemes", [
        ("Electromagnetic IDMT over-current relay", "Induction disc type, plug setting 50-200 %, TMS 0.1-1.0, 1 A / 5 A", "6, 7", 2, 14000),
        ("Current transformers", "100/5 A and 50/5 A, class 1, 5 VA", "7, 8, 10", 3, 2500),
        ("Over-current relay test bench", "CT, MCB, loading unit, digital timer and meters on one panel", "6, 7", 1, 85000),
        ("Transformer differential protection simulation kit", "Transformer model, CTs, differential relay, fault switches, meters", "8", 1, 125000),
        ("Single phasing preventer unit", "3 phase, 415 V, with contactor and indication", "9", 1, 9500),
        ("3 phase induction motor with DOL starter", "1.5 kW (2 HP), 415 V, 1440 rpm, with terminal box. Skip if already available", "9", 1, 22000),
        ("3 phase variac (auto-transformer)", "0-470 V, 10 A, to vary supply and create a missing phase", "9", 1, 28000),
        ("Transmission line protection simulation kit", "Line model, impedance and over-current relays, L-G, L-L, L-L-G, 3 phase fault switches", "10", 1, 185000),
    ]),
    ("D. Overvoltage protection and earthing", [
        ("Thyrite type surge arrester (for dismantling)", "Station / distribution class with gaps and valve blocks, or cut-section model", "11", 1, 18000),
        ("Digital earth resistance tester", "3 pole, 0-2000 ohm, with test spikes and leads", "12", 1, 32000),
        ("Earth electrode test accessories", "Test stakes, cable reels, measuring tape, connecting clamps", "12", 1, 6500),
        ("Neutral earthing demonstration model", "Solid, resistance and reactance earthing, with meters", "12", 1, 38000),
    ]),
]


# Prices read from GeM catalogue listings (mkp.gem.gov.in) on 15 Dec 2026, from search-result snapshots.
# name -> (unit price Rs., source label, replacement specification or None, listing text, link)
GEM = {
    "Primary current injection test set": (310000, "GeM (similar)", None,
        "Primary current injection kits, lowest listed offer about Rs. 3.1 lakh (range 3.1 to 8 lakh). Output rating of each kit to be checked",
        "https://mkp.gem.gov.in/measuring-and-observing-and-testing-instruments-electrical-measuring-and-testing-equipment-and-accessories-primary-current-injection-kit"),
    "Digital clamp meter / multimeter": (4000, "GeM", "True RMS AC/DC clamp meter, 4 digit, Sigma SG 903 or equal",
        "Sigma SG 903 digital AC/DC True RMS clamp meter, Rs. 4,000",
        "https://mkp.gem.gov.in/true-rms-clamp-meter/digital-ac-dc-clamp-meter-sigma-sg-903/p-5116877-2738123956-cat.html"),
    "Digital stopwatch": (390, "GeM", None,
        "Winner W-999 digital stopwatch, Rs. 390",
        "https://mkp.gem.gov.in/timepieces-watches-stopwatch-v2-/search"),
    "Dismantling tool kit": (2400, "GeM", "Electrician tool kit with spanners, screwdrivers, pliers, hex keys",
        "Electrician tool kit (Makita / Proskit PK-2623B), Rs. 2,399.99",
        "https://mkp.gem.gov.in/electrician-tool-kit/pk-2623b-celectriciantoolkit/p-5116877-89376606957-cat.html"),
    "MCCB, 3 pole (for dismantling)": (4312, "GeM", None,
        "BENLO MCCB 100 A, 3 pole, 25 kA, 415 V, Rs. 4,312 (other makes Rs. 3,600 to 7,288)",
        "https://mkp.gem.gov.in/molded-case-circuit-breakers-mccb-per-iec-60947/mccb-100-amp-3-pole/p-5116877-84221390113-cat.html"),
    "Current transformers": (2655, "GeM (similar)", "Protective CT, wound primary, 100-500/5 A (BHEL spec)",
        "POWERTRAC protective current transformer, wound primary, Rs. 2,655. Protective class, not metering class 1",
        "https://mkp.gem.gov.in/protective-current-transformer-bhel-em-2705-16227/wound-primary-ct/p-5116877-42149208004-cat.html"),
    "Over-current relay test bench": (42900, "GeM (similar)", "Over-current and earth fault relay educational kit (R & CO RC-OCR)",
        "R & CO over-current and earth fault relay educational kit, Rs. 42,900. This is a static relay kit. Confirm it can show plug and time settings",
        "https://mkp.gem.gov.in/earth-fault-relay-educational-kit/over-current-earth-fault-relay-testing-kit/p-5116877-22435124912-cat.html"),
    "Single phasing preventer unit": (1270, "GeM", "Single phasing preventer relay (Multispan VPR-33), 3 phase 415 V",
        "Multispan single phasing preventer relay, Rs. 1,270",
        "https://mkp.gem.gov.in/single-phasing-preventer-relay-sppr/voltage-protection-relay/p-5116877-72148377284-cat.html"),
    "3 phase induction motor with DOL starter": (22986, "GeM (motor only)",
        "1.5 kW, 415 V, 3 phase induction motor, IE3, 6 pole. DOL starter is not in this price",
        "Singla 1.5 kW IE3 three phase motor, Rs. 22,986. DOL starter not included",
        "https://mkp.gem.gov.in/line-operated-three-phase-ac-motors-isi-marked/singla-ie3-energy-efficient-three-phase-electric-motor/p-5116877-71610252419-cat/all_sellers.html"),
    "Digital earth resistance tester": (22162, "GeM", "Digital earth resistance tester (KUSAM-MECO KM 1520 or equal) with leads",
        "KUSAM-MECO KM 1520 digital earth resistance tester, Rs. 22,162. Confirm 3 pole range",
        "https://mkp.gem.gov.in/digital-earth-resistance-meter/digital-earth-resistance-tester-km-1520/p-5116877-58851107934-cat.html"),
}

# Found on GeM but only part of the item, so the estimate stays and these are shown for reference.
GEM_PARTIAL = [
    ("HRC cartridge fuse kit with bases", "HRC fuse 6 A, 415 V: Rs. 36 to 60 each. Fuse bases not found"),
    ("MCB set with test enclosure", "MCB 16 A single pole C curve: Rs. 67 to 172. Two pole: Rs. 150 to 770. Test enclosure not found"),
    ("Electrical safety kit", "1000 V insulating gloves (IS 13774): Rs. 1,800 to 2,000 a pair, minimum 50 pairs per consignee"),
    ("ACB, 3 pole (for dismantling)", "No ACB on GeM. The nearest, a 630 A MCCB, is Rs. 24,981 to 39,488"),
    ("Single-phase variac (auto-transformer)", "No variac in the GeM catalogue. It appears only in tenders, without a price"),
]


def price_for(name, est, mode):
    return GEM[name][0] if mode == "gem" and name in GEM else est


def source_for(name, mode):
    if mode == "gem":
        return GEM[name][1] if name in GEM else "Estimate"
    return ""


def inr(n):
    """Indian digit grouping: 1,25,000."""
    n = int(round(n))
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if n < 0 else "") + s


def totals(mode="estimated"):
    sub = sum(q * price_for(n, p, mode) for _, items in EQUIPMENT for (n, _, _, q, p) in items)
    transport = sub * TRANSPORT_PCT / 100
    gst = (sub + transport) * GST_PCT / 100
    return sub, transport, gst, sub + transport + gst


def styles():
    ss = getSampleStyleSheet()
    base = ParagraphStyle("base", parent=ss["Normal"], fontName="Helvetica", fontSize=9.5, leading=13)
    return {
        "base": base,
        "small": ParagraphStyle("small", parent=base, fontSize=8, leading=10),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.2, leading=10),
        "cellb": ParagraphStyle("cellb", parent=base, fontName="Helvetica-Bold", fontSize=8.2, leading=10),
        "right": ParagraphStyle("right", parent=base, fontSize=8.2, leading=10, alignment=2),
        "rightb": ParagraphStyle("rightb", parent=base, fontName="Helvetica-Bold", fontSize=8.2, leading=10, alignment=2),
        "head": ParagraphStyle("head", parent=base, fontName="Helvetica-Bold", fontSize=8.2, leading=10,
                               textColor=colors.white),
        "headr": ParagraphStyle("headr", parent=base, fontName="Helvetica-Bold", fontSize=8.2, leading=10,
                                textColor=colors.white, alignment=2),
        "group": ParagraphStyle("group", parent=base, fontName="Helvetica-Bold", fontSize=8.6, leading=11,
                                textColor=NAVY),
        "h1": ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=13, leading=17,
                             textColor=NAVY, spaceBefore=12, spaceAfter=6),
        "title": ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=22, leading=27,
                                textColor=NAVY),
        "sub": ParagraphStyle("sub", parent=base, fontSize=12, leading=16, textColor=colors.HexColor("#444444")),
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=12, bulletIndent=2, spaceAfter=2),
    }


def on_page(c, doc, label):
    c.saveState()
    w, h = A4
    c.setStrokeColor(GRID)
    c.line(1.5 * cm, 1.4 * cm, w - 1.5 * cm, 1.4 * cm)
    c.setFont("Helvetica", 7.5)
    c.setFillColor(colors.HexColor("#555555"))
    c.drawString(1.5 * cm, 0.9 * cm, f"{TITLE} - Equipment Proposal ({label})")
    c.drawRightString(w - 1.5 * cm, 0.9 * cm, f"Page {doc.page}")
    c.restoreState()


def base_table_style(extra=()):
    return TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ] + list(extra))


def build(mode, path):
    filled = mode != "blank"
    gem = mode == "gem"
    srccol = mode != "estimated"
    S = styles()
    label = {"estimated": "with estimated prices", "gem": "with GeM prices where found",
             "blank": "blank for manual pricing"}[mode]
    doc = BaseDocTemplate(path, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                          topMargin=1.5 * cm, bottomMargin=1.9 * cm,
                          title=f"{TITLE} - Equipment Proposal", author="")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame], onPage=lambda c, d: on_page(c, d, label))])
    W = doc.width
    sub, transport, gst, grand = totals(mode)
    P = lambda t, s="base": Paragraph(t, S[s])
    story = []

    # ---- Title block
    story += [Spacer(1, 0.4 * cm),
              P("PROPOSAL FOR ESTABLISHING", "sub"),
              P(TITLE.upper(), "title"),
              Spacer(1, 4),
              P("Equipment requirement and budget for approval", "sub"),
              Spacer(1, 0.5 * cm)]
    meta = [
        ["Prepared for", "Rajiv Gandhi Proudyogiki Vishwavidyalaya (RGPV), Bhopal"],
        ["Course", "Switchgear and Protection Laboratory (EEPE***), 1 credit (L: 0, T: 0, P: 2)"],
        ["Category", "Programme Elective (PE), no prerequisites"],
        ["Date", DATE],
        ["Institution / Department", ""],
        ["Submitted by", ""],
        ["Version", {"estimated": "Indicative estimated prices, excluding GST",
                     "gem": "GeM catalogue prices where found (10 of 27 items), estimates for the rest. Excluding GST",
                     "blank": "Price columns left blank, to be filled from GeM or quotations"}[mode]],
    ]
    rows = [[P(a, "cellb"), P(b, "cell")] for a, b in meta]
    t = Table(rows, colWidths=[4.2 * cm, W - 4.2 * cm], rowHeights=[None] * 4 + [0.8 * cm, 0.8 * cm, None])
    t.setStyle(base_table_style([("BACKGROUND", (0, 0), (0, -1), LIGHT)]))
    story += [t]

    # ---- 1 Purpose
    story += [P("1. Purpose of the proposal", "h1"),
              P("The Switchgear and Protection Laboratory course has twelve practical experiments. They cover "
                "identification and testing of switchgear, dismantling of breakers and arresters, setting and "
                "testing of protective relays, simulation of transformer and transmission line protection, "
                "single phasing protection of motors, and neutral earthing. Several of these need dedicated "
                "equipment that is not general-purpose lab stock. This document lists that equipment, "
                "shows which experiment each item serves, and gives the budget needed for approval.")]

    # ---- 2 Course outcomes
    story += [P("2. Learning outcomes served", "h1")]
    cos = [("a", "Identify various types of faults in power system", "8, 10"),
           ("b", "Select suitable switchgears for different applications", "1 to 5"),
           ("c", "Test the performance of different protective relays", "6, 7"),
           ("d", "Maintain protection systems of alternators and transformers", "8"),
           ("e", "Maintain protection schemes for motors and transmission lines", "9, 10"),
           ("f", "Maintain protection schemes for power system against overvoltages", "11, 12")]
    rows = [[P("CO", "head"), P("Outcome", "head"), P("Experiments", "head")]] + \
           [[P(a, "cell"), P(b, "cell"), P(c, "cell")] for a, b, c in cos]
    t = Table(rows, colWidths=[1.2 * cm, W - 4.7 * cm, 3.5 * cm], repeatRows=1)
    t.setStyle(base_table_style([("BACKGROUND", (0, 0), (-1, 0), NAVY)]))
    story += [t]

    # ---- 3 Experiments
    story += [P("3. Experiments and equipment needed", "h1")]
    item_nos = {}
    n = 0
    for _, items in EQUIPMENT:
        for it in items:
            n += 1
            item_nos[it[0]] = n

    def uses(exp):
        out = []
        for _, items in EQUIPMENT:
            for (name, _, exps, _, _) in items:
                toks = exps.replace("All", "1 to 12").replace(" to ", "-")
                ok = False
                for part in toks.split(","):
                    part = part.strip()
                    if "-" in part:
                        a, b = part.split("-")
                        ok |= int(a) <= exp <= int(b)
                    elif part:
                        ok |= int(part) == exp
                if ok and name not in ("Electrical safety kit", "Heavy-duty connecting leads and lugs set"):
                    out.append(str(item_nos[name]))
        return ", ".join(out)

    rows = [[P("No.", "head"), P("Experiment", "head"), P("Equipment (item numbers in section 4)", "head")]]
    for no, text in EXPERIMENTS:
        rows.append([P(str(no), "cell"), P(text, "cell"), P(uses(no), "cell")])
    t = Table(rows, colWidths=[1.0 * cm, W - 6.2 * cm, 5.2 * cm], repeatRows=1)
    t.setStyle(base_table_style([("BACKGROUND", (0, 0), (-1, 0), NAVY)]))
    story += [t, Spacer(1, 4),
              P("Item numbers 6 (connecting leads) and 8 (safety kit) are used in every experiment and are not repeated per row.", "small")]

    # ---- 4 Equipment & pricing
    story += [P("4. Equipment list and cost", "h1")]
    hdr = [P("No.", "head"), P("Equipment", "head"), P("Specification", "head"), P("Exp.", "head"),
           P("Qty", "headr"), P("Unit price (Rs.)", "headr"), P("Amount (Rs.)", "headr")]
    cw = [0.9 * cm, 4.1 * cm, 5.4 * cm, 1.4 * cm, 1.0 * cm, 2.6 * cm, 2.6 * cm]
    if srccol:
        hdr.append(P("GeM / quote ref.", "head"))
        cw = [0.8 * cm, 3.5 * cm, 4.5 * cm, 1.2 * cm, 0.9 * cm, 2.2 * cm, 2.3 * cm, 2.1 * cm]
    ncol = len(cw)
    scale = W / sum(cw)
    cw = [c * scale for c in cw]
    rows = [hdr]
    extra = [("BACKGROUND", (0, 0), (-1, 0), NAVY)]
    row_h = [None]
    no = 0
    for gname, items in EQUIPMENT:
        rows.append([P(gname, "group")] + [""] * (ncol - 1))
        r = len(rows) - 1
        extra += [("SPAN", (0, r), (-1, r)), ("BACKGROUND", (0, r), (-1, r), LIGHT)]
        row_h.append(None)
        for (name, spec, exps, qty, price) in items:
            no += 1
            if gem and name in GEM and GEM[name][2]:
                spec = GEM[name][2]
            price = price_for(name, price, mode)
            row = [P(str(no), "cell"), P(name, "cellb"), P(spec, "cell"), P(exps, "cell"),
                   P(str(qty), "right"),
                   P(inr(price) if filled else "", "right"),
                   P(inr(price * qty) if filled else "", "right")]
            if srccol:
                row.append(P(source_for(name, mode), "cell"))
            rows.append(row)
            row_h.append(None if filled else 1.05 * cm)
    t = Table(rows, colWidths=cw, repeatRows=1, rowHeights=row_h)
    t.setStyle(base_table_style(extra))
    story += [t]

    # ---- 5 Budget summary
    pct_t, pct_g = TRANSPORT_PCT, GST_PCT
    f = (lambda v: inr(v)) if filled else (lambda v: "")
    brows = [
        ["Sub-total of equipment (items 1 to %d)" % no, f(sub)],
        ["Transport, installation and commissioning (%d %% of sub-total)" % pct_t, f(transport)],
        ["GST (%d %% on the two lines above)" % pct_g, f(gst)],
        ["GRAND TOTAL", f(grand)],
    ]
    rows = [[P("Budget head", "head"), P("Amount (Rs.)", "headr")]]
    for i, (a, b) in enumerate(brows):
        st = "cellb" if i == 3 else "cell"
        rows.append([P(a, st), P(b, "rightb" if i == 3 else "right")])
    bt = Table(rows, colWidths=[W - 4.5 * cm, 4.5 * cm],
               rowHeights=[None] + [None if filled else 0.9 * cm] * 4)
    bt.setStyle(base_table_style([("BACKGROUND", (0, 0), (-1, 0), NAVY),
                                  ("BACKGROUND", (0, 4), (-1, 4), LIGHT),
                                  ("ALIGN", (1, 4), (1, 4), "RIGHT")]))
    story += [KeepTogether([P("5. Budget summary", "h1"), bt])]

    # ---- 6 Notes
    notes = [
        "Quantities are for one working set per experiment. Students work in groups on a rotation basis. "
        "If the batch is large, the quantities of the common items can be increased.",
        "The ACB, VCB and arrester are used only for dismantling. Decommissioned units from a utility "
        "substation or a supplier can replace new ones, which would lower the cost.",
        "The motor (item %d) can be dropped from the budget if the laboratory already has a 3 phase induction motor." % item_nos["3 phase induction motor with DOL starter"],
        "Experiment 12 is carried out at substations or other locations. Visit and transport costs "
        "are not included above.",
    ]
    if gem:
        notes.insert(0, "Items marked GeM carry the price listed on the GeM catalogue (mkp.gem.gov.in), read on "
                        "15 December 2026 from search snapshots. GeM (similar) means the listing is close to the "
                        "need but not identical. Estimate means no suitable GeM listing was found, so the earlier "
                        "market estimate is kept. Prices change, so confirm each on the live GeM page, "
                        "and use a GeM bid for the items marked Estimate. All prices exclude GST.")
        notes.append("The primary current injection set (item 3) is the largest GeM change. GeM kits start near "
                     "Rs. 3.1 lakh and may be larger than the 200 A set needed. If the over-current relay test bench "
                     "can supply the test current, this item can be dropped.")
    elif filled:
        notes.insert(0, "All prices are indicative market estimates in Indian rupees, excluding GST. They are not "
                        "quotations. Final prices should be confirmed with at least three supplier quotations "
                        "before purchase.")
    else:
        notes.insert(0, "Price cells are left blank. Fill them in from supplier quotations, then write the totals in "
                        "the budget summary. Attach the quotations to this proposal.")
    story += [P("6. Notes and assumptions", "h1")] + [Paragraph(x, S["bullet"], bulletText="•") for x in notes]

    # ---- GeM references
    if gem:
        item_no = lambda n: str(item_nos[n])
        rows = [[P("No.", "head"), P("GeM listing used", "head"), P("Link", "head")]]
        for name in sorted(GEM, key=lambda n: item_nos[n]):
            rows.append([P(item_no(name), "cell"), P(GEM[name][3], "cell"),
                         Paragraph('<link href="%s" color="#1a5fb4">open on GeM</link>' % GEM[name][4], S["cell"])])
        t = Table(rows, colWidths=[1.0 * cm, W - 4.2 * cm, 3.2 * cm], repeatRows=1)
        t.setStyle(base_table_style([("BACKGROUND", (0, 0), (-1, 0), NAVY)]))
        rows2 = [[P("No.", "head"), P("Found on GeM, but not used in the total", "head")]]
        for name, txt in GEM_PARTIAL:
            rows2.append([P(item_no(name), "cell"), P(txt, "cell")])
        t2 = Table(rows2, colWidths=[1.0 * cm, W - 1.0 * cm], repeatRows=1)
        t2.setStyle(base_table_style([("BACKGROUND", (0, 0), (-1, 0), NAVY)]))
        story += [KeepTogether([P("7. GeM listings used", "h1"), t]), Spacer(1, 8), t2]

    # ---- Approval
    sig = [[P("Prepared by", "cellb"), P("Head of Department", "cellb"), P("Principal / Director", "cellb"),
            P("Purchase committee", "cellb")],
           ["", "", "", ""],
           [P("Name:", "small"), P("Name:", "small"), P("Name:", "small"), P("Name:", "small")],
           [P("Signature and date:", "small")] * 4]
    st = Table(sig, colWidths=[W / 4] * 4, rowHeights=[None, 1.6 * cm, 0.7 * cm, 0.7 * cm])
    st.setStyle(base_table_style([("BACKGROUND", (0, 0), (-1, 0), LIGHT), ("VALIGN", (0, 2), (-1, -1), "TOP")]))
    story += [KeepTogether([P("8. Approval" if gem else "7. Approval", "h1"),
                            P("Recommended and approved for procurement, subject to the budget above.", "base"),
                            Spacer(1, 6), st])]

    doc.build(story)


if __name__ == "__main__":
    build("estimated", os.path.join(HERE, "Switchgear_Lab_Proposal_Estimated.pdf"))
    build("gem", os.path.join(HERE, "Switchgear_Lab_Proposal_GeM_Prices.pdf"))
    build("blank", os.path.join(HERE, "Switchgear_Lab_Proposal_Blank.pdf"))
    for m in ("estimated", "gem"):
        s, t, g, gt = totals(m)
        print(m, "sub", inr(s), "transport", inr(t), "gst", inr(g), "grand", inr(gt))
