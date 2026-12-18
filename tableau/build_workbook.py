"""Build the Tableau workbook (flight_delays_2015.twbx) from the extracts, in code.

Three dashboards and a story, laid out as in tableau/DESIGN.md. Every rate is a
ratio of sums computed by Tableau under the current filters. The few numbers
written as text (headline findings, model results) are read from
outputs/metrics.json and labelled "Full year 2015" or "Not affected by filters".

Run: python -m tableau.build_workbook   (after python -m src.tableau_extracts)
"""
import re
import zipfile
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from src import config, metrics

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
TWBX = HERE / "flight_delays_2015.twbx"
TWB_NAME = "flight_delays_2015.twb"

DS = "federated.flights2015"
DSM = "federated.model2015"
DSF = "federated.riskflights2015"
TOP_N = 10                             # bars in the route and flight lists
W, H = 1200, 800                       # dashboard size, px (DESIGN.md)
MARGIN, GAP, SIDE = 16, 12, 216
HEAD_H = 76                            # header band (title + subtitle)
KPI_Y, KPI_H = 92, 110                 # KPI tiles
FIND_Y, FIND_H = 212, 92               # findings text (Overview)
MAIN_Y = 212                           # main band start when there is no findings row

LATE = "#D9480F"
INK, INK2, GREY, GREY_LIGHT = "#222222", "#555555", "#8C8C8C", "#D0D0D0"
RAMP = ["#FFF4EC", "#F9C9A6", "#F08A4B", "#D9480F", "#8A2A04"]
CAUSES = [  # (field, caption, colour) in the order used everywhere
    ("late_aircraft_minutes", "Late aircraft", "#D9480F"),
    ("airline_minutes", "Airline", "#257DE0"),
    ("air_system_minutes", "Air system", "#00A887"),
    ("weather_minutes", "Weather", "#6A4CE2"),
    ("security_minutes", "Security", "#8C8C8C"),
]
FONT = "Tableau Book"
FONT_BOLD = "Tableau Semibold"


def a(value) -> str:
    """XML attribute value, quoted."""
    return quoteattr(str(value))


# ---------------------------------------------------------------- data sources
DIMENSIONS = [  # name, caption, datatype, type
    ("airline", "Airline code", "string", "nominal"),
    ("airline_name", "Airline", "string", "nominal"),
    ("origin", "Origin airport", "string", "nominal"),
    ("origin_city", "Origin city", "string", "nominal"),
    ("origin_state", "Origin state", "string", "nominal"),
    ("destination", "Destination airport", "string", "nominal"),
    ("destination_city", "Destination city", "string", "nominal"),
    ("month", "Month", "integer", "ordinal"),
    ("weekday", "Weekday", "integer", "ordinal"),
    ("dep_hour", "Scheduled departure hour", "integer", "ordinal"),
    ("time_block", "Time of day", "string", "nominal"),
]
MEASURES = [  # name, caption
    ("scheduled", "Scheduled flights"), ("cancelled", "Cancelled flights"), ("diverted", "Diverted flights"),
    ("measured", "Completed flights (not diverted)"), ("delayed", "Delayed flights (15+ min)"),
    ("delayed_minutes", "Minutes late (delayed flights)"),
    *[(f, f"{c} delay minutes") for f, c, _ in CAUSES],
    ("cancelled_airline", "Cancelled: airline"), ("cancelled_weather", "Cancelled: weather"),
    ("cancelled_air_system", "Cancelled: air system"), ("cancelled_security", "Cancelled: security"),
    ("after_late_prev", "Flights after a late previous leg"),
    ("after_late_prev_dep_late", "Late departures after a late previous leg"),
    ("after_ontime_prev", "Flights after an on-time previous leg"),
    ("after_ontime_prev_dep_late", "Late departures after an on-time previous leg"),
]


def calcs(m: dict) -> list:
    """Calculated fields: (name, caption, datatype, role, type, formula, format)."""
    k, p = m["analysis"]["routes"]["route_shrink_k"], m["analysis"]["kpis"]["delay_rate"] / 100
    total = " + ".join(f"SUM([{f}])" for f, _, _ in CAUSES)
    share = {f: f"SUM([{f}]) / ([Calc_CauseTotal])" for f, _, _ in CAUSES}
    largest = "\n".join(
        f"{'IF' if i == 0 else 'ELSEIF'} " + " AND ".join(f"[Calc_Share_{f}] >= [Calc_Share_{g}]" for g, _, _ in CAUSES if g != f)
        + f' THEN "{c}"'
        for i, (f, c, _) in enumerate(CAUSES)) + "\nEND"
    out = [
        ("Calc_DelayRate", "Delay Rate", "real", "measure", "quantitative",
         "SUM([delayed]) / SUM([measured])", "p0.0%"),
        ("Calc_DelayRateShown", "Delay Rate (100+ flights)", "real", "measure", "quantitative",
         "// hidden for groups with fewer than 100 completed flights in the selection\n"
         "IF SUM([measured]) >= 100 THEN SUM([delayed]) / SUM([measured]) END", "p0.0%"),
        ("Calc_DelayRateLabel", "Delay Rate (label)", "real", "measure", "quantitative",
         "IF SUM([measured]) >= 100 THEN SUM([delayed]) / SUM([measured]) END", "p0%"),
        ("Calc_CancelRate", "Cancellation Rate", "real", "measure", "quantitative",
         "SUM([cancelled]) / SUM([scheduled])", "p0.00%"),
        ("Calc_AvgDelay", "Average Delay of Delayed Flights", "real", "measure", "quantitative",
         "SUM([delayed_minutes]) / SUM([delayed])", 'n#,##0" min"'),
        ("Calc_CauseTotal", "All recorded delay minutes", "real", "measure", "quantitative", total, "n#,##0"),
        *[(f"Calc_Share_{f}", c, "real", "measure", "quantitative", share[f], "p0%") for f, c, _ in CAUSES],
        ("Calc_LargestCause", "Largest delay cause", "string", "measure", "nominal", largest, None),
        ("Calc_LargestShare", "Largest cause share", "real", "measure", "quantitative",
         "MAX(MAX(MAX([Calc_Share_late_aircraft_minutes], [Calc_Share_airline_minutes]), "
         "MAX([Calc_Share_air_system_minutes], [Calc_Share_weather_minutes])), [Calc_Share_security_minutes])", "p0%"),
        ("Calc_KnockLate", "After a late previous leg", "real", "measure", "quantitative",
         "SUM([after_late_prev_dep_late]) / SUM([after_late_prev])", "p0%"),
        ("Calc_KnockOnTime", "After an on-time previous leg", "real", "measure", "quantitative",
         "SUM([after_ontime_prev_dep_late]) / SUM([after_ontime_prev])", "p0%"),
        ("Calc_Route", "Route", "string", "dimension", "nominal", '[origin] + "-" + [destination]', None),
        ("Calc_OnMap", "Shown on map", "boolean", "dimension", "nominal",
         "// Guam and Saipan lie across the date line; leaving them off keeps the map on the US\n[origin_lon] < 0", None),
        ("Calc_RouteRate", "Route Delay Rate (adjusted for size)", "real", "measure", "quantitative",
         f"// small routes pulled toward the 2015 average (empirical Bayes, as in the report);\n"
         f"// k = {k:.4f} and average = {p:.6f} come from outputs/metrics.json\n"
         f"(SUM([delayed]) + {k:.4f} * {p:.6f}) / (SUM([measured]) + {k:.4f})", "p0.0%"),
        ("Calc_RouteRank", "Route rank", "integer", "measure", "quantitative",
         "// a table calculation, so it ranks whatever is left after the lists and any map click\n"
         "RANK_UNIQUE([Calc_RouteRate])", None),
    ]
    return out


TABLE_CALCS = {"Calc_RouteRank"}   # fields Tableau computes after all filters


