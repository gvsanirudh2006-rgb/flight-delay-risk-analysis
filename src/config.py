"""Project settings and the fixed definitions used everywhere.

Every path is relative to the repository root, so the project runs the same
on any machine (including Colab). Change a definition here, never in the
analysis code.
"""
from pathlib import Path

# ---------------------------------------------------------------- paths
ROOT = Path(__file__).resolve().parent.parent
DATA_RAW = ROOT / "data" / "raw"
DATA_INTERIM = ROOT / "data" / "interim"        # gitignored cache
DATA_PROCESSED = ROOT / "data" / "processed"
OUTPUTS = ROOT / "outputs"
FIGURES = OUTPUTS / "figures"
TABLES = OUTPUTS / "tables"
MODELS = ROOT / "models"
TABLEAU = ROOT / "tableau"

RAW_FLIGHTS = DATA_RAW / "flights.csv"
RAW_AIRLINES = DATA_RAW / "airlines.csv"
RAW_AIRPORTS = DATA_RAW / "airports.csv"
RAW_PARQUET = DATA_INTERIM / "flights_raw.parquet"   # every column as text
CLEAN_PARQUET_DIR = DATA_PROCESSED / "flights"        # one file per month
AIRPORT_CODE_MAP = ROOT / "data" / "airport_code_map.csv"
CLEANING_LOG_CSV = ROOT / "data" / "cleaning_log.csv"
METRICS_JSON = OUTPUTS / "metrics.json"

DATA_SOURCE_URL = (
    "https://drive.google.com/drive/folders/"
    "1HxzANK3L46uIehrE3mKf7l89ZLsuhqpK?usp=sharing"
)

# Public links. Filled in only after publishing; the final check fails while
# either still says LINK PENDING.
LINK_PENDING = "LINK PENDING"
TABLEAU_URL = "https://public.tableau.com/views/flight_delays_2015/Overview"
GITHUB_URL = "https://github.com/gvsanirudh2006-rgb/flight-delay-risk-analysis"

# ---------------------------------------------------------------- definitions
# Delayed: arrived 15 or more minutes late. Exactly 15 counts as delayed.
DELAY_THRESHOLD_MIN = 15
# Completed = not cancelled. Diverted flights operated but the file records no
# arrival delay for them, so they are left out of the Delay Rate denominator
# (main definition) and reported as a separate Diversion Rate. A sensitivity
# version keeps them in the denominator as "not delayed".
DELAY_RATE_RULE = "delayed / (completed and not diverted) x 100"
DELAY_RATE_SENSITIVITY_RULE = "delayed / completed (diverted included) x 100"
CANCELLATION_RATE_RULE = "cancelled / all scheduled x 100"
AVG_DELAY_RULE = "sum of arrival delay of delayed flights / delayed flights"
CAUSE_SHARE_RULE = "minutes from one cause / all minutes with a recorded cause x 100"

CAUSE_COLUMNS = {
    "AIR_SYSTEM_DELAY": "Air system (air traffic and airport operations)",
    "SECURITY_DELAY": "Security",
    "AIRLINE_DELAY": "Airline",
    "LATE_AIRCRAFT_DELAY": "Late aircraft (knock-on)",
    "WEATHER_DELAY": "Weather",
}
CANCELLATION_REASONS = {"A": "Airline", "B": "Weather", "C": "Air system", "D": "Security"}
WEEKDAYS = {1: "Monday", 2: "Tuesday", 3: "Wednesday", 4: "Thursday",
            5: "Friday", 6: "Saturday", 7: "Sunday"}
MONTHS = {1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
          7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec"}
# Time blocks by scheduled departure hour (local time)
TIME_BLOCKS = [(0, 6, "Night (00-05)"), (6, 12, "Morning (06-11)"),
               (12, 17, "Afternoon (12-16)"), (17, 21, "Evening (17-20)"),
               (21, 24, "Late evening (21-23)")]

# ---------------------------------------------------------------- analysis
MIN_ROUTE_FLIGHTS = 365      # routes need at least one flight a day on average
MIN_GROUP_FLIGHTS = 100      # smaller groups are greyed out / shrunk
SPEED_HIGH_MPH = 700
SPEED_LOW_MPH = 80
EXTREME_DELAY_MIN = 12 * 60

# ---------------------------------------------------------------- modelling
RANDOM_SEED = 42
SAMPLE_ROWS = 200_000
TRAIN_MONTHS = list(range(1, 9))        # Jan-Aug
VALID_MONTHS = [9, 10]                  # Sep-Oct: settings, calibration, threshold
TEST_MONTHS = [11, 12]                  # Nov-Dec: used once
MODEL_B_CUTOFF_MIN = 120                # info known 2 hours before scheduled departure
