from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle

S = getSampleStyleSheet()
N, H1, H2, T = S["Normal"], S["Heading1"], S["Heading2"], S["Title"]
small = S["Normal"].clone("small", fontSize=8, leading=10)

def tbl(rows, widths):
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
    ]))
    return t

doc = SimpleDocTemplate("tests/data/vantara_annual_report_2025.pdf", pagesize=A4,
                        leftMargin=2*cm, rightMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
                        title="Vantara Freight - Annual Report 2025")
st = []

# ---- Page 1
st += [Paragraph("Vantara Freight - Annual Report 2025", T),
       Paragraph("1. Highlights", H1),
       Paragraph("Vantara Freight, headquartered in Rotterdam, closed 2025 with strong growth in all segments. "
                 "Revenue grew 13.6% to EUR 468.9 million, driven mainly by contract logistics and sea freight. "
                 "Net debt fell to EUR 82.5 million as operating cash flow improved.", N),
       Spacer(1, 10),
       Paragraph("Table 1 - Financial summary (EUR million)", H2),
       tbl([["Metric", "2024", "2025", "Change"],
            ["Revenue", "412.6", "468.9", "+13.6%"],
            ["EBITDA (1)", "58.2", "71.4", "+22.7%"],
            ["Net income", "31.9", "40.1", "+25.7%"],
            ["Net debt", "96.0", "82.5", "-14.1%"]], [6*cm, 3*cm, 3*cm, 3*cm]),
       Spacer(1, 6),
       Paragraph("(1) 2024 figures are restated for the adoption of the new lease accounting standard. "
                 "EBITDA originally reported for 2024 was EUR 55.9 million.", small),
       PageBreak()]

# ---- Page 2
st += [Paragraph("2. Segments and operations", H1),
       Paragraph("Table 2 - Revenue by segment (EUR million)", H2),
       tbl([["Segment", "2024", "2025", "Growth"],
            ["Road freight", "231.4", "249.8", "+8.0%"],
            ["Sea freight", "98.7", "117.3", "+18.8%"],
            ["Air freight", "41.5", "47.0", "+13.3%"],
            ["Contract logistics", "41.0", "54.8", "+33.7%"],
            ["Total", "412.6", "468.9", "+13.6%"]], [6*cm, 3*cm, 3*cm, 3*cm]),
       Spacer(1, 10),
       Paragraph("No segment other than contract logistics exceeded 20% growth in 2025.", N),
       Spacer(1, 10),
       Paragraph("Table 3 - Operational data (year end)", H2),
       tbl([["Indicator", "2024", "2025"],
            ["Employees", "2,990", "3,240"],
            ["Trucks (owned)", "1,085", "1,180"],
            ["Of which electric trucks", "64", "142"],
            ["Warehouses", "24", "27"],
            ["Warehouse area (thousand m2)", "520", "610"],
            ["CO2 intensity (g CO2 per tonne-km)", "71", "63"]], [7*cm, 3*cm, 3*cm]),
       PageBreak()]

# ---- Page 3
st += [Paragraph("3. Regions, risks and outlook", H1),
       Paragraph("Table 4 - Revenue by region 2025 (EUR million)", H2),
       tbl([["Region", "Revenue", "Share of total"],
            ["Benelux", "187.6", "40%"],
            ["DACH", "117.2", "25%"],
            ["Nordics", "70.3", "15%"],
            ["Southern Europe", "56.3", "12%"],
            ["Rest of world", "37.5", "8%"],
            ["Total", "468.9", "100%"]], [6*cm, 3*cm, 3*cm]),
       Spacer(1, 10),
       Paragraph("Principal risks", H2),
       Paragraph("Fuel price volatility: a 10% increase in diesel prices would reduce EBITDA by approximately "
                 "EUR 6.2 million, before mitigation through fuel surcharges. Driver shortage: the vacancy rate for "
                 "drivers was 7.5% at year end. Regulation: the extension of EU emissions trading to road transport "
                 "(ETS2) is expected to start in 2027.", N),
       Spacer(1, 10),
       Paragraph("Outlook 2026", H2),
       Paragraph("The company expects revenue growth of 10% to 12% in 2026 and an EBITDA margin of at least 16%. "
                 "These figures are guidance, not results.", N),
       PageBreak()]

# ---- Page 4
st += [Paragraph("4. Governance and shareholders", H1),
       Paragraph("Chair of the Supervisory Board: Pieter Valk. Chief Executive Officer: Annelies de Groot. "
                 "Chief Financial Officer: Marcus Bell.", N),
       Spacer(1, 8),
       Paragraph("Earnings per share for 2025 were EUR 0.85, based on 47.2 million shares outstanding. "
                 "The Board proposes a dividend of EUR 0.34 per share, a payout ratio of 40%. "
                 "The dividend will be paid on 12 June 2026 if approved.", N),
       Spacer(1, 8),
       Paragraph("The Annual General Meeting will be held on 21 May 2026 in Rotterdam.", N)]

doc.build(st)
print("pdf ok")