def column_xml(name, caption, datatype, role, type_, formula=None, fmt=None, extra="") -> str:
    attrs = f"caption={a(caption)} datatype={a(datatype)}"
    if fmt:
        attrs += f" default-format={a(fmt)}"
    attrs += f" name={a('[' + name + ']')} role={a(role)} type={a(type_)}{extra}"
    if formula is None and name == "month":
        aliases = "".join(f"<alias key={a(str(i))} value={a(v)} />" for i, v in config.MONTHS.items())
        return f"<column {attrs}><aliases>{aliases}</aliases></column>"
    if formula is None and name == "weekday":
        aliases = "".join(f"<alias key={a(str(i))} value={a(v)} />" for i, v in config.WEEKDAYS.items())
        return f"<column {attrs}><aliases>{aliases}</aliases></column>"
    if formula is None and name == "airline_name":   # the gap after June is explained in the chart subtitle
        return f"<column {attrs}><aliases><alias key='&quot;US Airways (Jan-Jun)&quot;' value='US Airways' /></aliases></column>"
    if formula is None:
        return f"<column {attrs} />"
    inner = "<table-calc ordering-type='Columns' />" if name in TABLE_CALCS else ""
    return f"<column {attrs}><calculation class='tableau' formula={a(formula)}>{inner}</calculation></column>"


def main_columns(m) -> str:
    out = [column_xml(n, c, d, "dimension", t) for n, c, d, t in DIMENSIONS]
    out += [column_xml("origin_lat", "Origin latitude", "real", "measure", "quantitative",
                       extra=" semantic-role='[Geographical].[Latitude]'"),
            column_xml("origin_lon", "Origin longitude", "real", "measure", "quantitative",
                       extra=" semantic-role='[Geographical].[Longitude]'")]
    out += [column_xml(n, c, "integer", "measure", "quantitative") for n, c in MEASURES]
    out += [column_xml(n, c, d, r, t, f, fmt) for n, c, d, r, t, f, fmt in calcs(m)]
    return "\n".join(out)


def datasource(name, caption, hyper, table, columns, style="") -> str:
    conn = name.replace("federated.", "hyper.")
    return f"""<datasource caption={a(caption)} inline='true' name={a(name)} version='18.1'>
  <connection class='federated'>
    <named-connections>
      <named-connection caption={a(hyper)} name={a(conn)}>
        <connection authentication='auth-none' author-locale='en_US' class='hyper' dbname={a('Data/' + hyper)} default-settings='yes' schema='Extract' sslmode='' tablename={a(table)} username='tableau' />
      </named-connection>
    </named-connections>
    <relation connection={a(conn)} name={a(table)} table={a(f'[Extract].[{table}]')} type='table' />
  </connection>
  <aliases enabled='yes' />
  <column datatype='string' name='[:Measure Names]' role='dimension' type='nominal' />
  {columns}
  {style}
</datasource>"""


def main_style() -> str:
    cause_map = "".join(f"<map to={a(col)}><bucket>{escape(chr(34) + f'[{DS}].[usr:Calc_Share_{f}:qk]' + chr(34))}</bucket></map>"
                        for f, _, col in CAUSES)
    knock_map = (f"<map to={a(LATE)}><bucket>{escape(chr(34) + f'[{DS}].[usr:Calc_KnockLate:qk]' + chr(34))}</bucket></map>"
                 f"<map to={a(GREY_LIGHT)}><bucket>{escape(chr(34) + f'[{DS}].[usr:Calc_KnockOnTime:qk]' + chr(34))}</bucket></map>")
    return f"""<style><style-rule element='mark'>
  <encoding attr='color' field='[:Measure Names]' type='palette'>{cause_map}{knock_map}</encoding>
</style-rule></style>"""


MODEL_COLUMNS = "\n".join([
    column_xml("level", "Warning level (full)", "string", "dimension", "nominal"),
    column_xml("Calc_LevelShort", "Warning level", "string", "dimension", "nominal",
               'TRIM(REPLACE([level], "(set on Sep-Oct)", ""))'),
    column_xml("threshold", "Risk threshold", "real", "measure", "quantitative", fmt="p0.0%"),
    column_xml("flagged_share_pct", "Share of flights warned about (%)", "real", "measure", "quantitative"),
    column_xml("flagged", "Flights warned about", "integer", "measure", "quantitative"),
    column_xml("caught_pct", "Tool", "real", "measure", "quantitative", fmt="n0"),
    column_xml("precision_pct", "Warnings that were right (%)", "real", "measure", "quantitative"),
    column_xml("false_alarm_pct", "False alarms per 100 warnings", "real", "measure", "quantitative"),
    column_xml("rule_airline_hour_caught_pct", "Simple rule", "real", "measure", "quantitative", fmt="n0"),
    column_xml("rule_airline_hour_precision_pct", "Simple rule: warnings right (%)", "real", "measure", "quantitative"),
])


FLIGHT_COLUMNS = "\n".join([
    column_xml("flight_rank", "Risk rank", "integer", "measure", "quantitative"),
    column_xml("flight", "Flight", "string", "dimension", "nominal"),
    column_xml("departs", "Scheduled departure", "string", "dimension", "nominal"),
    column_xml("flights", "Flights in Nov-Dec 2015", "integer", "measure", "quantitative"),
    column_xml("mean_risk_pct", "Risk", "real", "measure", "quantitative", fmt='n#,##0"%"'),
    column_xml("actual_delay_rate_pct", "Late", "real", "measure", "quantitative", fmt='n#,##0"%"'),
    column_xml("band", "Risk band", "string", "dimension", "nominal"),
])


def model_style() -> str:
    mp = (f"<map to={a(LATE)}><bucket>{escape(chr(34) + f'[{DSM}].[sum:caught_pct:qk]' + chr(34))}</bucket></map>"
          f"<map to={a(GREY_LIGHT)}><bucket>{escape(chr(34) + f'[{DSM}].[sum:rule_airline_hour_caught_pct:qk]' + chr(34))}</bucket></map>")
    return f"<style><style-rule element='mark'><encoding attr='color' field='[:Measure Names]' type='palette'>{mp}</encoding></style-rule></style>"


# ---------------------------------------------------------------- worksheets
FILTERS = [  # field, column instance, filter-group (shared by every sheet on the main source)
    ("airline_name", "none:airline_name:nk", 1),
    ("origin", "none:origin:nk", 2),
    ("destination", "none:destination:nk", 3),
    ("month", "none:month:ok", 4),
    ("weekday", "none:weekday:ok", 5),
    ("time_block", "none:time_block:nk", 6),
]
TIME_BLOCK_ORDER = [label for _, _, label in config.TIME_BLOCKS]


def inst(ds, ci) -> str:
    return f"[{ds}].[{ci}]"


def instance_xml(ci: str) -> str:
    """<column-instance> for names like 'sum:delayed:qk' or 'usr:Calc_DelayRate:qk'."""
    deriv, col, kind = ci.split(":")
    derivation = {"none": "None", "sum": "Sum", "avg": "Avg", "usr": "User", "min": "Min", "max": "Max"}[deriv]
    type_ = {"nk": "nominal", "ok": "ordinal", "qk": "quantitative"}[kind]
    head = f"<column-instance column={a('[' + col + ']')} derivation={a(derivation)} name={a('[' + ci + ']')} pivot='key' type={a(type_)}"
    return head + ("><table-calc ordering-type='Columns' /></column-instance>" if col in TABLE_CALCS else " />")


def title_xml(title, subtitle=None) -> str:
    runs = f"<run bold='true' fontcolor={a(INK)} fontname={a(FONT_BOLD)} fontsize='12'>{escape(title)}</run>"
    if subtitle:
        runs += f"<run>Æ&#10;</run><run fontcolor={a(INK2)} fontname={a(FONT)} fontsize='10'>{escape(subtitle)}</run>"
    return f"<layout-options><title><formatted-text>{runs}</formatted-text></title></layout-options>"


