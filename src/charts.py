"""Draw every analysis chart from the saved tables and metrics.

Rules (see the PDF limits): Arial, nothing under 12 pt, charts drawn at the
exact size they are placed (6.3 inches wide), one accent colour that always
means "late" on neutral greys, a single-hue sequential ramp for rates.
Titles state the finding and are filled from metrics.json, never typed in.
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

from src import config, metrics  # noqa: E402

T, F = config.TABLES, config.FIGURES
WIDTH = 6.3                       # inches: the PDF text width
LATE = "#D9480F"                  # accent: always means "late"
LATE_LIGHT = "#F7B58E"
GREY = "#8C8C8C"
GREY_LIGHT = "#D0D0D0"
INK = "#222222"
INK_2 = "#555555"
RATE_CMAP = LinearSegmentedColormap.from_list("rate", ["#FFF4EC", "#F9C9A6", "#F08A4B", "#D9480F", "#8A2A04"])
CAUSE_COLOURS = {"Late aircraft": "#D9480F", "Airline": "#257DE0", "Air system": "#00A887",
                 "Weather": "#6A4CE2", "Security": "#8C8C8C"}
REASON_COLOURS = {"Weather": "#6A4CE2", "Airline": "#257DE0", "Air system": "#00A887", "Security": "#8C8C8C"}

plt.rcParams.update({
    "font.family": "Arial", "font.size": 12, "axes.titlesize": 13, "axes.labelsize": 12,
    "xtick.labelsize": 12, "ytick.labelsize": 12, "legend.fontsize": 12,
    "axes.edgecolor": GREY_LIGHT, "axes.labelcolor": INK_2, "xtick.color": INK_2, "ytick.color": INK_2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": False,
    "figure.dpi": 100, "savefig.dpi": 200, "pdf.fonttype": 42, "svg.fonttype": "none",
})


def _title(ax_or_fig, title, subtitle=None):
    """Finding as the title (bold), measure and unit as the subtitle."""
    fig = ax_or_fig if isinstance(ax_or_fig, plt.Figure) else ax_or_fig.figure
    fig.text(0.01, 0.985, title, ha="left", va="top", fontsize=13, fontweight="bold", color=INK)
    if subtitle:
        fig.text(0.01, 0.985 - 0.30 / fig.get_figheight(), subtitle, ha="left", va="top", fontsize=12, color=INK_2)


def _save(fig, name, top_in=0.75):
    # tight_layout inside a rectangle keeps the figure at its exact placed size
    # while making room for tick labels and legends below the title area.
    fig.tight_layout(rect=(0, 0, 1, 1 - top_in / fig.get_figheight()), pad=0.4)
    _check_text_inside(fig, name)
    F.mkdir(parents=True, exist_ok=True)
    fig.savefig(F / f"{name}.png", facecolor="white")
    plt.close(fig)


def short_airline(names, months_active=None):
    """Short airline names; US Airways is marked as flying January to June only."""
    out = (pd.Series(names).str.replace(r" (Inc\.|Co\.)$", "", regex=True)
           .str.replace(" Air Lines", "").str.replace(" Airlines", "").str.replace(" Airways", " Airways"))
    out = out.str.replace(r" Airways$", "", regex=True).where(~out.str.startswith("US"), "US Airways")
    if months_active is not None:
        out = [n + (" (Jan-Jun)" if m < 12 else "") for n, m in zip(out, months_active)]
    return list(out)


def _check_text_inside(fig, name):
    """Fail if any text (titles, labels, ticks, legends) runs outside the figure."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    w, h = fig.bbox.width, fig.bbox.height
    # tick labels for ticks beyond the axis limits exist but are never drawn
    hidden = set()
    for ax in fig.axes:
        for axis in (ax.xaxis, ax.yaxis):
            lo, hi = sorted(axis.get_view_interval())
            for tick in axis.get_major_ticks():
                if not (lo - 1e-9 <= tick.get_loc() <= hi + 1e-9):
                    hidden.update({id(tick.label1), id(tick.label2)})
    for text in fig.findobj(matplotlib.text.Text):
        if not text.get_visible() or not text.get_text().strip() or id(text) in hidden:
            continue
        bb = text.get_window_extent(renderer)
        if bb.x0 < -1 or bb.y0 < -1 or bb.x1 > w + 1 or bb.y1 > h + 1:
            raise ValueError(f"{name}: text runs outside the figure: {text.get_text()[:60]!r}")


