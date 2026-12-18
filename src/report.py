"""Build NL_FlightDelays.pdf from the saved results, then check its fonts, sizes and length.

Every number is read from outputs/metrics.json or outputs/tables. Charts are placed at the
exact size they were drawn, so the 12 pt text inside them stays 12 pt on the page.
"""
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
import pymupdf
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (CondPageBreak, Image, KeepTogether, ListFlowable, ListItem, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

import predict
from src import config, metrics
from src.charts import INK, INK_2, LATE, WIDTH, short_airline
from src.readme import MONTHS, actions, verdicts

OUT = config.ROOT / "NL_FlightDelays.pdf"
TITLE = "Flight delays and cancellations: what goes wrong, and can we see it coming?"
WEB_SCREENSHOT = config.TABLEAU / "web_screenshot.png"     # added after the dashboard is published
CHART_DPI = 200
MIN_PT, MAX_PAGES = 12, 15
MARGIN = (A4[0] - WIDTH * inch) / 2
TINT, RULE = colors.HexColor("#FFF4EC"), colors.HexColor("#D0D0D0")

BODY = ParagraphStyle("body", fontName="Arial", fontSize=12, leading=16.5, textColor=INK, spaceAfter=8, alignment=TA_LEFT,
                      bulletFontName="Arial", bulletFontSize=12)
CELL = ParagraphStyle("cell", parent=BODY, leading=15, spaceAfter=0)
HEAD_CELL = ParagraphStyle("headcell", parent=CELL, fontName="Arial-Bold", textColor=colors.white)
CAPTION = ParagraphStyle("caption", parent=BODY, textColor=INK_2, spaceBefore=2, spaceAfter=14)
H1 = ParagraphStyle("h1", parent=BODY, fontName="Arial-Bold", fontSize=17, leading=21, spaceBefore=12, spaceAfter=8, textColor=LATE,
                    keepWithNext=1)
H2 = ParagraphStyle("h2", parent=BODY, fontName="Arial-Bold", fontSize=13, leading=17, spaceBefore=8, spaceAfter=5, keepWithNext=1)
TITLE_STYLE = ParagraphStyle("title", parent=BODY, fontName="Arial-Bold", fontSize=22, leading=27, spaceAfter=8)


def register_fonts() -> bool:
    """Register Arial for embedding; False if this computer does not have it."""
    for folder in (Path("C:/Windows/Fonts"), Path("/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"),
                   Path("/usr/share/fonts/truetype/msttcorefonts")):
        for regular, bold in (("arial.ttf", "arialbd.ttf"), ("Arial.ttf", "Arial Bold.ttf"), ("Arial.ttf", "Arial_Bold.ttf")):
            if (folder / regular).exists() and (folder / bold).exists():
                pdfmetrics.registerFont(TTFont("Arial", str(folder / regular)))
                pdfmetrics.registerFont(TTFont("Arial-Bold", str(folder / bold)))
                pdfmetrics.registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial", boldItalic="Arial-Bold")
                return True
    return False


def p(text, style=BODY):
    return Paragraph(text, style)


def bullets(items, numbered=False):
    return ListFlowable([ListItem(p(x, ParagraphStyle("li", parent=BODY, spaceAfter=4)), leftIndent=18) for x in items],
                        bulletType="1" if numbered else "bullet", bulletFontName="Arial", bulletFontSize=12,
                        bulletColor=LATE, leftIndent=18, spaceAfter=8)


def chart(name, text, *before):
    """A chart at its drawn size with its heading (and any lead-in) and interpretation, kept on one page."""
    path = next(config.FIGURES.glob(f"{name}*.png"))
    img = Image(str(path))
    img.drawWidth, img.drawHeight = img.imageWidth / CHART_DPI * inch, img.imageHeight / CHART_DPI * inch
    return KeepTogether([*before, img, p(text, CAPTION)])


def table(header, rows, widths):
    data = [[p(escape(h), HEAD_CELL) for h in header]] + [[p(str(c), CELL) for c in r] for r in rows]
    t = Table(data, colWidths=[w * inch for w in widths], repeatRows=1, splitByRow=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#444444")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTNAME", (0, 0), (-1, -1), "Arial"), ("LINEBELOW", (0, 1), (-1, -1), 0.5, RULE), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7F7F7")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


def box(flowables):
    t = Table([[flowables]], colWidths=[WIDTH * inch])
    t.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), "Arial"), ("BACKGROUND", (0, 0), (-1, -1), TINT), ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor(LATE)),
                           ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                           ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return t