def tooltip_xml(lines) -> str:
    """lines: list of (text, bold); text may contain <[ds].[field]> references."""
    runs = []
    for i, (text, bold) in enumerate(lines):
        if i:
            runs.append("<run>Æ&#10;</run>")
        b = " bold='true'" if bold else ""
        runs.append(f"<run{b} fontcolor={a(INK if bold else INK2)} fontname={a(FONT_BOLD if bold else FONT)} fontsize='10'>"
                    f"<![CDATA[{text}]]></run>")
    return f"<customized-tooltip><formatted-text>{''.join(runs)}</formatted-text></customized-tooltip>"


TEST_FILTERS: dict = {}   # field -> values; set only by build(filters=...) for the filter checks


def shared_filters_xml() -> str:
    out = []
    for field, ci, group in FILTERS:
        level = a("[" + ci + "]")
        values = TEST_FILTERS.get(field)
        if values is None:
            gf = f"<groupfilter function='level-members' level={level} user:ui-enumeration='all' user:ui-marker='enumerate' />"
        else:
            ui = "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'"
            member = [a(f'"{v}"' if isinstance(v, str) else str(v)) for v in values]
            if len(member) == 1:
                gf = f"<groupfilter function='member' level={level} member={member[0]} {ui} />"
            else:
                gf = (f"<groupfilter function='union' {ui}>"
                      + "".join(f"<groupfilter function='member' level={level} member={v} />" for v in member)
                      + "</groupfilter>")
        out.append(f"<filter class='categorical' column={a(inst(DS, ci))} context='true' filter-group={a(group)}>{gf}</filter>")
    return "\n".join(out)


# ---------------------------------------------------------------- click to filter
CLICKS = [  # dashboard, sheet that is clicked, field it filters
    ("Overview", "Delay map", "origin"),
    ("Airlines and causes", "Airline by month", "airline_name"),
    ("Airlines and causes", "Causes by airline", "airline_name"),
]
NOT_FILTERED = ["High-risk flights", "Model warning levels"]   # the Story-only sheets are never on a clicked dashboard


def action_name(i) -> str:
    return f"[Action{i}_{i:032X}]"


def click_column(i, field) -> str:
    return f"[{DS}].[Action ({field}) {i}]"


def click_groups_xml() -> str:
    """One hidden group per click action, the form Tableau itself writes for filter actions."""
    return "".join(f"<group caption={a(f'Action ({f}) {i}')} hidden='true' name={a(f'[Action ({f}) {i}]')} "
                   f"name-style='unqualified' user:auto-column='sheet_link'><groupfilter function='crossjoin'>"
                   f"<groupfilter function='level-members' level={a(f'[{f}]')} /></groupfilter></group>"
                   for i, (_, _, f) in enumerate(CLICKS, 1))


def click_filter_xml(i, field) -> str:
    """Declared in advance as a context filter, so Top-N lists are ranked within the clicked mark."""
    return (f"<filter class='categorical' column={a(click_column(i, field))} context='true'>"
            f"<groupfilter function='level-members' level={a(f'[{field}]')} user:ui-action-filter={a(action_name(i))} "
            f"user:ui-enumeration='all' user:ui-marker='enumerate' /></filter>")


def actions_xml() -> str:
    """Filter actions: click a mark to filter the rest of the dashboard, click it again to clear."""
    out = []
    for i, (dash, sheet, field) in enumerate(CLICKS, 1):
        name = f"Click {sheet}"
        expr = (f"tsl:{quote(dash)}?{quote(f'[{DS}].[{field}]')}~s0=<[{field}]~na>")
        out.append(f"""<action caption={a(name)} name={a(action_name(i))}>
      <activation auto-clear='true' type='on-select' />
      <source dashboard={a(dash)} type='sheet' worksheet={a(sheet)} />
      <link caption={a(name)} delimiter=',' escape='\\' expression={a(expr)} include-null='true' multi-select='true' url-escape='true' />
      <command command='tsc:tsl-filter'>
        <param name='exclude' value={a(','.join([sheet] + NOT_FILTERED))} />
        <param name='target' value={a(dash)} />
      </command>
    </action>""")
    return "<actions>" + "\n".join(out) + "</actions>"


def worksheet(name, title, subtitle, rows, cols, mark, encodings, instances, ds=DS, extra_filters="",
              sorts="", slices=None, mark_style="", table_style="", tooltip=None, label=None, pane_extra="",
              shared=True, is_map=False, title_runs=None, clicks=()) -> str:
    """One worksheet. rows/cols: shelf expressions; encodings: list of (kind, instance);
    clicks: sheets whose clicks filter this one."""
    deps_cols = {DS: MAIN_COLUMNS, DSM: MODEL_COLUMNS, DSF: FLIGHT_COLUMNS}[ds]
    shared_ci = [ci for _, ci, _ in FILTERS] if shared else []
    all_inst = sorted(set(instances) | set(shared_ci) | {e[1] for e in encodings if not e[1].startswith("[")})
    inst_xml = "\n".join(instance_xml(ci) for ci in all_inst if not ci.startswith(":"))
    enc = "\n".join(f"<{k} column={a(inst(ds, ci) if not ci.startswith('[') else ci)} />" for k, ci in encodings)
    shown_rate = "usr:Calc_DelayRateShown:qk"
    slices = list(slices or [])
    if ("color", shown_rate) in encodings:   # leave out cells with under 100 flights; a blank would be drawn as "low delay"
        extra_filters += f"<filter class='quantitative' column={a(inst(DS, shown_rate))} included-values='non-null' />"
        slices.append(inst(DS, shown_rate))
    click_fields = [(i, f) for i, (_, sheet, f) in enumerate(CLICKS, 1) if sheet in clicks]
    extra_filters += "".join(click_filter_xml(i, f) for i, f in click_fields)
    slice_cols = slices + [inst(DS, ci) for ci in shared_ci] + [click_column(i, f) for i, f in click_fields]
    slices_xml = "".join(f"<column>{escape(c)}</column>" for c in slice_cols)
    label_xml = ""
    if label:
        label_xml = f"<customized-label><formatted-text>{label}</formatted-text></customized-label>"
    head = (f"<layout-options><title><formatted-text>{title_runs}</formatted-text></title></layout-options>"
            if title_runs else title_xml(title, subtitle))
    return f"""<worksheet name={a(name)}>
  {head}
  <table>
    <view>
      <datasources><datasource name={a(ds)} /></datasources>
      {"<mapsources><mapsource name='Tableau' /></mapsources>" if is_map else ''}
      <datasource-dependencies datasource={a(ds)}>
        {deps_cols}
        {inst_xml}
      </datasource-dependencies>
      {shared_filters_xml() if shared else ''}
      {extra_filters}
      {sorts}
      {f'<slices>{slices_xml}</slices>' if slices_xml else ''}
      <aggregation value='true' />
    </view>
    <style>
      <style-rule element='worksheet'>
        <format attr='font-family' value={a(FONT)} />
        <format attr='font-size' value='10' />
        <format attr='color' value={a(INK2)} />
        <format attr='display-field-labels' scope='rows' value='false' />
        <format attr='display-field-labels' scope='cols' value='false' />
      </style-rule>
      <style-rule element='gridline'><format attr='line-visibility' value='off' /></style-rule>
      <style-rule element='zeroline'><format attr='line-visibility' value='off' /></style-rule>
      <style-rule element='table-div'><format attr='line-visibility' scope='rows' value='off' /><format attr='line-visibility' scope='cols' value='off' /></style-rule>
      <style-rule element='header'><format attr='band-size' scope='rows' value='0' /><format attr='band-size' scope='cols' value='0' /></style-rule>
      <style-rule element='pane'><format attr='band-size' scope='rows' value='0' /><format attr='band-size' scope='cols' value='0' /></style-rule>
      {table_style}
      <style-rule element='mark'>{''.join(re.findall(r"<encoding .*?</encoding>", mark_style))}</style-rule>
    </style>
    <panes>
      <pane selection-relaxation-option='selection-relaxation-allow'>
        <view><breakdown value='auto' /></view>
        <mark class={a(mark)} />
        <encodings>{enc}</encodings>
        {pane_extra}
        {tooltip or ''}
        {label_xml}
        <style><style-rule element='mark'>{re.sub(r"<encoding .*?</encoding>", "", mark_style)}</style-rule></style>
      </pane>
    </panes>
    <rows>{escape(rows)}</rows>
    <cols>{escape(cols)}</cols>
  </table>
</worksheet>"""