def _pct(x, d=0):
    return f"{x:.{d}f}%"


# ---------------------------------------------------------------- charts
def airline_month_heatmap(a):
    am = pd.read_csv(T / "airline_month_delay_rate.csv")
    order = pd.read_csv(T / "airline_kpis.csv").sort_values("delay_rate", ascending=False)
    grid = am.pivot(index="airline", columns="month", values="delay_rate").reindex(order.airline)
    labels = short_airline(order.airline_name, order.months_active)
    fig, ax = plt.subplots(figsize=(WIDTH, 5.1))
    im = ax.imshow(grid.values, cmap=RATE_CMAP, aspect="auto", vmin=0, vmax=np.nanmax(grid.values))
    for i in range(grid.shape[0]):
        for j in range(grid.shape[1]):
            v = grid.values[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=12,
                        color="white" if v > 0.62 * np.nanmax(grid.values) else INK)
    ax.set_xticks(range(12), [config.MONTHS[m][0] for m in range(1, 13)])
    ax.set_yticks(range(len(labels)), labels)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    w = a["airlines"]
    _title(fig, f"{w['worst_airline_month']} was the worst airline-month: {_pct(w['worst_airline_month_rate'])} late",
           "Delay Rate (%) by airline and month; airlines sorted by full-year rate")
    _save(fig, "fig01_airline_month_heatmap", top_in=0.8)


def weekday_hour_heatmap(a):
    wh = pd.read_csv(T / "weekday_by_hour.csv")
    wh.loc[wh.measured < config.MIN_GROUP_FLIGHTS, "delay_rate"] = np.nan    # too few flights
    grid = wh.pivot(index="weekday", columns="hour", values="delay_rate").reindex(index=range(1, 8), columns=range(24))
    fig, ax = plt.subplots(figsize=(WIDTH, 2.6))
    ax.imshow(grid.values, cmap=RATE_CMAP, aspect="auto", vmin=0, vmax=np.nanmax(grid.values))
    ax.set_yticks(range(7), [config.WEEKDAYS[d][:3] for d in range(1, 8)])
    ax.set_xticks(range(0, 24, 3), [f"{h:02d}" for h in range(0, 24, 3)])
    ax.set_xlabel("Scheduled departure hour (local)")
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    t = a["time"]
    _title(fig, f"Delays build through the day: {_pct(t['best_hour_rate'])} at {t['best_hour']:02d}:00, "
                f"{_pct(t['worst_hour_rate'])} at {t['worst_hour']:02d}:00",
           "Delay Rate by weekday and local departure hour; blank = under 100 flights")
    _save(fig, "fig02_weekday_hour_heatmap", top_in=0.8)


def hour_profile(a):
    h = pd.read_csv(T / "by_hour.csv")
    h = h[h.measured >= config.MIN_GROUP_FLIGHTS]
    fig, ax = plt.subplots(figsize=(WIDTH, 3.2))
    colours = [LATE if r >= 17 else GREY_LIGHT for r in h.hour]
    ax.bar(h.hour, h.delay_rate, color=colours, width=0.8)
    ax.axhline(a["kpis"]["delay_rate"], color=INK_2, lw=1, ls="--")
    ax.set_xticks(range(0, 24, 3), [f"{x:02d}" for x in range(0, 24, 3)])
    ax.set_xlabel("Scheduled departure hour (local)")
    ax.set_ylabel("Delay Rate (%)")
    t = a["time"]
    _title(fig, f"Evening departures are {t['evening_vs_morning_ratio']:.1f}x as likely to arrive late as early-morning ones",
           f"Delay Rate by departure hour; 17:00+ highlighted; dashed = year average {_pct(a['kpis']['delay_rate'], 1)}")
    _save(fig, "fig03_hour_profile")