def link(label, url):
    shown = url if url == config.LINK_PENDING else f'<link href="{escape(url)}" color="#1F5FBF"><u>{escape(url)}</u></link>'
    return f"<b>{label}:</b> {shown}"


def story(m) -> list:
    a, d, mm, imp = m["analysis"], m["data"], m["model"], m["impact"]
    k, t, c, ko, aa, rt, ap = (a[x] for x in ("kpis", "time", "causes", "knock_on", "airline_adjusted", "routes", "airports"))
    cs, test, al, bands = k["cause_share"], mm["test"], a["airlines"], m["model_bands"]
    pax, src = imp["passengers_per_flight"], imp["passengers_source"]
    worst_al, best_al = short_airline([al["worst_airline"], al["best_airline"]])
    caught, rule, false = mm["caught_per_100_delayed"], mm["rule3_caught_per_100_delayed_same_count"], mm["false_alarms_per_100_warnings"]
    links = p(link("Dashboard", config.TABLEAU_URL) + "<br/>" + link("Code and data", config.GITHUB_URL))

    top_routes = pd.read_csv(config.TABLES / "route_kpis.csv").head(5)
    cross = pd.read_csv(config.TABLES / "departure_vs_arrival_2x2.csv")
    left_late = cross[cross.departed_late]
    on_time = 100 * left_late[~left_late.arrived_late].flights.sum() / left_late.flights.sum()
    example = predict.score({"airline": "DL", "origin": "ATL", "destination": "LGA", "date": "2015-12-18", "dep": "1830"},
                            predict.load_model())

    out = [
        p(TITLE, TITLE_STYLE), links,
        box([p("<b>Summary</b>"), bullets([
            f"In 2015, <b>{k['delay_rate']:.1f}%</b> of completed US domestic flights arrived 15 or more minutes late and "
            f"{k['cancel_rate']:.2f}% of scheduled flights were cancelled.",
            f"<b>Delays spread from plane to plane.</b> After a late previous flight by the same aircraft, "
            f"{ko['p_dep_late_given_prev_late']:.0f}% of flights left late, against {ko['p_dep_late_given_prev_on_time']:.0f}% otherwise. "
            f"Late aircraft is the largest recorded cause ({cs['Late aircraft']:.0f}% of delay minutes).",
            f"<b>Time of day matters far more than weekday.</b> Evening flights were late {t['evening_vs_morning_ratio']:.1f} times as often as early-morning ones.",
            f"<b>The warning tool helps, modestly.</b> On flights it had never seen it caught {caught:.0f} of every 100 delayed flights; "
            f"a simple rule caught {rule:.0f}. {false:.0f} of every 100 warnings were false alarms, against "
            f"{100 - 100 * mm['test_actual_rate']:.0f} when picking at random.",
            "<b>First action:</b> add buffer to aircraft turns under 45 minutes, starting with evening departures."])]),

        p("1. Business context", H1),
        p("A flight-tracking and trip-planning company hears more complaints about delays and cancellations than about anything "
          "else. Travellers want to know, before they leave for the airport, whether their flight is likely to be late. Airline "
          "partners want to know where problems build up. Today the company can answer neither, because its flight records are "
          "raw and too large for a spreadsheet."),
        p("<b>The problem this report solves:</b> which flights are most likely to arrive 15 or more minutes late, and why, so that "
          "travellers and airline partners can be warned before departure."),

        p("2. Data overview", H1),
        p(f"The data has {d['rows']:,} scheduled flights by {d['airlines']} airlines between {d['airports']} airports, covering all "
          f"{d['days']} days of 2015, with separate lists of airlines and airports. "
          f"{k['measured']:,} flights were completed and not diverted; {k['delayed']:,} of them arrived late."),
        p("Rules fixed before any analysis", H2),
        bullets([
            "<b>Delayed:</b> arrived 15 or more minutes late. <b>Completed:</b> not cancelled.",
            f"<b>Diverted flights</b> ({k['diversion_rate']:.2f}% of completed flights) are left out of the Delay Rate, because the file records "
            f"no arrival delay for them. Counting them as not delayed would move the rate from {d['delay_rate_excl_diverted']:.2f}% to "
            f"{d['delay_rate_incl_diverted']:.2f}%.",
            "<b>Every rate is a ratio of sums</b>, never an average of rates."]),
        p("Main data problems and what the fixes changed", H2),
        table(["Problem", "Fix", "Effect"], [
            ["October airports stored as numbers, not letter codes", "Matched back to letter codes, then checked against the official list",
             f"October airports: {d['october_origin_airports_before']} before, {d['october_origin_airports_after']} after; "
             f"{d['october_rows']:,} flights recovered"],
            ["Times stored as plain numbers, in local time", "Turned into real times with each airport's time zone", "Each aircraft's day is in true order"],
            ["Blank delay causes", "Read as &ldquo;does not apply&rdquo;: only late flights have causes", f"Cause shares use the {d['cause_rows']:,} late flights"],
            ["Missing or wrong airport locations", "Corrected, then checked against distance", "All 322 airports can be mapped" if d["airports"] == 322 else f"All {d['airports']} airports can be mapped"],
            ["US Airways stops in June", "Kept and labelled", f"{d['us_airways_rows']:,} flights, January to June only"],
        ], [1.9, 2.3, 2.1]),
        Spacer(1, 8),
        p("All checks, including those that found nothing wrong, are in the cleaning log (<b>data/cleaning_log.md</b>)."),

        p("3. Analysis", H1),
        chart("fig02", f"Flights leaving at 17:00 or later were late {t['evening_delay_rate']:.0f}% of the time, against "
              f"{t['early_morning_delay_rate']:.0f}% before 08:00. No weekday is more than {t['weekday_max_abs_gap_pp']:.1f} points from the yearly rate.", p("When: delays build through the day", H2)),
        chart("fig08", f"A flight is {ko['knock_on_ratio']:.1f} times as likely to leave late when the aircraft's previous flight did. Bad days "
              f"explain only part of this: among flights leaving the same airport on the same day in the same hour, {ko['same_hour_rate_after_late']:.0f}% left "
              f"late against {ko['same_hour_rate_after_on_time']:.0f}%, still {ko['same_hour_ratio']:.1f} times. It helps explain why delays grow through the day.", p("Why: delay passes from one flight to the next", H2), p("Each aircraft was followed through its day, linking every flight to the same aircraft's previous one.")),
        chart("fig09", f"Short turns pass the delay on. With a late inbound aircraft, {ko['turn_under45_prev_late_rate']:.0f}% of departures left late after a "
              f"scheduled turn under 45 minutes, against {ko['turn_120plus_prev_late_rate']:.0f}% after two hours or more. These groups differ in other ways "
              "too, so a trial should confirm how much extra buffer helps."),
        chart("fig05", f"{worst_al} was late most often ({al['worst_airline_rate']:.0f}%) and {best_al} least ({al['best_airline_rate']:.0f}%). Comparing "
              f"airlines on the same airports, hours and months narrows the gap from {aa['raw_gap_pp']:.0f} to {aa['adjusted_gap_pp']:.0f} points. Most of the "
              "difference therefore stays with the airline.", p("Who: airlines differ, even on equal terms", H2)),
        p("Where: a few routes stand out; big airports are only a little worse", H2),
        p(f"The {rt['routes_365plus']:,} routes with about a flight a day or more carry {rt['share_flights_on_365plus_routes']:.0f}% of flights. The riskiest is "
          f"{rt['worst_route']} (Chicago to Aspen), late on {rt['worst_route_rate']:.0f}% of {rt['worst_route_flights']:,} flights. The 30 busiest airports had a Delay Rate "
          f"of {ap['top30_delay_rate']:.1f}%, against {ap['rest_delay_rate']:.1f}% elsewhere, and a slightly lower cancellation rate."),
        table(["Riskiest routes", "Flights", "Late", "Late, adjusted for route size"],
              [[x.route, f"{x.measured:,}", f"{x.delay_rate:.0f}%", f"{x.delay_rate_shrunk:.0f}%"] for x in top_routes.itertuples()],
              [1.8, 1.1, 1.0, 2.4]),
        Spacer(1, 10),
        chart("fig01", f"The pattern changes by season. The worst single month was {short_airline([al['worst_airline_month'].split(',')[0]])[0]} in "
              f"{MONTHS[al['worst_airline_month'].split(', ')[1]]} ({al['worst_airline_month_rate']:.0f}%). Across all airlines, "
              f"{MONTHS[t['worst_month']]} was worst ({t['worst_month_rate']:.0f}%) and {MONTHS[t['best_month']]} best ({t['best_month_rate']:.0f}%)."),
        chart("fig07", f"Weather caused {c['cancel_reason_shares']['Weather']:.0f}% of cancellations, mostly in "
              f"{' and '.join(MONTHS[x] for x in c['weather_cancel_top2_months'])}. Ten days alone held {c['top10_days_share_of_cancellations']:.0f}% of the year's "
              "cancellations, so cancellations come in bursts while delays are a daily problem.", p("Cancellations: a different problem, led by weather", H2)),
        chart("fig06", f"Late aircraft accounts for {cs['Late aircraft']:.0f}% of recorded delay minutes, the airline itself {cs['Airline']:.0f}%, and air traffic and "
              f"airport operations {cs['Air system']:.0f}%. Weather ({cs['Weather']:.0f}%) means extreme weather only; "
              f'<link href="{c["bts_causes_url"]}" color="#1F5FBF"><u>milder weather counts under air system</u></link>.'),
        chart("fig10", f"A late departure usually means a late arrival: only {on_time:.0f}% of flights that left 15 or more minutes late still arrived on "
              f"time. Longer flights win back more minutes, but not enough to be late less often.",
              p("Can a late flight make up time in the air?", H2)),
        KeepTogether([p("Were the first expectations right?", H2),
              p("These were written before the analysis, with fixed rules for judging them. An early draft dashboard of the same data "
                "had been seen by then, so they are not a blind test."), table(["Expectation", "Verdict", "Evidence"],
              [[f"{v['id']} {escape(v['topic'])}", f"<b>{v['verdict']}</b>", escape(v["evidence"])] for v in verdicts()], [1.35, 0.95, 4.0])]),
        Spacer(1, 10),

        p("4. Approach: the warning tool", H1),
        p("The tool gives each flight a percentage chance of arriving late, using only facts known at booking: airline, flight number, "
          "airports, date, scheduled times and distance. Automated tests fail if any after-departure column is used."),
        bullets([
            "<b>Why a simple model:</b> logistic regression was kept because a more complex model (LightGBM) gained too little to "
            "justify being harder to explain.",
            "<b>How it was tested:</b> it learned from January to August, its settings were chosen on September and October, and it was "
            "tested once on November and December. Shuffling flights at random looks better but lets a model learn from the days it is tested on.",
            f"<b>When it warns:</b> at a risk of {100 * mm['threshold']:.0f}% or more, set to the riskiest fifth of September and October flights."]),
        chart("fig13", f"Warning on {mm['flagged_share_pct']:.0f}% of flights, the tool caught <b>{caught:.0f} of every 100 delayed flights</b>. The best simple rule (an "
              f"airline's past delay rate at that hour), warning on the same number, caught {rule:.0f}. Of every 100 warnings, <b>{false:.0f} were false alarms</b>; "
              f"picking flights at random would give {100 - 100 * mm['test_actual_rate']:.0f}."),
        table(["Method", "AUC (0.5 = guessing, 1 = perfect)"], [
            ["Every flight on time", f"{mm['rule1_auc']:.3f}"], ["Past delay rate for the hour", f"{mm['rule2_auc']:.3f}"],
            ["Past delay rate for the airline and hour", f"{mm['rule3_auc']:.3f}"], ["<b>The warning tool</b>", f"<b>{test['auc']:.3f}</b>"],
            ["Day-of-travel version, two hours before departure", f"{mm['model_b']['auc']:.3f}"]], [3.9, 2.4]),
        Spacer(1, 10),
        chart("fig14", "The ranking holds, but the percentages read low: November and December ran later than the tool expected. It needs recalibrating "
              f"each season. Flights it called High risk were late {bands['High']['actual_delay_rate_pct']:.0f}% of the time, against "
              f"{bands['Low']['actual_delay_rate_pct']:.0f}% for Low risk.", p("How far to trust the percentages", H2)),
        KeepTogether([p("What a warning looks like", H2),
                      p("The example is Delta from Atlanta to New York LaGuardia on 18 December 2015 at 18:30. Anyone can score a flight, or a "
                        "file of flights, with <b>predict.py</b>."),
                      box([p(escape(x)) for x in predict.format_result(example).split("\n") if x.strip()])]),
        Spacer(1, 10),

        p("5. Results and recommendations", H1),
        p("What it could mean", H2),
        p(f"Catching about {caught:.0f}% of delayed flights before departure would give early warning on about "
          f"{imp['warned_delayed_flights_per_month']:,.0f} delayed flights, or about <b>{imp['passengers_warned_per_month_central'] / 1e6:.1f} million passengers, a month</b>, "
          f"based on {pax['central']} passengers per flight ({imp['passengers_warned_per_month_low'] / 1e6:.1f} million at {pax['low']}, "
          f"{imp['passengers_warned_per_month_high'] / 1e6:.1f} million at {pax['high']}). The cost is about {imp['false_alarms_per_month']:,.0f} false alarms a month."),
        p(f"The {pax['central']} is our own calculation from US Bureau of Transportation Statistics totals "
          f'(<link href="{src["url"]}" color="#1F5FBF"><u>{escape(src["title"])}</u></link>): {src["domestic_passengers_millions"]:,.1f} million domestic passengers / '
          f"({src['all_flights_thousands']:,.1f} - {src['international_flights_thousands']:,.1f}) thousand domestic flights = {imp['passengers_per_flight_calculated']:.1f}. "
          f"It covers all US airlines, not only the {d['airlines']} here. {pax['low']} and {pax['high']} are assumptions, and so is the tool keeping its "
          "November and December catch rate all year."),
        p("What someone should do", H2),
    ]
    for i, x in enumerate(actions(m), 1):
        out.append(KeepTogether([p(f"<b>{i}. {escape(x['action'])}.</b>", ParagraphStyle("act", parent=BODY, spaceAfter=2)),
                                 p(f"<b>Owner:</b> {escape(x['owner'])}. <b>Trigger:</b> {escape(x['trigger'][0].lower() + x['trigger'][1:])}. "
                                   f"<b>Success measure:</b> {escape(x['measure'])}.",
                                   ParagraphStyle("act2", parent=BODY, leftIndent=16, spaceAfter=9))]))
    out += [
        p("&ldquo;Now&rdquo; is the 2015 figure to beat. Targets should be agreed after a trial, because past records cannot show how far each action would move them."),
        p("Limits", H2),
        bullets(["One year, 2015. Airlines, schedules and networks have changed since.",
                 "The booking-time tool ranks risk; it is not a yes or no forecast, and most of its warnings are false alarms.",
                 "Causes are reported by the airlines, and only for late flights.",
                 "The patterns are links in the records, not proof that changing one thing would remove the delay."]),
        CondPageBreak(3 * inch),
        p("The dashboard", H2),
        p("The interactive dashboard shows these measures by airline, airport, route, month, weekday and time of day, with filters and a "
          "five-point story from problem to action."),
        links,
    ]
    if WEB_SCREENSHOT.exists():
        shot = Image(str(WEB_SCREENSHOT))
        shot.drawHeight = WIDTH * inch * shot.imageHeight / shot.imageWidth
        shot.drawWidth = WIDTH * inch
        out.append(shot)
    return out


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Arial", 12)
    canvas.setFillColor(colors.HexColor(INK_2))
    canvas.drawString(MARGIN, 0.5 * inch, "Flight delays and cancellations, 2015")
    canvas.drawRightString(A4[0] - MARGIN, 0.5 * inch, f"Page {doc.page}")
    canvas.restoreState()