def ramp_encoding(ci, ds=DS) -> str:
    colours = "".join(f"<color>{c}</color>" for c in RAMP)
    return (f"<encoding attr='color' field={a(inst(ds, ci))} type='custom-interpolated'>"
            f"<color-palette custom='true' name='Delay rate (light to dark)' type='ordered-sequential'>{colours}</color-palette></encoding>")


def palette(ds, pairs) -> str:
    """Fixed colours for Measure Names members: pairs of (column instance, colour)."""
    maps = "".join(f"<map to={a(col)}><bucket>{escape(chr(34) + inst(ds, ci) + chr(34))}</bucket></map>" for ci, col in pairs)
    return f"<encoding attr='color' field={a(f'[{ds}].[:Measure Names]')} type='palette'>{maps}</encoding>"


def header_width(ci, px_width, ds=DS) -> str:
    return f"<style-rule element='header'><format attr='width' field={a(inst(ds, ci))} value={a(px_width)} /></style-rule>"


AIRLINE_W = 166   # px, fits the longest name (Atlantic Southeast) at 9 pt on a 150% display


def header_font(ci, size=9, ds=DS) -> str:
    return f"<style-rule element='header'><format attr='font-size' field={a(inst(ds, ci))} value={a(size)} /></style-rule>"


def map_extent(lat, lon) -> str:
    """Open the map on the 48 contiguous states (web-mercator metres); readers can still zoom and pan."""
    def axis(field, lo, hi, scope):
        return (f"<encoding attr='space' class='0' field={a(field)} field-type='quantitative' max={a(hi)} min={a(lo)} "
                f"projection='EPSG:3857' range-type='fixed' scope={a(scope)} type='space' />")
    return ("<style-rule element='axis'>" + axis(lat, 2700000, 6450000, "rows")
            + axis(lon, -14050000, -7350000, "cols") + "</style-rule>")


def hide_axis(ds, field) -> str:
    return f"<style-rule element='axis'><format attr='display' class='0' field={a(field)} scope='cols' value='false' /></style-rule>"


def pct_axis(ds, title) -> str:
    mv = f"[{ds}].[Multiple Values]"
    return (f"<style-rule element='axis'><format attr='title' class='0' field={a(mv)} scope='cols' value={a(title)} />"
            f"<format attr='text-format' field={a(mv)} value='p0%' /></style-rule>")


def mark_format(**kw) -> str:
    return "".join(f"<format attr={a(k.replace('_', '-'))} value={a(v)} />" for k, v in kw.items())


KPI_SETS = ["Overview", "Airlines and causes", "When delays build"]


def kpi_name(kpi, dash) -> str:
    return f"KPI {kpi} - {dash}"


def kpi_sheet(name, title, tip, ci, size=22, extra_ci=None, extra_text="", clicks=()) -> str:
    """KPI tile: caption and value sit in the sheet title (which wraps to the tile); the mark is hidden."""
    runs = (f"<run fontcolor={a(INK)} fontname={a(FONT_BOLD)} fontsize='11'>{escape(title)}</run><run>Æ&#10;</run>"
            f"<run fontcolor={a(LATE if 'Delay Rate' in title else INK)} fontname={a(FONT_BOLD)} fontsize={a(size)}>"
            f"&lt;{escape(inst(DS, ci))}&gt;</run>")
    enc, used = [("text", ci)], [ci]
    if extra_ci:
        runs += (f"<run>Æ&#10;</run><run fontcolor={a(INK2)} fontname={a(FONT)} fontsize='9'>"
                 f"&lt;{escape(inst(DS, extra_ci))}&gt;{escape(extra_text)}</run>")
        enc.append(("lod", extra_ci))
        used.append(extra_ci)
    return worksheet(name, title, None, "", "", "Text", enc, used, title_runs=runs, clicks=clicks,
                     mark_style=mark_format(mark_labels_show="false", mark_transparency="0"),
                     tooltip=tooltip_xml([(tip, False), ("Updates with the filters", False)]))