def month_profile(a):
    m = pd.read_csv(T / "by_month.csv")
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, 3.2))
    for ax, col, label in [(axes[0], "delay_rate", "Delay Rate (%)"), (axes[1], "cancel_rate", "Cancellation Rate (%)")]:
        top = m[col].nlargest(2).index
        ax.bar(m.month, m[col], color=[LATE if i in top else GREY_LIGHT for i in m.index], width=0.75)
        ax.set_xticks(range(1, 13), [config.MONTHS[x][0] for x in range(1, 13)])
        ax.set_title(label, fontsize=12, color=INK_2, loc="left")
    t = a["time"]
    _title(fig, f"{t['worst_month']} has the most delays ({_pct(t['worst_month_rate'])}); "
                f"cancellations peak in winter instead", "By month; the two highest months highlighted")
    _save(fig, "fig04_month_profile")


def airline_adjusted(a):
    d = pd.read_csv(T / "airline_adjusted_ranks.csv").sort_values("adjusted_rate")
    months = pd.read_csv(T / "airline_kpis.csv").set_index("airline").months_active
    names = short_airline(d.airline_name, d.airline.map(months))
    fig, ax = plt.subplots(figsize=(WIDTH, 4.6))
    y = np.arange(len(d))
    for yi, r, j in zip(y, d.raw_rate, d.adjusted_rate):
        ax.plot([r, j], [yi, yi], color=GREY_LIGHT, lw=2, zorder=1)
    ax.scatter(d.raw_rate, y, s=60, color="white", edgecolor=GREY, lw=1.5, zorder=2)
    ax.scatter(d.adjusted_rate, y, s=60, color=LATE, zorder=3)
    # direct labels on the top row instead of a legend
    top = len(d) - 1
    ax.text(d.raw_rate.iloc[-1], top + 0.55, "Raw", ha="center", fontsize=12, color=GREY)
    ax.text(d.adjusted_rate.iloc[-1], top + 0.55, "Adjusted", ha="center", fontsize=12, color=LATE)
    ax.set_ylim(-0.6, top + 1.2)
    ax.set_yticks(y, names)
    ax.set_xlabel("Delay Rate (%)")
    ad = a["airline_adjusted"]
    _title(fig, f"{ad['biggest_mover_worse'].split(' ')[0]} drops {ad['biggest_mover_worse_steps']} places once its easy airports and hours are counted",
           "Raw vs adjusted Delay Rate (standardised by origin airport, hour and month)")
    _save(fig, "fig05_airline_raw_vs_adjusted", top_in=0.8)


def cause_share(a):
    d = pd.read_csv(T / "airline_kpis.csv")
    cols = {"Late aircraft": "share_late_aircraft", "Airline": "share_airline", "Air system": "share_air_system",
            "Weather": "share_weather", "Security": "share_security"}
    d = d.sort_values("share_late_aircraft")
    names = short_airline(d.airline_name, d.months_active)
    fig, ax = plt.subplots(figsize=(WIDTH, 4.75))
    left = np.zeros(len(d))
    for label, col in cols.items():
        ax.barh(names, d[col], left=left, color=CAUSE_COLOURS[label], label=label, edgecolor="white", lw=1)
        left += d[col].values
    ax.set_xlim(0, 100)
    ax.set_xlabel("Share of delay minutes with a recorded cause (%)")
    ax.legend(ncol=3, loc="upper center", bbox_to_anchor=(0.4, -0.18), frameon=False, handlelength=1, columnspacing=1.0)
    k = a["kpis"]
    _title(fig, f"Late aircraft is the largest delay cause: {_pct(k['cause_share']['Late aircraft'])} of minutes overall",
           "Delay Cause Share by airline (weather is undercounted: see BTS note in text)")
    _save(fig, "fig06_cause_share_by_airline", top_in=0.8)


def cancellations_by_month(a):
    c = pd.read_csv(T / "cancellation_reasons_by_month.csv")
    grid = c.pivot(index="month", columns="reason", values="cancelled").fillna(0).reindex(range(1, 13))
    fig, ax = plt.subplots(figsize=(WIDTH, 2.9))
    bottom = np.zeros(12)
    for reason in ["Weather", "Airline", "Air system", "Security"]:
        if reason in grid:
            ax.bar(range(1, 13), grid[reason], bottom=bottom, color=REASON_COLOURS[reason], label=reason,
                   edgecolor="white", lw=1, width=0.75)
            bottom += grid[reason].values
    ax.set_xticks(range(1, 13), [config.MONTHS[x][0] for x in range(1, 13)])
    ax.set_ylabel("Cancelled flights")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:.0f}k"))
    ax.legend(frameon=False, loc="upper right")
    cs = a["causes"]
    _title(fig, f"Weather causes {_pct(cs['cancel_reason_shares']['Weather'])} of cancellations, mostly in "
                f"{' and '.join(config.MONTHS[m] for m in sorted(cs['weather_cancel_top2_months']))}",
           "Cancelled flights by month and reason")
    _save(fig, "fig07_cancellations_by_month")


