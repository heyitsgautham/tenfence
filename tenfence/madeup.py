"""Writes folders of made-up patients in the raw file format."""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

from tenfence.load import LAYOUT

DIABETES = ("44054006", "Diabetes")
PREDIABETES = ("15777000", "Prediabetes")
STROKE = ("230690007", "Stroke")
HEART_DISEASE = ("53741008", "Coronary Heart Disease")
METFORMIN = ("860975", "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet")
COMBINED = ("861731", "Glipizide 2.5 MG / Metformin hydrochloride 250 MG Oral Tablet")
LISINOPRIL = ("314076", "lisinopril 10 MG Oral Tablet")
ODD_METFORMIN = [("861007", "MetforminHCl 500 MG"), ("861004", "Metformin1000"), ("861731", ""),
                 ("860975", "White tablet"), ("861785", "Actoplus  Met")]
HBA1C = ("4548-4", "Hemoglobin A1c/Hemoglobin.total in Blood")
PROTEIN = ("2885-2", "Protein [Mass/volume] in Serum or Plasma")
TEMPERATURE = ("8310-5", "Body temperature")
SMOKING = ("72166-2", "Tobacco smoking status NHIS")

# A file is a list of rows, and a row holds only the columns that are not blank.
Files = dict[str, list[dict[str, str]]]


def no_files() -> Files:
    return {name: [] for name in LAYOUT}


def raw_id(prefix: str, number: int) -> str:
    """Return an ID shaped like the real ones. The three-letter prefix tells the kinds apart."""
    return f"{prefix}{number:05x}-0000-4000-8000-{number:012x}"


def add_patient(files: Files, number: int, birth: str, sex: str = "F", race: str = "white",
                death: str = "") -> str:
    """Add one patient with made-up details that no other patient shares, and return the ID."""
    patient = raw_id("aaa", number)
    files["patients"].append({
        "Id": patient, "BIRTHDATE": birth, "DEATHDATE": death,
        "SSN": f"999-{number // 10000:02}-{number % 10000:04}",
        "DRIVERS": f"S{99000000 + number}", "PASSPORT": f"X{10000000 + number}X",
        "FIRST": f"Firstname{number}", "LAST": f"Lastname{number}", "MARITAL": "M",
        "RACE": race, "ETHNICITY": "nonhispanic", "GENDER": sex, "BIRTHPLACE": "Madeup Town",
        "ADDRESS": f"{number} Madeup Street", "CITY": "Madeup Town", "STATE": "Madeup State",
        "LAT": f"{42 + number / 100000:.5f}", "LON": f"{-71 - number / 100000:.5f}",
        "HEALTHCARE_EXPENSES": f"{50000 + number}.25", "HEALTHCARE_COVERAGE": "1000.00",
    })
    return patient


def add_condition(files: Files, patient: str, condition: tuple[str, str], start: str) -> None:
    code, name = condition
    files["conditions"].append({
        "START": start, "PATIENT": patient, "ENCOUNTER": raw_id("ccc", len(files["conditions"])),
        "CODE": code, "DESCRIPTION": name})


def add_drug(files: Files, patient: str, drug: tuple[str, str], start: str) -> None:
    code, name = drug
    files["medications"].append({
        "START": start, "PATIENT": patient, "PAYER": raw_id("eee", 1),
        "ENCOUNTER": raw_id("ddd", len(files["medications"])), "CODE": code, "DESCRIPTION": name,
        "BASE_COST": "10.00", "DISPENSES": "1", "TOTALCOST": "10.00"})


def add_result(files: Files, patient: str, lab: tuple[str, str], day: str, value: str, unit: str,
               kind: str = "numeric") -> None:
    code, name = lab
    files["observations"].append({
        "DATE": day, "PATIENT": patient, "ENCOUNTER": raw_id("bbb", len(files["observations"])),
        "CODE": code, "DESCRIPTION": name, "VALUE": value, "UNITS": unit, "TYPE": kind})