def check(path) -> dict:
    """Measure the finished file: pages, fonts, smallest text, embedding and metadata."""
    with pymupdf.open(path) as pdf:
        spans = [s for page in pdf for b in page.get_text("dict")["blocks"] for line in b.get("lines", []) for s in line["spans"]
                 if s["text"].strip()]
        fonts = {f[3]: f[1] for page in pdf for f in page.get_fonts()}
        result = {"pages": len(pdf), "smallest_pt": round(min(s["size"] for s in spans), 2),
                  "fonts": sorted({s["font"] for s in spans}), "not_embedded": sorted(n for n, ext in fonts.items() if ext == "n/a"),
                  "metadata": pdf.metadata}
    used = [f for f in result["fonts"] if "Arial" not in f]
    problems = []
    if result["pages"] > MAX_PAGES:
        problems.append(f"{result['pages']} pages (limit {MAX_PAGES})")
    if result["smallest_pt"] < MIN_PT:
        problems.append(f"text at {result['smallest_pt']} pt")
    if used:
        problems.append(f"fonts other than Arial: {used}")
    if problems:
        raise SystemExit(f"[report] {'; '.join(problems)}")
    return result


def run() -> None:
    if not register_fonts():
        print("[report] Arial is not installed on this computer, so the PDF was not rebuilt; the saved one is kept.")
        return
    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=MARGIN - 6, rightMargin=MARGIN - 6, topMargin=0.75 * inch,
                            bottomMargin=0.9 * inch, title=TITLE, author="Flight Delays Analyst", subject="US domestic flights, 2015",
                            invariant=1, initialFontName="Arial", initialFontSize=12)
    doc.build(story(metrics.load()), onFirstPage=footer, onLaterPages=footer)
    r = check(OUT)
    print(f"[report] {OUT.name}: {r['pages']} pages, smallest text {r['smallest_pt']} pt, fonts {', '.join(r['fonts'])}, not embedded: "
          f"{r['not_embedded'] or 'none'}" + ("; LINK PENDING" if config.LINK_PENDING in (config.TABLEAU_URL, config.GITHUB_URL) else ""))


if __name__ == "__main__":
    run()