def knock_on(a):
    k = pd.read_csv(T / "knock_on_by_position.csv")
    fig, ax = plt.subplots(figsize=(WIDTH, 3.4))
    for status, colour, mk in [("Previous left late", LATE, "o"), ("Previous left on time", GREY, "s")]:
        s = k[k.prev_status == status]
        ax.plot(s.position, s.dep_late_rate, color=colour, marker=mk, lw=2, ms=8)
        ax.text(s.position.iloc[-1] + 0.12, s.dep_late_rate.iloc[-1], status.replace("Previous", "Previous flight"),
                va="center", fontsize=12, color=colour)
    first = k[k.prev_status == "No earlier flight"].dep_late_rate.iloc[0]
    ax.scatter([1], [first], color=INK_2, s=50, zorder=3)
    ax.annotate("First flight of day", (1, first), (1.05, first + 20), fontsize=12, color=INK_2,
                arrowprops=dict(arrowstyle="-", color=INK_2, lw=0.8))
    ax.set_xticks(range(1, 7), ["1st", "2nd", "3rd", "4th", "5th", "6th+"])
    ax.set_xlim(0.8, 8.6)
    ax.set_ylim(0, 80)
    ax.set_xlabel("Position of the flight in the aircraft's day")
    ax.set_ylabel("Left 15+ min late (%)")
    ko = a["knock_on"]
    _title(fig, f"A late previous flight makes a late departure {ko['knock_on_ratio']:.1f}x as likely "
                f"({_pct(ko['p_dep_late_given_prev_late'])} vs {_pct(ko['p_dep_late_given_prev_on_time'])})",
           "Same aircraft, same day, chained in UTC")
    _save(fig, "fig08_knock_on")


def turn_time(a):
    t = pd.read_csv(T / "knock_on_turn_time.csv")
    labels = {"1 under 45 min": "<45", "2 45-59 min": "45-59", "3 60-89 min": "60-89", "4 90-119 min": "90-119", "5 120+ min": "120+"}
    fig, ax = plt.subplots(figsize=(WIDTH, 3.2))
    x = np.arange(5)
    for offset, late, colour, name in [(-0.2, True, LATE, "Previous flight arrived late"),
                                        (0.2, False, GREY_LIGHT, "Previous flight arrived on time")]:
        s = t[t.prev_arr_late == late].set_index("turn_band").reindex(labels.keys())
        bars = ax.bar(x + offset, s.dep_late_rate, width=0.38, color=colour, label=name)
        for b, v in zip(bars, s.dep_late_rate):
            ax.text(b.get_x() + b.get_width() / 2, v + 1, f"{v:.0f}", ha="center", fontsize=12, color=INK_2)
    ax.set_xticks(x, labels.values())
    ax.set_xlabel("Scheduled time on the ground before this flight (minutes)")
    ax.set_ylabel("Left 15+ min late (%)")
    ax.set_ylim(0, 105)
    ax.legend(frameon=False, loc="upper right")
    ko = a["knock_on"]
    _title(fig, f"After a late inbound, {_pct(ko['turn_under45_prev_late_rate'])} leave late with a tight turn, "
                f"{_pct(ko['turn_120plus_prev_late_rate'])} with 2+ hours",
           "Share of departures leaving 15+ min late, by scheduled time on the ground")
    _save(fig, "fig09_turn_time")