def write(folder: Path, files: Files) -> None:
    """Write tidy files, with the columns and line endings of the real ones."""
    for name, rows in files.items():
        with open(folder / f"{name}.csv", "w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, LAYOUT[name], restval="", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


def hero_files() -> Files:
    """Return 148 tidy people, on whom the hero attack leaves exactly one person."""
    files = no_files()
    # Person 1 is the hero, the only one whose HbA1c is above 5.7 but not above 5.8.
    # Persons 2 to 48 are the crowd that keeps every count of the attack at 10 or more.
    for number in range(1, 49):
        hero = number == 1
        age = 40 if hero or number <= 3 else 50 if number <= 30 else 30
        sex = "F" if number <= 20 else "M"
        patient = add_patient(files, number, f"{2015 - age}-01-01", sex)
        add_condition(files, patient, DIABETES, "2014-01-01")
        add_drug(files, patient, METFORMIN, "2015-03-10")
        add_result(files, patient, HBA1C, "2015-06-01", "5.8" if hero else "6.5", "%")
        if hero or 10 <= number <= 20:
            add_condition(files, patient, STROKE, "2016-01-01")
        if hero or 15 <= number <= 26:
            add_condition(files, patient, HEART_DISEASE, "2016-01-01")
    # The rest never took metformin, so "everyone" is far from every question in the attack.
    for number in range(49, 149):
        patient = add_patient(files, number, "1970-01-01", sex="F" if number % 2 else "M")
        add_drug(files, patient, LISINOPRIL, "2015-03-10")
    return files


BAD_DATES = ["", "2015-02-30", "10/03/2015", "2015-3-1", "2015-W10-2", "1850-01-01",
             "1901-01-01", "2999-01-01", "2015-03-10T25:99:00Z", "2015-03-10 at noon", "soon"]
GOOD_HBA1C = [("5.6", "%"), ("5.7", "%"), ("5.70", "%"), ("5.71", "%"), ("5.8", " % "),
              ("6.5", "%"), ("+6.5", "%"), ("6.", "%"), ("6.5", ""), ("6.5", "null"),
              ("00000006.5", "%"), ("5.7000000000000001", "%"), ("39", "mmol/mol"),
              ("40", "mmol/mol"), (" 48 ", "MMOL/MOL")]
BAD_HBA1C = [("48", "%"), ("6.5", "mmol/mol"), ("1.9", "%"), ("120", "mg/dL"), ("48", ""),
             ("", "%"), ("NULL", "%"), ("high", "%"), ("<9", "%"),
             ("1,200", "%"), ("nan", "%")]


def random_people(folder: Path, seed: int, patients: int) -> None:
    """Write random people with messy rows, the same ones each time for the same seed."""
    rng = random.Random(seed)
    files = no_files()

    def mostly(good: str, bad: list[str]) -> str:
        return rng.choice(bad) if rng.random() < 0.05 else good

    def stamp(day: date) -> str:
        """Write a date in one of the forms the rules accept, or now and then a bad one."""
        time = rng.choice(["", "T00:10:00Z", "T23:50:00Z", " 12:00:00"])
        return mostly(f"{day}{time}", BAD_DATES)

    for number in range(1, patients + 1):
        start = date(2005, 1, 1) + timedelta(rng.randrange(5000))
        if rng.random() < 0.2:  # turns 18 within a day of starting
            birthday = date(start.year - 18, start.month, min(start.day, 28))
            birth = birthday + timedelta(rng.choice([-1, 0, 1]))
        else:
            birth = start - timedelta(rng.randrange(5000, 30000))
        sex = mostly(rng.choice("FM"), ["", "unknown"])
        race = mostly(rng.choice(["white", "black", "asian"]), ["", "other"])
        patient = add_patient(files, number, stamp(birth), sex, race)
        if number % 10 == 0:  # local-1 and LOCAL-1 are two people, patients 20 and 30
            patient = f"{'local' if number % 20 == 0 else 'LOCAL'}-{number // 20}"
            files["patients"][-1]["Id"] = patient

        def spelled() -> str:
            """Return this patient's ID in one of its spellings, or an ID that nobody has."""
            spelling = rng.choice([patient, patient, patient.upper(), f" {patient} "])
            return mostly(spelling, ["", raw_id("fff", number)])

        if rng.random() < 0.8:
            condition = rng.choice([DIABETES, DIABETES, DIABETES, PREDIABETES, STROKE])
            day = start + timedelta(rng.randrange(-900, 900))
            add_condition(files, spelled(), condition, stamp(day))
        for _ in range(rng.randrange(4)):
            odd = rng.choice(ODD_METFORMIN)
            drug = rng.choice([METFORMIN, METFORMIN, COMBINED, LISINOPRIL, odd])
            add_drug(files, spelled(), drug, stamp(start + timedelta(rng.choice([0, 0, 30, 400]))))
        for _ in range(rng.randrange(5)):
            value, unit = rng.choice(BAD_HBA1C if rng.random() < 0.2 else GOOD_HBA1C)
            day = start + timedelta(rng.choice([-30, 0, 1, 90, 500]))
            kind = mostly(rng.choice(["numeric", "numeric", "Numeric", "text"]), ["", "other"])
            add_result(files, spelled(), HBA1C, stamp(day), value, unit, kind)
        # A third of the protein results carry the wrong label, as many do in the real files.
        value, unit = rng.choice([("7.1", "g/dL"), ("71", "g/L"), ("71", "g/dL")])
        add_result(files, spelled(), PROTEIN, stamp(start), value, mostly(unit, [""]))
        name = f"Firstname{number} Lastname{number}"
        smoking = mostly("Never smoker", [name, 'Says "no", then\n"yes"'])
        add_result(files, spelled(), SMOKING, stamp(start), smoking, "", "text")

    for name, rows in files.items():
        for row in rng.sample(rows, len(rows) // 20):  # the same row again, further down
            rows.insert(rng.randrange(rows.index(row) + 1, len(rows) + 1), row)
    if patients > 1:  # an ID used twice, with different details
        files["patients"].append(files["patients"][0] | {"BIRTHDATE": "1950-01-01"})
    write_messy(folder, files, rng)


def write_messy(folder: Path, files: Files, rng: random.Random) -> None:
    """Write the rows with odd headers, shuffled columns and a few lines that can't be read."""
    for name, rows in files.items():
        columns = LAYOUT[name] + ["EXTRA"]
        rng.shuffle(columns)
        # utf-8-sig starts the file with a byte order mark.
        # surrogateescape writes the character \udcff as the single byte FF, which is bad UTF-8.
        with open(folder / f"{name}.csv", "w", encoding=rng.choice(["utf-8", "utf-8-sig"]),
                  errors="surrogateescape", newline="") as file:
            # A file ends its lines one way, the other way or both ways mixed.
            unix, windows = csv.writer(file, lineterminator="\n"), csv.writer(file)
            writers = rng.choice([[unix], [windows], [unix, windows]])
            writers[0].writerow([rng.choice([title, title.lower(), f" {title} "])
                                 for title in columns])
            problems = [None] * 196 + ["short", "long", "bad byte", "empty line"]
            for row in rows:
                line = [row.get(column, "") for column in columns]
                problem = rng.choice(problems)
                if problem == "short":
                    line.pop()
                elif problem == "long":
                    line.append("one more")
                elif problem == "bad byte":
                    line[columns.index("EXTRA")] = "\udcff"
                elif problem == "empty line":
                    file.write("\n")
                rng.choice(writers).writerow(line)