def build_worksheets(m) -> list:
    average = f"Average of all 2015 flights: {m['analysis']['kpis']['delay_rate']:.1f}%"
    dr = "usr:Calc_DelayRate:qk"
    shown = "usr:Calc_DelayRateShown:qk"
    sheets = []
    for dash in KPI_SETS:   # one set per dashboard, so a click on one never changes the tiles of another
        ck = [sheet for d, sheet, _ in CLICKS if d == dash]
        sheets += [
            kpi_sheet(kpi_name("Delay Rate", dash), "Delay Rate", "Flights 15+ min late / completed, non-diverted flights",
                      dr, clicks=ck),
            kpi_sheet(kpi_name("Cancellation Rate", dash), "Cancellation Rate", "Cancelled / scheduled flights",
                      "usr:Calc_CancelRate:qk", clicks=ck),
            kpi_sheet(kpi_name("Average Delay", dash), "Avg minutes late",
                      "Average Delay of Delayed Flights: minutes late / delayed flights", "usr:Calc_AvgDelay:qk", clicks=ck),
            kpi_sheet(kpi_name("Largest Cause", dash), "Largest delay cause", "Share of all recorded delay minutes",
                      "usr:Calc_LargestCause:nk", size=15, extra_ci="usr:Calc_LargestShare:qk",
                      extra_text=" of delay minutes", clicks=ck),
        ]

    # map: departing airports, size = flights, colour = delay rate
    sheets.append(worksheet(
        "Delay map", "Delay Rate by airport",
        "Darker = later, bigger = busier. Zoom out for Alaska and Hawaii; Guam, Saipan left out.",
        inst(DS, "avg:origin_lat:qk"), inst(DS, "avg:origin_lon:qk"), "Circle",
        [("color", shown), ("size", "sum:scheduled:qk"), ("lod", "none:origin:nk"), ("lod", "none:origin_city:nk"),
         ("tooltip", "sum:measured:qk")],
        ["avg:origin_lat:qk", "avg:origin_lon:qk", shown, "sum:scheduled:qk", "none:origin:nk", "none:origin_city:nk",
         "sum:measured:qk", "none:Calc_OnMap:nk"],
        mark_style=ramp_encoding(shown) + mark_format(mark_transparency="230", has_stroke="true", stroke_color="#FFFFFF"),
        is_map=True, table_style=map_extent(inst(DS, "avg:origin_lat:qk"), inst(DS, "avg:origin_lon:qk")),
        extra_filters=(f"<filter class='categorical' column={a(inst(DS, 'none:Calc_OnMap:nk'))}>"
                       f"<groupfilter function='member' level='[none:Calc_OnMap:nk]' member='true' "
                       f"user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate' /></filter>"),
        tooltip=tooltip_xml([(f"<[{DS}].[none:origin:nk]> <[{DS}].[none:origin_city:nk]>", True),
                             (f"Delay Rate: <[{DS}].[{shown}]>", False),
                             (f"Completed flights: <[{DS}].[sum:measured:qk]>", False), (average, False)])))

    # high-risk routes: top 10 by size-adjusted rate among routes with about one flight a day in the selection
    route, rr, rank = "none:Calc_Route:nk", "usr:Calc_RouteRate:qk", "usr:Calc_RouteRank:qk"
    cond = ("SUM([scheduled]) >= 365 * MIN({FIXED : COUNTD([month])}) / 12 * MIN({FIXED : COUNTD([weekday])}) / 7")
    top = (f"<filter class='categorical' column={a(inst(DS, route))}>"
           f"<groupfilter expression={a(cond)} function='filter' user:ui-marker='filter'>"
           f"<groupfilter function='level-members' level={a('[' + route + ']')} user:ui-enumeration='all' user:ui-marker='enumerate' />"
           f"</groupfilter></filter>"
           f"<filter class='quantitative' column={a(inst(DS, rank))} included-values='in-range'><min>1</min><max>{TOP_N}</max></filter>")
    sheets += [worksheet(
        sheet_name, "Highest-risk routes",
        f"Top {TOP_N} by Delay Rate, adjusted for route size; about a flight a day or more",
        inst(DS, route), inst(DS, rr), "Bar",
        [("text", rr), ("tooltip", "sum:measured:qk"), ("tooltip", dr)],
        [route, rr, rank, "sum:measured:qk", dr], extra_filters=top, slices=[inst(DS, rank)], shared=follows, clicks=["Delay map"] if follows else (),
        sorts=f"<sort class='computed' column={a(inst(DS, route))} direction='DESC' using={a(inst(DS, rr))} />",
        mark_style=mark_format(mark_labels_show="true", mark_color=LATE),
        tooltip=tooltip_xml([(f"Route <[{DS}].[{route}]>", True),
                             (f"Delay Rate: <[{DS}].[{dr}]> (adjusted for size: <[{DS}].[{rr}]>)", False),
                             (f"Completed flights: <[{DS}].[sum:measured:qk]>", False), (average, False)]),
        table_style="<style-rule element='axis'><format attr='display' class='0' field="
                    + a(inst(DS, rr)) + " scope='cols' value='false' /></style-rule>")
        for sheet_name, follows in [("High-risk routes", True), ("Routes to act on", False)]]   # the Story copy never filters

    # high-risk flights: the tool's top recurring Nov-Dec flights (separate source, never filtered)
    fl, risk, act = "none:flight:nk", "sum:mean_risk_pct:qk", "sum:actual_delay_rate_pct:qk"
    f_top = (f"<filter class='categorical' column={a(inst(DSF, fl))}>"
             f"<groupfilter count='{TOP_N}' end='top' function='end' units='records' user:ui-marker='end' user:ui-top-by-field='true'>"
             f"<groupfilter direction='DESC' expression='SUM([mean_risk_pct])' function='order' user:ui-marker='order'>"
             f"<groupfilter function='level-members' level='[{fl}]' user:ui-enumeration='all' user:ui-marker='enumerate' />"
             f"</groupfilter></groupfilter></filter>")
    f_ci = [risk, act]
    f_members = "".join(f"<groupfilter function='member' level='[:Measure Names]' member={a(chr(34) + inst(DSF, ci) + chr(34))} />"
                        for ci in f_ci)
    f_names = (f"<filter class='categorical' column={a(f'[{DSF}].[:Measure Names]')}>"
               f"<groupfilter function='union' user:op='manual'>{f_members}</groupfilter></filter>")
    sheets.append(worksheet(
        "High-risk flights", "Highest-risk flights",
        "Risk = tool's forecast, Late = what happened. Nov-Dec 2015, not filtered",
        inst(DSF, fl), f"[{DSF}].[:Measure Names]", "Text",
        [("text", f"[{DSF}].[Multiple Values]"), ("lod", "none:departs:nk")],
        [fl, risk, act, "none:departs:nk"], ds=DSF, extra_filters=f_names + f_top, shared=False,
        slices=[f"[{DSF}].[:Measure Names]"],
        sorts=f"<sort class='computed' column={a(inst(DSF, fl))} direction='DESC' using={a(inst(DSF, risk))} />",
        mark_style=mark_format(mark_labels_show="true"),
        table_style=header_width(fl, 186, DSF) + header_font(fl, ds=DSF),
        tooltip=tooltip_xml([(f"<[{DSF}].[{fl}]>, departs <[{DSF}].[none:departs:nk]>", True),
                             (f"<[{DSF}].[:Measure Names]>: <[{DSF}].[Multiple Values]>", False)])))

    # airline x month heatmap
    sheets.append(worksheet(
        "Airline by month", "Delay Rate by airline and month",
        "Darker = more late flights. US Airways reported only January to June.",
        inst(DS, "none:airline_name:nk"), inst(DS, "none:month:ok"), "Square", clicks=["Causes by airline"],
        encodings=[("color", shown), ("tooltip", "sum:measured:qk")],
        instances=["none:airline_name:nk", "none:month:ok", shown, dr, "sum:measured:qk", "usr:Calc_DelayRateLabel:qk"],
        table_style=header_width("none:airline_name:nk", AIRLINE_W) + header_font("none:airline_name:nk") + header_font("none:month:ok", 8),
        sorts=f"<sort class='computed' column={a(inst(DS, 'none:airline_name:nk'))} direction='DESC' using={a(inst(DS, dr))} />",
        mark_style=ramp_encoding(shown) + mark_format(mark_labels_show="false"),
        tooltip=tooltip_xml([(f"<[{DS}].[none:airline_name:nk]>, <[{DS}].[none:month:ok]>", True),
                             (f"Delay Rate: <[{DS}].[{shown}]>", False),
                             (f"Completed flights: <[{DS}].[sum:measured:qk]>", False), (average, False)])))

    # cause share by airline (Measure Names)
    share_ci = [f"usr:Calc_Share_{f}:qk" for f, _, _ in CAUSES]
    members = "".join(f"<groupfilter function='member' level='[:Measure Names]' member={a(chr(34) + inst(DS, ci) + chr(34))} />"
                      for ci in share_ci)
    mn_filter = (f"<filter class='categorical' column={a(f'[{DS}].[:Measure Names]')}>"
                 f"<groupfilter function='union' user:op='manual'>{members}</groupfilter></filter>")
    mn_sort = (f"<sort class='manual' column={a(f'[{DS}].[:Measure Names]')} direction='ASC'><dictionary>"
               + "".join(f"<bucket>{escape(chr(34) + inst(DS, ci) + chr(34))}</bucket>" for ci in reversed(share_ci))
               + "</dictionary></sort>")
    sheets.append(worksheet(
        "Causes by airline", "Why flights were late",
        "Each bar = 100% of the airline's recorded delay minutes",
        inst(DS, "none:airline_name:nk"), f"[{DS}].[Multiple Values]", "Bar", clicks=["Airline by month"],
        encodings=[("color", f"[{DS}].[:Measure Names]")], instances=["none:airline_name:nk", dr, *share_ci],
        extra_filters=mn_filter,
        sorts=mn_sort + f"<sort class='computed' column={a(inst(DS, 'none:airline_name:nk'))} direction='DESC' using={a(inst(DS, dr))} />",
        slices=[f"[{DS}].[:Measure Names]"],
        mark_style=palette(DS, [(ci, col) for ci, (_, _, col) in zip(share_ci, CAUSES)]),
        table_style=hide_axis(DS, f"[{DS}].[Multiple Values]") + header_width("none:airline_name:nk", AIRLINE_W)
                    + header_font("none:airline_name:nk"),
        tooltip=tooltip_xml([(f"<[{DS}].[none:airline_name:nk]>", True),
                             (f"<[{DS}].[:Measure Names]>: <[{DS}].[Multiple Values]> of delay minutes", False)])))

    # weekday x hour heatmap
    sheets.append(worksheet(
        "Weekday by hour", "Delay Rate by hour and weekday",
        "Scheduled departure hour, local time. Darker = more late flights. Under 100 flights: left out",
        inst(DS, "none:weekday:ok"), inst(DS, "none:dep_hour:ok"), "Square",
        [("color", shown), ("tooltip", "sum:measured:qk")],
        ["none:weekday:ok", "none:dep_hour:ok", shown, "sum:measured:qk"],
        table_style=header_width("none:weekday:ok", 118),
        mark_style=ramp_encoding(shown),
        tooltip=tooltip_xml([(f"<[{DS}].[none:weekday:ok]>, <[{DS}].[none:dep_hour:ok]>:00", True),
                             (f"Delay Rate: <[{DS}].[{shown}]>", False),
                             (f"Completed flights: <[{DS}].[sum:measured:qk]>", False), (average, False)])))

    # knock-on: two bars, follow the filters
    k_ci = ["usr:Calc_KnockLate:qk", "usr:Calc_KnockOnTime:qk"]
    k_members = "".join(f"<groupfilter function='member' level='[:Measure Names]' member={a(chr(34) + inst(DS, ci) + chr(34))} />"
                        for ci in k_ci)
    k_filter = (f"<filter class='categorical' column={a(f'[{DS}].[:Measure Names]')}>"
                f"<groupfilter function='union' user:op='manual'>{k_members}</groupfilter></filter>")
    sheets.append(worksheet(
        "Knock-on", "Late inbound aircraft, late departure",
        "Departures 15+ min late, by how the same aircraft's previous flight left",
        f"[{DS}].[:Measure Names]", f"[{DS}].[Multiple Values]", "Bar",
        [("color", f"[{DS}].[:Measure Names]"), ("text", f"[{DS}].[Multiple Values]")],
        k_ci, extra_filters=k_filter,
        slices=[f"[{DS}].[:Measure Names]"],
        mark_style=palette(DS, [(k_ci[0], LATE), (k_ci[1], GREY_LIGHT)]) + mark_format(mark_labels_show="true"),
        table_style=hide_axis(DS, f"[{DS}].[Multiple Values]")
                    + f"<style-rule element='header'><format attr='width' field={a(f'[{DS}].[:Measure Names]')} value='190' /></style-rule>",
        tooltip=tooltip_xml([(f"<[{DS}].[:Measure Names]>", True),
                             (f"<[{DS}].[Multiple Values]> of departures left 15+ min late", False)])))

    # model results (separate source, never filtered)
    mm_ci = ["sum:caught_pct:qk", "sum:rule_airline_hour_caught_pct:qk"]
    mm_members = "".join(f"<groupfilter function='member' level='[:Measure Names]' member={a(chr(34) + inst(DSM, ci) + chr(34))} />"
                         for ci in mm_ci)
    mm_filter = (f"<filter class='categorical' column={a(f'[{DSM}].[:Measure Names]')}>"
                 f"<groupfilter function='union' user:op='manual'>{mm_members}</groupfilter></filter>"
                 f"<filter class='categorical' column={a(inst(DSM, 'none:level:nk'))}>"
                 f"<groupfilter function='except' user:ui-domain='database' user:ui-enumeration='exclusive' user:ui-marker='enumerate'>"
                 f"<groupfilter function='level-members' level='[none:level:nk]' />"
                 f"<groupfilter function='member' level='[none:level:nk]' member={a(chr(34) + _chosen_level() + chr(34))} />"
                 f"</groupfilter></filter>")
    mm = m["model"]
    sheets.append(worksheet(
        "Model warning levels", "Tool vs simple rule (not filtered)",
        "Delayed flights caught per 100, Nov-Dec 2015. Orange = tool, grey = rule",
        inst(DSM, "none:Calc_LevelShort:nk"), f"[{DSM}].[Multiple Values]", "Circle",
        [("color", f"[{DSM}].[:Measure Names]")],
        ["none:level:nk", "none:Calc_LevelShort:nk", "sum:flagged_share_pct:qk", *mm_ci], ds=DSM, extra_filters=mm_filter, shared=False,
        slices=[f"[{DSM}].[:Measure Names]"],
        mark_style=palette(DSM, [(mm_ci[0], LATE), (mm_ci[1], GREY)]) + mark_format(mark_labels_show="false"),
        table_style=(f"<style-rule element='axis'><format attr='title' class='0' field={a(f'[{DSM}].[Multiple Values]')} "
                     f"scope='cols' value='Delayed flights caught per 100' /></style-rule>"),
        sorts=(f"<sort class='computed' column={a(inst(DSM, 'none:Calc_LevelShort:nk'))} direction='ASC' "
               f"using={a(inst(DSM, 'sum:flagged_share_pct:qk'))} />"),
        tooltip=tooltip_xml([(f"<[{DSM}].[none:Calc_LevelShort:nk]>", True),
                             (f"<[{DSM}].[:Measure Names]>: <[{DSM}].[Multiple Values]> of every 100 delayed flights", False)])))
    # the Story version: the same numbers as labelled bars, with room for both names
    names = f"[{DSM}].[:Measure Names]"
    sheets.append(worksheet(
        "Tool vs rule bars", "Delayed flights caught, of every 100",
        "By how many flights are warned about: the riskiest 5% to 30%, set on Sep-Oct and tested on Nov-Dec 2015",
        f"({inst(DSM, 'none:Calc_LevelShort:nk')} / {names})", f"[{DSM}].[Multiple Values]", "Bar",
        [("color", names), ("text", f"[{DSM}].[Multiple Values]")],
        ["none:level:nk", "none:Calc_LevelShort:nk", "sum:flagged_share_pct:qk", *mm_ci], ds=DSM, extra_filters=mm_filter, shared=False,
        slices=[names],
        mark_style=palette(DSM, [(mm_ci[0], LATE), (mm_ci[1], GREY_LIGHT)]) + mark_format(mark_labels_show="true"),
        table_style=hide_axis(DSM, f"[{DSM}].[Multiple Values]"),
        sorts=(f"<sort class='computed' column={a(inst(DSM, 'none:Calc_LevelShort:nk'))} direction='ASC' "
               f"using={a(inst(DSM, 'sum:flagged_share_pct:qk'))} />"),
        tooltip=tooltip_xml([(f"<[{DSM}].[none:Calc_LevelShort:nk]>", True),
                             (f"<{names}>: <[{DSM}].[Multiple Values]> of every 100 delayed flights", False)])))
    return sheets


