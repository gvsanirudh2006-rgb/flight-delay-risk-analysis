"""Recover the 3-letter airport codes that October 2015 stores as 5-digit numbers.

Why: every October row uses numeric airport IDs, so a plain join to
airports.csv silently drops the whole month from airport and route results.

Method 1 (voting): an airline's flight number, scheduled departure time and
distance rarely change between months. Match October flights to September and
November flights on those four fields, then let each numeric code take the
3-letter code it matches most often (origin and destination votes combined).

Method 2 (distance): for codes with no votes, use their October routes to
airports already identified. An airport X is a candidate if, in another month,
a route between X and that same airport was flown with exactly the same
distance. Keep candidates that fit every route.
"""
import time

import duckdb
import pandas as pd

from src import config


def _vote(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Map numbers to codes by matching October to Sep/Nov flights."""
    return con.execute("""
        WITH oct AS (
            SELECT AIRLINE, FLIGHT_NUMBER, SCHEDULED_DEPARTURE, DISTANCE,
                   ORIGIN_AIRPORT o, DESTINATION_AIRPORT d, count(*) n
            FROM raw_flights WHERE MONTH = '10' GROUP BY ALL),
        nb AS (
            SELECT DISTINCT AIRLINE, FLIGHT_NUMBER, SCHEDULED_DEPARTURE, DISTANCE,
                   ORIGIN_AIRPORT o, DESTINATION_AIRPORT d
            FROM raw_flights WHERE MONTH IN ('9', '11')),
        votes AS (
            SELECT oct.o num, nb.o code, sum(oct.n) votes FROM oct
              JOIN nb USING (AIRLINE, FLIGHT_NUMBER, SCHEDULED_DEPARTURE, DISTANCE) GROUP BY ALL
            UNION ALL
            SELECT oct.d num, nb.d code, sum(oct.n) votes FROM oct
              JOIN nb USING (AIRLINE, FLIGHT_NUMBER, SCHEDULED_DEPARTURE, DISTANCE) GROUP BY ALL),
        tally AS (SELECT num, code, sum(votes) votes FROM votes GROUP BY ALL),
        ranked AS (
            SELECT *, sum(votes) OVER (PARTITION BY num) total_votes,
                   row_number() OVER (PARTITION BY num ORDER BY votes DESC, code) rk
            FROM tally)
        SELECT num AS numeric_code, code AS iata_code, votes AS supporting_votes,
               total_votes, votes / total_votes AS agreement
        FROM ranked WHERE rk = 1 ORDER BY num
    """).df()


def _distance_match(con: duckdb.DuckDBPyConnection, voted: pd.DataFrame) -> pd.DataFrame:
    """For numbers with no votes, find the airport whose known routes fit best.

    Score 1: October rows whose route (to an identified airport) and exact
    distance were flown by the candidate in another month.
    Score 2 (tie-break): October rows whose airline and flight number were
    also flown on that candidate's route in another month.
    """
    con.register("voted", voted)
    return con.execute("""
        WITH oct_ends AS (
            SELECT ORIGIN_AIRPORT num, DESTINATION_AIRPORT other, DISTANCE, AIRLINE, FLIGHT_NUMBER
            FROM raw_flights WHERE MONTH='10'
            UNION ALL
            SELECT DESTINATION_AIRPORT, ORIGIN_AIRPORT, DISTANCE, AIRLINE, FLIGHT_NUMBER
            FROM raw_flights WHERE MONTH='10'),
        todo AS (
            SELECT e.num, v.iata_code hub, e.DISTANCE, e.AIRLINE, e.FLIGHT_NUMBER, count(*) n
            FROM oct_ends e JOIN voted v ON e.other = v.numeric_code
            WHERE e.num NOT IN (SELECT numeric_code FROM voted)
            GROUP BY ALL),
        known AS (   -- routes flown outside October, in either direction
            SELECT DISTINCT ORIGIN_AIRPORT a, DESTINATION_AIRPORT b, DISTANCE, AIRLINE, FLIGHT_NUMBER
            FROM raw_flights WHERE MONTH <> '10'
            UNION
            SELECT DISTINCT DESTINATION_AIRPORT, ORIGIN_AIRPORT, DISTANCE, AIRLINE, FLIGHT_NUMBER
            FROM raw_flights WHERE MONTH <> '10'),
        known_route AS (SELECT DISTINCT a, b, DISTANCE FROM known),
        total AS (SELECT num, sum(n) rows_total,
                         string_agg(DISTINCT hub || ' ' || DISTANCE || ' mi', '; ') routes
                  FROM todo GROUP BY num),
        route_score AS (
            SELECT t.num, k.a candidate, sum(t.n) rows_route_match
            FROM todo t JOIN known_route k ON k.b = t.hub AND k.DISTANCE = t.DISTANCE
            GROUP BY ALL),
        flight_score AS (
            SELECT t.num, k.a candidate, sum(t.n) rows_flight_match
            FROM (SELECT DISTINCT * FROM todo) t
            JOIN (SELECT DISTINCT a, b, DISTANCE, AIRLINE, FLIGHT_NUMBER FROM known) k
              ON k.b = t.hub AND k.DISTANCE = t.DISTANCE
             AND k.AIRLINE = t.AIRLINE AND k.FLIGHT_NUMBER = t.FLIGHT_NUMBER
            GROUP BY ALL)
        SELECT r.num AS numeric_code, r.candidate AS iata_code, tot.rows_total,
               r.rows_route_match, coalesce(f.rows_flight_match, 0) AS rows_flight_match,
               tot.routes
        FROM route_score r
        JOIN total tot USING (num)
        LEFT JOIN flight_score f USING (num, candidate)
        ORDER BY numeric_code, rows_route_match DESC, rows_flight_match DESC
    """).df()


def build_code_map(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Build, validate and save the numeric-to-IATA airport code map."""
    start = time.time()
    voted = _vote(con)
    voted["method"] = "voting (airline, flight number, scheduled departure, distance vs Sep/Nov)"
    voted["confidence"] = voted["agreement"].map(lambda a: "high" if a >= 0.98 else "medium")
    voted["evidence"] = voted.apply(
        lambda r: f"{r.supporting_votes:,.0f} of {r.total_votes:,.0f} matched flights agree ({r.agreement:.1%})",
        axis=1)

    cands = _distance_match(con, voted[["numeric_code", "iata_code"]])
    # One airport, one number: drop candidates already claimed by voting,
    # but record them so the evidence column shows what was ruled out.
    claimed = cands[cands["iata_code"].isin(voted["iata_code"])]
    ruled_out = claimed.groupby("numeric_code")["iata_code"].agg(lambda c: ", ".join(sorted(c)))
    cands = cands[~cands["iata_code"].isin(voted["iata_code"])].copy()
    picks = []
    for num, grp in cands.groupby("numeric_code"):
        grp = grp.sort_values(["rows_route_match", "rows_flight_match"], ascending=False)
        best = grp.iloc[0]
        runner = grp.iloc[1] if len(grp) > 1 else None
        route_tie = runner is not None and runner.rows_route_match == best.rows_route_match
        coverage = best.rows_route_match / best.rows_total
        if runner is None:
            note = "only candidate"
            if num in ruled_out.index:
                note += f" (also fits: {ruled_out[num]}, already identified by voting)"
        elif not route_tie:
            note = f"next best {runner.iata_code} fits {runner.rows_route_match} rows"
        else:
            note = (f"tied with {runner.iata_code} on distance; flight numbers match "
                    f"{best.rows_flight_match} vs {runner.rows_flight_match} rows")
        confident = coverage >= 0.9 and (not route_tie or best.rows_flight_match > 2 * runner.rows_flight_match)
        picks.append({
            "numeric_code": num, "iata_code": best.iata_code,
            "method": "exact distance to identified airports on routes flown in other months"
                      + (", tie broken by airline and flight number" if route_tie else ""),
            # Very few rows give little evidence, even with one candidate.
            "confidence": ("high" if best.rows_total >= 20 else "medium") if confident else "low",
            "evidence": (f"{best.rows_route_match:.0f} of {best.rows_total:.0f} October flight-ends fit "
                         f"({coverage:.0%}); routes: {best.routes}; {note}"),
        })
    dist = pd.DataFrame(picks)
    code_map = pd.concat([
        voted[["numeric_code", "iata_code", "method", "confidence", "evidence", "agreement"]],
        dist[["numeric_code", "iata_code", "method", "confidence", "evidence"]],
    ], ignore_index=True).sort_values("numeric_code")

    # ---- validation
    october_codes = {r[0] for r in con.execute(
        "SELECT ORIGIN_AIRPORT FROM raw_flights WHERE MONTH='10' UNION "
        "SELECT DESTINATION_AIRPORT FROM raw_flights WHERE MONTH='10'").fetchall()}
    unresolved = october_codes - set(code_map["numeric_code"])
    if unresolved:
        raise ValueError(f"Airport numbers with no code: {sorted(unresolved)}")
    if code_map["numeric_code"].duplicated().any():
        raise ValueError("A number maps to more than one airport: "
                         f"{code_map[code_map.numeric_code.duplicated(keep=False)]}")
    if code_map["iata_code"].duplicated().any():
        raise ValueError("Two numbers map to the same airport")
    known_airports = {r[0] for r in con.execute("SELECT IATA_CODE FROM airports").fetchall()}
    missing = set(code_map["iata_code"]) - known_airports
    if missing:
        raise ValueError(f"Recovered codes not in airports.csv: {missing}")

    code_map.to_csv(config.AIRPORT_CODE_MAP, index=False)
    print(f"[codes] {len(voted)} by voting, {len(dist)} by distance; "
          f"saved {config.AIRPORT_CODE_MAP.name} in {time.time() - start:.1f}s")
    return code_map


def route_check(con: duckdb.DuckDBPyConnection, code_map: pd.DataFrame) -> dict:
    """Share of recovered October flights whose route and distance exist in another month."""
    con.register("code_map", code_map)
    res = con.execute("""
        WITH oct AS (
            SELECT mo.iata_code o, md.iata_code d, f.DISTANCE
            FROM raw_flights f
            JOIN code_map mo ON f.ORIGIN_AIRPORT = mo.numeric_code
            JOIN code_map md ON f.DESTINATION_AIRPORT = md.numeric_code
            WHERE f.MONTH = '10'),
        other AS (SELECT DISTINCT ORIGIN_AIRPORT o, DESTINATION_AIRPORT d, DISTANCE
                  FROM raw_flights WHERE MONTH <> '10')
        SELECT count(*) rows_total,
               count(other.o) rows_route_and_distance_seen,
               count(DISTINCT oct.o || oct.d) routes_total,
               count(DISTINCT CASE WHEN other.o IS NOT NULL THEN oct.o || oct.d END) routes_seen
        FROM oct LEFT JOIN other USING (o, d, DISTANCE)
    """).df().iloc[0].to_dict()
    res = {k: int(v) for k, v in res.items()}
    res["share_rows_seen"] = res["rows_route_and_distance_seen"] / res["rows_total"]
    return res


BTS_LOOKUP = config.ROOT / "data" / "reference" / "bts_L_AIRPORT_ID.csv"
BTS_LOOKUP_URL = "https://www.transtats.bts.gov/Download_Lookup.asp?Y11x72=Y_NVecbeg_VQ"
_STOP_WORDS = {"international", "airport", "regional", "municipal", "field", "county", "the", "of", "and"}


def _words(text: str) -> set:
    """Distinctive lower-case words of a name, for loose name matching."""
    cleaned = "".join(ch if ch.isalnum() else " " for ch in str(text).lower())
    return {w for w in cleaned.split() if len(w) > 2 and w not in _STOP_WORDS}


def bts_cross_check(code_map: pd.DataFrame) -> pd.DataFrame:
    """Compare each recovered code with the official BTS airport ID lookup.

    The BTS file gives 'City, ST: Airport name' for each numeric ID. A code is
    confirmed when the airport names share a distinctive word, or when the
    state and city agree. (BTS names some airports by the city they serve,
    e.g. DCA under Washington, DC, while airports.csv uses Arlington, VA.)
    """
    bts = pd.read_csv(BTS_LOOKUP, dtype=str, encoding="latin-1")   # file is not UTF-8
    airports = pd.read_csv(config.RAW_AIRPORTS, dtype=str)
    merged = (code_map.merge(bts, left_on="numeric_code", right_on="Code", how="left")
                      .merge(airports, left_on="iata_code", right_on="IATA_CODE", how="left"))
    bts_city = merged["Description"].str.split(":").str[0]
    bts_name = merged["Description"].str.split(":").str[1]
    bts_state = merged["Description"].str.extract(r", ([A-Z]{2}):")[0]
    # BTS lists US territories as 'TT'; airports.csv uses GU, AS, PR, VI.
    state_ok = (bts_state == merged["STATE"]) | (bts_state == "TT")
    name_ok = [bool(_words(n) & _words(an)) for n, an in zip(bts_name, merged["AIRPORT"])]
    city_ok = [bool(_words(c) & _words(ac)) for c, ac in zip(bts_city, merged["CITY"])]
    code_map = code_map.copy()
    code_map["bts_description"] = merged["Description"].values
    code_map["bts_check"] = ["confirmed" if n or (s and c) else "check by hand"
                             for n, s, c in zip(name_ok, state_ok, city_ok)]
    return code_map