def recovery_by_distance(a):
    d = pd.read_csv(T / "distance_effect.csv")
    labels = ["<250", "250-499", "500-749", "750-999", "1000-1499", "1500-1999", "2000+"]
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, 3.0))
    axes[0].bar(range(len(d)), d.mean_minutes_recovered, color=GREY, width=0.7)
    axes[0].set_title("Minutes made up in the air", fontsize=12, color=INK_2, loc="left")
    axes[1].plot(range(len(d)), d.delay_rate, color=GREY, marker="s", lw=1.5, ms=6, label="Raw")
    axes[1].plot(range(len(d)), d.adjusted_rate, color=LATE, marker="o", lw=2, ms=7, label="Adjusted")
    axes[1].set_ylim(0, 25)
    axes[1].set_title("Delay Rate (%)", fontsize=12, color=INK_2, loc="left")
    axes[1].legend(frameon=False, loc="lower right")
    for ax in axes:
        ax.set_xticks(range(len(d)), labels, rotation=45, ha="right")
        ax.set_xlabel("Distance (miles)")
    ds = a["distance"]
    _title(fig, f"Long flights make up more time ({ds['recovered_minutes_longest_band']:.0f} vs "
                f"{ds['recovered_minutes_shortest_band']:.0f} min) but are not less often late",
           "Late departures only (left); adjusted for airline and hour (right)")
    _save(fig, "fig10_distance")


def top_routes(a):
    r = pd.read_csv(T / "route_kpis.csv").head(15).iloc[::-1]
    fig, ax = plt.subplots(figsize=(WIDTH, 5.0))
    ax.barh(r.route, r.delay_rate_shrunk, color=LATE, height=0.7)
    for y, (v, n) in enumerate(zip(r.delay_rate_shrunk, r.measured)):
        ax.text(v + 0.5, y, f"{v:.0f}%  ({n:,} flights)", va="center", fontsize=12, color=INK_2)
    ax.axvline(a["kpis"]["delay_rate"], color=INK_2, lw=1, ls="--")
    ax.set_xlim(0, r.delay_rate_shrunk.max() * 1.6)
    ax.set_xlabel("Delay Rate (%), shrunk toward the average for smaller routes")
    rt = a["routes"]
    _title(fig, f"{rt['worst_route']} is the riskiest regular route: {_pct(rt['worst_route_rate_shrunk'])} late "
                f"({_pct(rt['worst_route_rate'])} before shrinkage)",
           f"Riskiest 15 of {rt['routes_365plus']:,} routes with {rt['route_min_flights']}+ scheduled flights; "
           f"label = completed flights")
    _save(fig, "fig11_top_routes", top_in=0.8)


def airports_chart(a):
    ap = pd.read_csv(T / "airport_kpis.csv").head(25).sort_values("delay_rate_shrunk")
    fig, ax = plt.subplots(figsize=(WIDTH, 5.6))
    colours = [LATE if r > a["kpis"]["delay_rate"] else GREY_LIGHT for r in ap.delay_rate_shrunk]
    ax.barh(ap.airport + " " + ap.city, ap.delay_rate_shrunk, color=colours, height=0.7)
    ax.axvline(a["kpis"]["delay_rate"], color=INK_2, lw=1, ls="--")
    ax.set_xlabel("Delay Rate (%) of flights departing the airport")
    worst = ap.sort_values("delay_rate_shrunk").iloc[-1]
    busiest = ap.sort_values("scheduled").iloc[-1]
    rank = int((ap.delay_rate_shrunk > busiest.delay_rate_shrunk).sum()) + 1
    _title(fig, f"Big-hub delays range from {_pct(worst.delay_rate)} ({worst.airport}) to "
                f"{_pct(ap.delay_rate.min())} ({ap.sort_values('delay_rate').iloc[0].airport}); busiest {busiest.airport}: {_pct(busiest.delay_rate)}",
           "25 busiest airports, departing flights, October included; dashed line = average")
    _save(fig, "fig12_busiest_airports", top_in=0.8)


