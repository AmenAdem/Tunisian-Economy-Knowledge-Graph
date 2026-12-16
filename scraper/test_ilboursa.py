"""Offline checks for the ilboursa parsers. Run: scraper/.venv/bin/python scraper/test_ilboursa.py"""

from ilboursa import num, parse_leaders, parse_list_date, parse_shareholders

assert num("2 882 600") == 2882600
assert num("9,78%") == 9.78
assert num("4 626 MTND") == 4626
assert num("-29,50%") == -29.5
assert num("-") is None and num("") is None and num(None) is None

assert parse_shareholders("Groupe Mabrouk*38,75;Public sur la place de Tunis*28,27;") == [
    {"holder": "Groupe Mabrouk", "pct": 38.75},
    {"holder": "Public sur la place de Tunis", "pct": 28.27},
]
assert parse_shareholders("A*B Holding*5,69") == [{"holder": "A*B Holding", "pct": 5.69}]  # split on last '*'

assert parse_leaders(" Président : Mr Ahmed Bouzguenda\nDirecteur Général : Mr Mahjoub Langar") == [
    {"role": "Président", "name": "Mr Ahmed Bouzguenda"},
    {"role": "Directeur Général", "name": "Mr Mahjoub Langar"},
]

assert parse_list_date("03/09/26 08:17").isoformat() == "2026-09-03T08:17:00+01:00"
print("ok")