def _chosen_level() -> str:
    import pandas as pd
    lv = pd.read_csv(DATA / "model_results.csv")
    return lv.level[lv.level.str.startswith("Chosen")].iloc[0]


# ---------------------------------------------------------------- dashboards
_zone_id = [100]


def zid() -> int:
    _zone_id[0] += 1
    return _zone_id[0]


def px(x, y, w, h, total_w=W, total_h=H) -> str:
    return (f"x={a(round(x / total_w * 100000))} y={a(round(y / total_h * 100000))} "
            f"w={a(round(w / total_w * 100000))} h={a(round(h / total_h * 100000))}")


def zone_style(margin=4, background=None, border=False) -> str:
    f = f"<format attr='margin' value={a(margin)} />"
    if background:
        f += f"<format attr='background-color' value={a(background)} />"
    if border:
        f += "<format attr='border-style' value='solid' /><format attr='border-color' value='#E3E3E3' /><format attr='border-width' value='1' />"
    return f"<zone-style>{f}</zone-style>"


def sheet_zone(name, x, y, w, h, title=True, **kw) -> str:
    return (f"<zone id={a(zid())} name={a(name)} show-title={a('true' if title else 'false')} {px(x, y, w, h)}>"
            f"{zone_style(**kw)}</zone>")


def text_zone(runs, x, y, w, h, **kw) -> str:
    return (f"<zone id={a(zid())} type-v2='text' {px(x, y, w, h)}><formatted-text>{runs}</formatted-text>"
            f"{zone_style(**kw)}</zone>")


def run(text, size=10, bold=False, colour=INK2, newline=False) -> str:
    r = (f"<run{' bold=' + a('true') if bold else ''} fontcolor={a(colour)} fontname={a(FONT_BOLD if bold else FONT)} "
         f"fontsize={a(size)}>{escape(text)}</run>")
    return r + ("<run>Æ&#10;</run>" if newline else "")


GAP_LINE = "<run fontsize='5'>Æ&#10;</run>"   # small space between paragraphs


def cause_key() -> str:
    """Colour key for the cause chart, written as coloured squares (the legend object truncates names)."""
    parts = []
    for i, (_, c, col) in enumerate(CAUSES):
        parts.append(f"<run fontcolor={a(col)} fontname={a(FONT)} fontsize='10'>■ </run>"
                     f"<run fontcolor={a(INK2)} fontname={a(FONT)} fontsize='9'>{escape(c)}  </run>")
        if i == 2:
            parts.append("<run>Æ&#10;</run>")
    return "".join(parts)