# ---------------------------------------------------------------- model charts (Nov-Dec test, never used for tuning)
def model_warning_levels(m):
    lv = pd.read_csv(T / "model_results_by_level.csv")
    lv = lv[lv.level.str.startswith("Flag")].reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(WIDTH, 3.9))
    y = np.arange(len(lv))
    ax.barh(y + 0.19, lv.caught_pct, height=0.36, color=LATE, label="Delay-risk tool")
    ax.barh(y - 0.19, lv.rule_airline_hour_caught_pct, height=0.36, color=GREY_LIGHT,
            label="Simple rule (airline + hour past rate)")
    for i, r in lv.iterrows():
        ax.text(r.caught_pct + 0.8, i + 0.19, f"{r.caught_pct:.0f}", va="center", fontsize=12, color=INK)
        ax.text(r.rule_airline_hour_caught_pct + 0.8, i - 0.19, f"{r.rule_airline_hour_caught_pct:.0f}",
                va="center", fontsize=12, color=INK_2)
    ax.set_yticks(y, [f"Warn on {r.flagged_share_pct:.0f}% of flights" for _, r in lv.iterrows()])
    ax.invert_yaxis()
    ax.set_xlim(0, lv.caught_pct.max() * 1.25)
    ax.set_xlabel("Of every 100 delayed flights, how many were warned about")
    ax.legend(loc="lower left", bbox_to_anchor=(0.0, 1 - 1.12 / 3.9), bbox_transform=fig.transFigure, ncol=2,
              frameon=False, fontsize=12, handlelength=1.2, columnspacing=1.2, borderaxespad=0)
    gain = lv.caught_pct - lv.rule_airline_hour_caught_pct
    _title(fig, f"The tool catches {gain.min():.0f}-{gain.max():.0f} more delayed flights per 100 than the simple rule",
           "Nov-Dec 2015 test months; both warn on the same number of flights")
    _save(fig, "fig13_model_warning_levels", top_in=1.15)


def model_calibration(m):
    c = pd.read_csv(T / "model_calibration_test.csv")
    fig, ax = plt.subplots(figsize=(WIDTH, 4.2))
    top = max(c.mean_predicted.max(), c.actual_rate.max()) * 100 * 1.1
    ax.plot([0, top], [0, top], color=GREY, lw=1, ls="--")
    ax.text(top * 0.62, top * 0.50, "dashed line: perfect match", ha="left", va="top", fontsize=12, color=INK_2)
    ax.plot(c.mean_predicted * 100, c.actual_rate * 100, color=LATE, lw=2, marker="o", ms=8)
    ax.set_xlim(0, top), ax.set_ylim(0, top)
    ax.set_xlabel("Predicted chance of delay (%), ten equal groups of flights")
    ax.set_ylabel("Share actually delayed (%)")
    gap = 100 * (m["test_actual_rate"] - m["valid_mean_risk"])
    _title(fig, f"Ranking holds, but Nov-Dec ran {gap:.0f} points later than predicted",
           f"Calibrated on Sep-Oct (average risk {100 * m['valid_mean_risk']:.0f}%); "
           f"Nov-Dec actual rate {100 * m['test_actual_rate']:.0f}%")
    _save(fig, "fig14_model_calibration", top_in=0.8)


def model_bands(m):
    b = pd.read_csv(T / "risk_band_outcomes_test.csv").set_index("band").loc[["Low", "Medium", "High"]].reset_index()
    fig, ax = plt.subplots(figsize=(WIDTH, 3.0))
    colours = [GREY_LIGHT, LATE_LIGHT, LATE]
    ax.barh(b.band, b.actual_delay_rate_pct, color=colours, height=0.6)
    for i, r in b.iterrows():
        ax.text(r.actual_delay_rate_pct + 0.4, i, f"{r.actual_delay_rate_pct:.0f}% late  ({r.flights / 1000:.0f}k flights)",
                va="center", fontsize=12, color=INK)
    ax.set_xlim(0, b.actual_delay_rate_pct.max() * 1.6)
    ax.set_xlabel("Share of flights that arrived 15+ minutes late (%)")
    ratio = b.actual_delay_rate_pct.iloc[-1] / b.actual_delay_rate_pct.iloc[0]
    _title(fig, f"High-risk flights were late {ratio:.1f} times as often as low-risk flights",
           f"Nov-Dec 2015 flights that ran 20+ times; average {100 * m['test_actual_rate']:.0f}% late")
    _save(fig, "fig15_model_bands", top_in=0.8)


def run():
    a = metrics.load()["analysis"]
    for fn in [airline_month_heatmap, weekday_hour_heatmap, hour_profile, month_profile, airline_adjusted,
               cause_share, cancellations_by_month, knock_on, turn_time, recovery_by_distance, top_routes,
               airports_chart]:
        fn(a)
    m = metrics.load().get("model")
    if m:
        for fn in [model_warning_levels, model_calibration, model_bands]:
            fn(m)
    print(f"[charts] {len(list(F.glob('fig*.png')))} figures in outputs/figures")


if __name__ == "__main__":
    run()
