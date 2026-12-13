"""Writes the small, hand-checkable CSV fixtures used by every SQL test."""
import csv
from datetime import date, timedelta
from pathlib import Path

OLD_HEADER = ("id,report_date,state_name,state_code,district_name,district_code,market_center,"
              "market_code,latitude,longitude,commodity_type,commodity_name,variety,origin,"
              "arrival_quantity,arrivals_unit,min_price,max_price,modal_price,price_unit").split(",")
NEW_HEADER = ("id,date,state_name,state_code,district_name,district_code,market_center_name,"
              "market_center_code,category,year_of_establishment,latitude,longitude,commodity_name,"
              "commodity_id,variety,grade,arrival_quantity,arrival_units,min_price,max_price,"
              "modal_price,price_unit").split(",")

MH = ("Maharashtra", 27)
# key -> (state, district name, district code, market name, market code, lat, lon)
OLD_MANDIS = {
    "A": (*MH, "Nashik", 516, "Alpha", 10001, 20.0, 74.0),
    "B": (*MH, "Oldpur", 999, "Beta", 10002, 20.0, 74.5),
    "C": (*MH, "Nashik", 516, "Gamma", 10003, 20.0, 75.5),
    "E": ("Karnataka", 29, "Belagavi", 555, "Echo", 10005, 16.0, 74.5),
    # F1/F2: the same physical mandi under two old codes (same state, district, name)
    "F1": (*MH, "Nashik", 516, "Zulu", 10006, 25.0, 80.0),
    "F2": (*MH, "Nashik", 516, "Zulu", 10007, 25.0, 80.0),
    # Y1/Y2: same name in two DIFFERENT districts -> two mandis
    "Y1": (*MH, "Nashik", 516, "Yankee", 10008, 21.0, 74.0),
    "Y2": (*MH, "Pune", 521, "Yankee", 10009, 18.5, 73.8),
    # K: an F&V mandi in the old file; the new file has both "Kilo Apmc" and "Kilo(F&V) Apmc"
    "K": (*MH, "Nashik", 516, "Kilo (F&V)", 10010, 22.0, 75.0),
}
NEW_MANDIS = {
    "A": (*MH, "Nashik", 516, "Alpha Apmc", 1001, "", ""),
    "B": (*MH, "Nashik", 516, "Beta APMC", 1002, 20.0, 74.5),
    "C": (*MH, "Nashik", 516, "Gamma", 1003, 20.0, 75.5),
    "D": (*MH, "Nashik", 516, "Delta Market Yard", 1004, "", ""),
    "F": (*MH, "Nashik", 516, "Zulu Apmc", 1006, "", ""),
    "K1": (*MH, "Nashik", 516, "Kilo Apmc", 1007, "", ""),
    "K2": (*MH, "Nashik", 516, "Kilo(F&V) Apmc", 1008, "", ""),
}
COMMODITY_ID = {"Onion": 1, "Tomato": 2, "Potato": 3, "Wheat": 4}


def _old_row(i, mandi, d, modal, *, commodity="Onion", variety="Red", arrival=1,
             lo=None, hi=None, price_unit="Rs/Quintal", arr_unit="Tonnes"):
    st, sc, dn, dc, mn, mc, lat, lon = OLD_MANDIS[mandi]
    lo = modal - 100 if lo is None else lo
    hi = modal + 100 if hi is None else hi
    return [i, d.isoformat(), st, sc, dn, dc, mn, mc, lat, lon, "Vegetables", commodity,
            variety, "", arrival, arr_unit, lo, hi, modal, price_unit]


def _new_row(i, mandi, d, modal, *, commodity="Onion", variety="Red", grade="Faq", arrival=10,
             lo=None, hi=None, price_unit="Rs./Quintal", arr_unit="Metric Tonnes"):
    st, sc, dn, dc, mn, mc, lat, lon = NEW_MANDIS[mandi]
    lo = modal - 100 if lo is None else lo
    hi = modal + 100 if hi is None else hi
    return [i, d.isoformat(), st, sc, dn, dc, mn, mc, "APMC", 1970, lat, lon, commodity,
            COMMODITY_ID[commodity], variety, grade, arrival, arr_unit, lo, hi, modal, price_unit]


def _old_specs():
    # O1: A, Onion/Red, 15th of every month 2024-01 .. 2025-10
    for y in (2024, 2025):
        for m in range(1, 13):
            if y == 2025 and m > 10:
                break
            base = 1000 + 100 * m
            yield ("A", date(y, m, 15), base if y == 2024 else round(1.1 * base), {})
    yield ("E", date(2025, 7, 15), 2000, {"arrival": 3})                       # O2
    yield ("B", date(2025, 10, 20), 2000, {})                                   # O3
    yield ("C", date(2025, 10, 20), 2100, {})                                   # O4
    yield ("A", date(2025, 10, 20), 1900, {"price_unit": "Rs/Number", "arr_unit": "Nos"})  # O5
    yield ("A", date(2025, 10, 21), 0, {"lo": 0, "hi": 0})                      # O6
    yield ("A", date(2025, 10, 22), 1500, {"lo": 2000, "hi": 1000})             # O7
    pot = {"commodity": "Potato", "variety": "Jyoti"}
    # O8: Zulu under two old codes. F1 has 3 rows (the representative), F2 has 2; the
    # 2025-10-20 key collides (F1 wins by lowest source row id).
    yield ("F1", date(2025, 10, 18), 1500, pot)
    yield ("F1", date(2025, 10, 19), 1510, pot)
    yield ("F1", date(2025, 10, 20), 1520, pot)
    yield ("F2", date(2025, 10, 20), 1520, pot)
    yield ("F2", date(2025, 10, 21), 1530, pot)
    # O9: Yankee in two districts, one row each
    yield ("Y1", date(2025, 10, 20), 1600, pot)
    yield ("Y2", date(2025, 10, 20), 1700, pot)
    # O10: Kilo (F&V), one row (an old group that two new mandis claim by normalised name)
    yield ("K", date(2025, 10, 20), 1400, pot)