def legend_zone(sheet, field, x, y, w, h, layout="horz") -> str:
    return (f"<zone friendly-name='Color Legend' id={a(zid())} leg-item-layout={a(layout)} name={a(sheet)} "
            f"pane-specification-id='0' param={a(field)} show-title='false' type-v2='color' {px(x, y, w, h)}>"
            f"{zone_style(margin=2)}</zone>")


def filter_zone(sheet, ci, x, y, w, h) -> str:
    return (f"<zone id={a(zid())} mode='checkdropdown' name={a(sheet)} param={a(inst(DS, ci))} type-v2='filter' "
            f"values='database' {px(x, y, w, h)}>{zone_style(margin=2)}</zone>")


def side_panel(dash, click=None, blank="Groups under 100 completed flights are left out.") -> str:
    """Right column: filters, how to click to filter, and how to reset.

    The lists belong to a tile, not a chart: charts leave out small groups, and Tableau Public
    then shows those groups unticked ("Multiple values") before anyone has filtered.
    """
    sheet = kpi_name("Delay Rate", dash)
    x = W - MARGIN - SIDE
    y = KPI_Y
    out = [text_zone(run("Filters", 10, True, INK), x, y, SIDE, 32)]
    y += 34
    for _, ci, _ in FILTERS:
        out.append(filter_zone(sheet, ci, x, y, SIDE, 58))
        y += 60
    note = ((run("Click to filter", 10, True, INK, newline=True) + run(click, 10, newline=True) if click else "")
            + ("" if click else run("Not filtered", 10, True, INK, newline=True)
               + run("Tool vs simple rule: a fixed test result.", 10, newline=True))
            + run("Reset", 10, True, LATE, newline=True)
            + run(("Click the same mark again, and s" if click else "S") + "et each list to (All).", 10, newline=True)
            + run(blank, 9))
    out.append(text_zone(note, x, y + 4, SIDE, H - MARGIN - y - 4, background="#FFF4EC"))
    return "\n".join(out)


def header(title, subtitle) -> str:
    return text_zone(run(title, 18, True, INK, newline=True) + run(subtitle, 10), MARGIN, 8,
                     W - 2 * MARGIN, HEAD_H, margin=0)


def kpi_row(dash) -> str:
    width = (W - 2 * MARGIN - SIDE - GAP - 3 * GAP) / 4
    names = [kpi_name(x, dash) for x in ("Delay Rate", "Cancellation Rate", "Average Delay", "Largest Cause")]
    return "\n".join(sheet_zone(n, MARGIN + i * (width + GAP), KPI_Y, width, KPI_H, title=True,
                                border=True) for i, n in enumerate(names))



def dashboards(m) -> list:
    k = m["analysis"]["kpis"]
    ko = m["analysis"]["knock_on"]
    routes = m["analysis"]["routes"]
    main_w = W - 2 * MARGIN - SIDE - GAP
    findings = (run("Full year 2015 (not affected by filters)", 10, True, INK, newline=True)
                + run(f"{k['delay_rate']:.1f}% of completed flights arrived 15+ min late; "
                      f"{k['largest_cause'].lower()} was the largest cause of delay minutes.", 10, newline=True)
                + run(f"Riskiest busy route: {routes['worst_route']}, late on {routes['worst_route_rate']:.0f}% of "
                      f"{routes['worst_route_flights']:,} flights ({routes['worst_route_rate_shrunk']:.1f}% adjusted, "
                      f"as in the chart).", 10))
    low_y = FIND_Y + FIND_H + GAP
    low_h = H - MARGIN - low_y
    d1 = "\n".join([
        header("About 1 in 5 completed flights arrived 15+ minutes late in 2015",
               "Delay Rate = flights 15+ min late / completed, non-diverted flights. Tiles, map and routes follow the filters."),
        kpi_row("Overview"),
        text_zone(findings, MARGIN, FIND_Y, main_w, FIND_H, background="#FFF4EC"),
        sheet_zone("Delay map", MARGIN, low_y, 340, low_h),
        sheet_zone("High-risk routes", MARGIN + 340 + GAP, low_y, 276, low_h),
        sheet_zone("High-risk flights", MARGIN + 340 + 276 + 2 * GAP, low_y, main_w - 340 - 276 - 2 * GAP, low_h),
        side_panel("Overview", "Click an airport on the map.",
                   "Left out: airports under 100 flights, routes under about one a day."),
    ])
    d2 = "\n".join([
        header("2015: late aircraft is the largest delay cause; airlines differ widely",
               "The headline is for the full year; the tiles and charts follow the filters."),
        kpi_row("Airlines and causes"),
        sheet_zone("Airline by month", MARGIN, MAIN_Y, 600, H - MARGIN - MAIN_Y - 56),
        legend_zone("Airline by month", inst(DS, "usr:Calc_DelayRateShown:qk"), MARGIN, H - MARGIN - 52, 600, 52,
                    layout="horz"),
        sheet_zone("Causes by airline", MARGIN + 600 + GAP, MAIN_Y, main_w - 600 - GAP, H - MARGIN - MAIN_Y - 100),
        text_zone(cause_key(), MARGIN + 600 + GAP, H - MARGIN - 96, main_w - 600 - GAP, 96),
        side_panel("Airlines and causes", "Click an airline in either chart."),
    ])
    half = (main_w - GAP) / 2
    d3 = "\n".join([
        header("2015: delays build through the day and spread from plane to plane",
               f"Full year: {ko['p_dep_late_given_prev_late']:.0f}% left late if the "
               f"aircraft's previous flight did, vs {ko['p_dep_late_given_prev_on_time']:.0f}% if not. Charts follow the filters."),
        kpi_row("When delays build"),
        sheet_zone("Weekday by hour", MARGIN, MAIN_Y, main_w, 262),
        sheet_zone("Knock-on", MARGIN, MAIN_Y + 262 + GAP, half, H - MARGIN - (MAIN_Y + 262 + GAP)),
        sheet_zone("Model warning levels", MARGIN + half + GAP, MAIN_Y + 262 + GAP, half, H - MARGIN - (MAIN_Y + 262 + GAP)),
        side_panel("When delays build"),
    ])
    mm = m["model"]
    note_w = 330
    chart_w = W - 2 * MARGIN - note_w - GAP
    warn_note = (run("In plain words", 12, True, INK, newline=True) + GAP_LINE
                 + run(f"Of every 100 flights that were truly delayed in Nov-Dec 2015, the tool warned about "
                       f"{mm['caught_per_100_delayed']:.0f}.", 11, newline=True) + GAP_LINE
                 + run(f"Of every 100 warnings, {mm['false_alarms_per_100_warnings']:.0f} were false alarms.", 11,
                       newline=True) + GAP_LINE
                 + run(f"The simple airline + hour rule, warning on the same number of flights, caught "
                       f"{mm['rule3_caught_per_100_delayed_same_count']:.0f}.", 11, newline=True) + GAP_LINE
                 + run("The tool is a modest step up on the simple rule: use it to rank flights by risk, "
                       "not as a yes/no forecast.", 11))
    d4 = "\n".join([
        header("A booking-time warning beats a simple rule, but only a little",
               "Delay-risk tool tested once on Nov-Dec 2015 flights it never saw. Not affected by filters."),
        sheet_zone("Tool vs rule bars", MARGIN, KPI_Y, chart_w, H - MARGIN - KPI_Y),
        text_zone(warn_note, MARGIN + chart_w + GAP, KPI_Y, note_w, H - MARGIN - KPI_Y, background="#FFF4EC"),
    ])
    act_note = (run("What to do", 12, True, INK, newline=True) + GAP_LINE
                + run(f"The riskiest busy route, {routes['worst_route']}, was late {routes['worst_route_rate']:.0f}% "
                      f"of the time ({routes['worst_route_rate_shrunk']:.1f}% after the route-size adjustment "
                      f"used in the chart).", 11, newline=True) + GAP_LINE
                + run(f"A late inbound aircraft made a late departure {ko['p_dep_late_given_prev_late']:.0f}% likely, "
                      f"vs {ko['p_dep_late_given_prev_on_time']:.0f}% after an on-time one.", 11, newline=True) + GAP_LINE
                + run("So: add turn-time buffer on these routes, most of all for evening departures, "
                      "and give travellers on them longer connections.", 11))
    d5 = "\n".join([
        header("Protect turn times on the routes that are late most often",
               "Start with evening departures and scheduled turns under 45 minutes. Full year 2015; not affected by filters."),
        sheet_zone("Routes to act on", MARGIN, KPI_Y, chart_w, H - MARGIN - KPI_Y),
        text_zone(act_note, MARGIN + chart_w + GAP, KPI_Y, note_w, H - MARGIN - KPI_Y, background="#FFF4EC"),
    ])
    return [("Overview", d1), ("Airlines and causes", d2), ("When delays build", d3),
            (STORY_WARN, d4), (STORY_ACT, d5)]