def _new_specs():
    may = [date(2026, 5, d) for d in range(1, 32)]
    for d in may:                                                               # N1
        for k, p in (("A", 2000), ("B", 2300), ("C", 2600)):
            yield (k, d, p, {})
    yield ("D", date(2026, 5, 31), 2500, {})                                    # N2
    yield ("A", date(2026, 5, 31), 1500, {"grade": "Local", "arrival": 50})     # N3
    yield ("A", date(2026, 5, 31), 2000, {})                                    # N4 duplicate of N1
    yield ("B", date(2026, 5, 20), 230000,
           {"variety": "White", "lo": 229000, "hi": 231000})                    # N5
    tom = {"commodity": "Tomato", "variety": "Local"}
    for d in may[:30]:                                                          # N6
        yield ("A", d, 1000 if d.day % 2 else 1100, tom)
    yield ("A", date(2026, 5, 31), 1400, tom)
    for d in may[24:30]:                                                        # N7
        yield ("B", d, 1000, tom)
    yield ("B", date(2026, 5, 31), 3000, tom)
    for d in may[:30]:                                                          # N8
        yield ("C", d, 1200, tom)
    yield ("C", date(2026, 5, 31), 1500, tom)
    pot = {"commodity": "Potato", "variety": "Jyoti"}
    yield ("A", date(2026, 5, 10), 1800, pot)                                   # N9
    yield ("B", date(2026, 5, 31), 1700, pot)
    yield ("C", date(2026, 5, 31), 1900, pot)
    yield ("F", date(2026, 5, 1), 1550, pot)                                    # N11: Zulu Apmc
    # N12: mandi D, Potato/Pukhraj in April 2026 (outside every analytics window).
    # 11 positive arrivals of 10 t plus one of 1000 t (> 20x the median 10) -> that arrival is nulled.
    pk = {"commodity": "Potato", "variety": "Pukhraj"}
    for d in range(1, 11):
        yield ("D", date(2026, 4, d), 1400 + d, pk)
    yield ("D", date(2026, 4, 11), 1411, {**pk, "arrival": 1000})               # implausible arrival
    # N13: mandi F (Zulu Apmc), Tomato/Hybrid: 7 positive arrivals (< 10), so the national Tomato median (10 t,
    # cap 200 t) applies: exactly 200 is kept (strict >), 150 is kept, 1000 is nulled.
    th = {"commodity": "Tomato", "variety": "Hybrid"}
    for d in range(1, 5):
        yield ("F", date(2026, 4, d), 900 + d, th)
    yield ("F", date(2026, 4, 5), 905, {**th, "arrival": 200})                  # exactly 20x: kept
    yield ("F", date(2026, 4, 6), 906, {**th, "arrival": 1000})                 # nulled
    yield ("F", date(2026, 4, 7), 907, {**th, "arrival": 150})                  # below cap: kept
    # N14: mandi D, Tomato/Cherry: exactly 10 positive arrivals, so the pair's OWN rule applies:
    # nine of 1 t (median 1, cap 20) and one of 30 t -> nulled (the national cap of 200 would keep it).
    tc = {"commodity": "Tomato", "variety": "Cherry"}
    for d in range(1, 10):
        yield ("D", date(2026, 4, d), 800 + d, {**tc, "arrival": 1})
    yield ("D", date(2026, 4, 10), 810, {**tc, "arrival": 30})
    yield ("A", date(2026, 5, 31), 300,                                         # N10
           {"commodity": "Wheat", "variety": "Lokwan", "price_unit": "Rs./Bundle",
            "arr_unit": "Bundle"})


def _extra_new_specs():
    # N15: Kilo Apmc and Kilo(F&V) Apmc, one April row each (outside every analytics window)
    pk = {"commodity": "Potato", "variety": "Pukhraj"}
    yield ("K1", date(2026, 4, 2), 1450, pk)
    yield ("K2", date(2026, 4, 2), 1460, pk)


def _rows(specs, make):
    return [make(i, k, d, p, **kw) for i, (k, d, p, kw) in enumerate(specs, start=1)]


OLD_ROWS = _rows(_old_specs(), _old_row)
NEW_ROWS = _rows(list(_new_specs()) + list(_extra_new_specs()), _new_row)
FIXTURE_OLD_ROWS = len(OLD_ROWS)
FIXTURE_NEW_ROWS = len(NEW_ROWS)


def _write(path: Path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_fixtures(dir: Path) -> tuple[Path, Path]:
    """Write old_fixture.csv and new_fixture.csv into `dir`; return their paths."""
    dir = Path(dir)
    dir.mkdir(parents=True, exist_ok=True)
    old, new = dir / "old_fixture.csv", dir / "new_fixture.csv"
    _write(old, OLD_HEADER, OLD_ROWS)
    _write(new, NEW_HEADER, NEW_ROWS)
    return old, new