STORY_WARN, STORY_ACT = "Story - warning tool", "Story - what to do"


def dashboard_xml(name, zones) -> str:
    return f"""<dashboard name={a(name)}>
  <style />
  <size maxheight={a(H)} maxwidth={a(W)} minheight={a(H)} minwidth={a(W)} sizing-mode='fixed' />
  <zones>
    <zone h='100000' id={a(zid())} type-v2='layout-basic' w='100000' x='0' y='0'>
      {zones}
    </zone>
  </zones>
</dashboard>"""


def story_xml(m, active: int = 1) -> str:
    k, ko, mm = m["analysis"]["kpis"], m["analysis"]["knock_on"], m["model"]
    points = [
        ("Overview", f"Problem: {k['delay_rate']:.0f}% arrive late"),
        ("Airlines and causes", f"Cause: {k['largest_cause'].lower()}"),
        ("When delays build", f"Spread: {ko['p_dep_late_given_prev_late']:.0f}% vs "
                              f"{ko['p_dep_late_given_prev_on_time']:.0f}%"),
        (STORY_WARN, f"Warning: {mm['caught_per_100_delayed']:.0f} vs "
                                 f"{mm['rule3_caught_per_100_delayed_same_count']:.0f} caught"),
        (STORY_ACT, "Action: protect turns"),
    ]
    sp = "\n".join(f"<story-point caption={a(c)} captured-sheet={a(s)} id={a(i + 1)} />" for i, (s, c) in enumerate(points))
    sw, sh = 1240, 1010
    return f"""<dashboard name='Story' type='storyboard'>
  <layout-options><title><formatted-text>{run('Flight delays in 2015: what goes wrong, why, and what to do', 18, True, INK)}</formatted-text></title></layout-options>
  <style />
  <size maxheight={a(sh)} maxwidth={a(sw)} minheight={a(sh)} minwidth={a(sw)} sizing-mode='fixed' />
  <zones>
    <zone h='100000' id={a(zid())} type-v2='layout-basic' w='100000' x='0' y='0'>
      <zone h='100000' id={a(zid())} param='vert' removable='false' type-v2='layout-flow' w='100000' x='0' y='0'>
        <zone h='4000' id={a(zid())} type-v2='title' w='100000' x='0' y='0' />
        <zone fixed-size='120' h='12000' id='9001' is-fixed='true' paired-zone-id='9002' removable='false' type-v2='flipboard-nav' w='100000' x='0' y='4000' />
        <zone h='84000' id='9002' paired-zone-id='9001' removable='false' type-v2='flipboard' w='100000' x='0' y='16000'>
          <flipboard active-id={a(active)} nav-type='caption' show-nav-arrows='true'>
            <story-points>{sp}</story-points>
          </flipboard>
        </zone>
      </zone>
    </zone>
  </zones>
</dashboard>"""


def windows(sheet_names, dash, start_tab=None) -> str:
    """Worksheet tabs hidden; every sheet on a dashboard fits its tile (no scroll bars)."""
    ws = "\n".join(f"<window class='worksheet' hidden='true' name={a(n)}><cards><edge name='left'><strip size='160'>"
                   f"<card type='pages' /><card type='filters' /><card type='marks' /></strip></edge></cards></window>"
                   for n in sheet_names)
    out = []
    for i, (n, zones) in enumerate(dash):
        names = sorted({sn for sn in sheet_names if f"name={a(sn)}" in zones})
        vps = "".join(f"<viewpoint name={a(sn)}><zoom type='entire-view' /></viewpoint>" for sn in names)
        first = (n == start_tab) if start_tab else (i == 0)
        hide = "hidden='true' " if n in (STORY_WARN, STORY_ACT) else ""
        out.append(f"<window class='dashboard' {hide}{'maximized=' + a('true') + ' ' if first else ''}name={a(n)}>"
                   f"<viewpoints>{vps}</viewpoints><active id='-1' /></window>")
    if start_tab:   # the window listed last is the one shown on opening
        out.sort(key=lambda w: "maximized=" in w)
    return f"<windows>{ws}\n{''.join(out)}</windows>"


MAIN_COLUMNS = ""


def build(debug_sheet: str | None = None, out: Path | None = None, start_tab: str | None = None,
          story_point: int = 1, filters: dict | None = None) -> Path:
    """Write the workbook. The options are for checking only: open on a tab or story point,
    preset filters ({"airline_name": ["Delta"], "month": [10]}), or keep a single worksheet."""
    global MAIN_COLUMNS
    if filters and not out:
        raise ValueError("preset filters are for test copies: give `out`")
    TEST_FILTERS.clear()
    TEST_FILTERS.update(filters or {})
    m = metrics.load()
    MAIN_COLUMNS = main_columns(m)
    sheets = build_worksheets(m)
    sheet_names = [s.split("name=", 1)[1].split(">", 1)[0].strip("'\"") for s in sheets]
    dash = dashboards(m)
    story = story_xml(m, story_point)
    if debug_sheet:
        keep = [i for i, n in enumerate(sheet_names) if n == debug_sheet]
        sheets, sheet_names, dash, story = [sheets[i] for i in keep], [debug_sheet], [], ""
    twb = f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook source-build='2026.3.0 (20263.26.1120.1648)' source-platform='win' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <preferences>
    <preference name='ui.encoding.shelf.height' value='24' />
    <preference name='ui.shelf.height' value='26' />
  </preferences>
  <datasources>
    {datasource(DS, 'Flights 2015 (summary)', 'flights_summary.hyper', 'flights_summary', MAIN_COLUMNS + click_groups_xml(), main_style())}
    {datasource(DSM, 'Delay-risk tool results', 'lookups.hyper', 'model_results', MODEL_COLUMNS, model_style())}
    {datasource(DSF, 'Highest-risk flights, Nov-Dec 2015', 'lookups.hyper', 'high_risk_flights', FLIGHT_COLUMNS)}
  </datasources>
  <mapsources><mapsource name='Tableau' /></mapsources>
  {actions_xml() if not debug_sheet else ''}
  <worksheets>
    {''.join(sheets)}
  </worksheets>
  {('<dashboards>' + ''.join(dashboard_xml(n, z) for n, z in dash) + story + '</dashboards>') if dash else ''}
  {windows(sheet_names, dash + ([('Story', '')] if story else []), start_tab) if not debug_sheet else
   f"<windows><window class='worksheet' maximized='true' name={a(debug_sheet)}><cards /></window></windows>"}
</workbook>
"""
    target = out or TWBX
    if not debug_sheet and not out:
        (HERE / TWB_NAME).write_text(twb, encoding="utf-8")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(TWB_NAME, twb)
        zf.write(DATA / "flights_summary.hyper", "Data/flights_summary.hyper")
        zf.write(DATA / "lookups.hyper", "Data/lookups.hyper")
    print(f"[tableau] wrote {target.name} ({target.stat().st_size / 1e6:.1f} MB)")
    return target


if __name__ == "__main__":
    build()
