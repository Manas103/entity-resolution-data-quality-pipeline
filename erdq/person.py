"""Generates the true, unobserved person registry (customer master data)
and the four source systems that each ship a corrupted, partial view of it.

Parallel to entities.py + sources.py, but for people instead of
facilities: a loyalty-program system, a customer-support system, a
customer-survey system, and a warranty-registration system each see the
same underlying customer through their own identifier scheme,
name-spelling convention, and field set. None of the four feeds captures
every field a person has; a loyalty signup has no reason to record a date
of birth, a short survey form has no reason to ask for a phone number.
That structural sparsity is not corruption, it is what four independently
built customer systems look like, and it is why held-field resolution
(erdq/person_held_resolution.py) exists instead of a merge-to-one-value
publish step: there is frequently nothing to reconcile a field against,
only one source that ever saw it.

All names, phone numbers, and dates of birth generated here are entirely
fabricated by this module's RNG; no real person's data appears anywhere
in this repository.
"""

from __future__ import annotations

import random
from datetime import date

import pandas as pd

from erdq.sources import _ocr_typo, _transpose_typo

# 177 first names x 136 last names = 24,072 combinations. Originally 36x36
# (1,296 combinations); expanded after the full 200,000-record benchmark
# measured 0.06% precision with the smaller pool, driven almost entirely by
# genuinely distinct people who share a full name and birth decade by
# construction, not by a matching defect. See DESIGN.md (person profile,
# findings) for the measurement that forced this and the math behind why
# 36x36 was the actual root cause. A 300-
# person test sample (tests/test_person_matching_oracle.py) still sees
# occasional same-name collisions at this pool size, which is realistic:
# even a much larger name pool does not make two different "John Smith"s
# impossible, it makes them rare enough that blocking's other keys (birth
# decade, phone) can usually still tell them apart.
PERSON_FIRST_NAMES = [
    "Tyler", "Brianna", "Marcus", "Destiny", "Jordan", "Alyssa", "Trevor",
    "Kayla", "Devon", "Brittany", "Cody", "Vanessa", "Shawn", "Courtney",
    "Dominic", "Erica", "Xavier", "Monique", "Blake", "Tasha", "Reggie",
    "Chelsea", "Malik", "Danielle", "Corey", "Whitney", "Jared", "Stacy",
    "Terrence", "Jasmine", "Wesley", "Kendra", "Antoine", "Paige", "Darius",
    "Renee", "Austin", "Megan", "Derek", "Kimberly", "Isaiah", "Amber",
    "Nathaniel", "Crystal", "Julian", "Tiffany", "Elijah", "Samantha",
    "Ryan", "Amanda", "Brandon", "Ashley", "Justin", "Nicole", "Kevin",
    "Stephanie", "Anthony", "Rachel", "Andre", "Priscilla", "Miguel",
    "Alicia", "Omar", "Latoya", "Sabrina", "Curtis", "Yolanda", "Desmond",
    "Angela", "Lamar", "Tanya", "Bryce", "Kelsey", "Preston", "Rebecca",
    "Gavin", "Heather", "Colton", "Melissa", "Tristan", "Jenna", "Aaron",
    "Lindsey", "Caleb", "Katrina", "Ethan", "Sierra", "Mason", "Alexis",
    "Hunter", "Morgan", "Cole", "Savannah", "Dylan", "Autumn", "Logan",
    "Bethany", "Nolan", "Sydney", "Grant", "Brooke", "Landon", "Payton",
    "Owen", "Kayleigh", "Spencer", "Delaney", "Marquis", "Shanice",
    "Deshawn", "Latasha", "Jamal", "Keisha", "Tyrell", "Nia", "Rashad",
    "Imani", "Terrell", "Ebony", "Darnell", "Simone", "Cedric", "Aaliyah",
    "Demarco", "Precious", "Jerome", "Shantel", "Maurice", "Latisha",
    "Rodney", "Chante", "Kareem", "Yvette", "Damon", "Sharonda", "Anwar",
    "Latrice", "Julius", "Roshanda", "Wendell", "Tamika", "Percy", "Shanae",
    "Emilio", "Valeria", "Santiago", "Camila", "Mateo", "Ximena", "Diego",
    "Fernanda", "Alejandro", "Gabriela", "Rafael", "Isabela", "Sergio",
    "Marisol", "Ricardo", "Yesenia", "Eduardo", "Carolina", "Ramon",
    "Guadalupe", "Andres", "Esperanza", "Ignacio", "Rosalinda", "Manuel",
    "Consuelo", "Salvador", "Alejandra", "Cesar", "Adriana", "Hector",
    "Beatriz", "Armando", "Dolores",
]

PERSON_LAST_NAMES = [
    "Harmon", "Castillo", "Fitzgerald", "Ochoa", "Blevins", "Nakamura",
    "Sorensen", "Delacruz", "Whitfield", "Abernathy", "Kowalski", "Mercer",
    "Padilla", "Solano", "Tran", "Villareal", "Okafor", "Mattingly",
    "Bracken", "Devereaux", "Sandoval", "Winslow", "Cortez", "Halversen",
    "Ibarra", "Kessler", "Lindqvist", "Marchetti", "Novak", "Okonkwo",
    "Pruitt", "Quintero", "Rutledge", "Salazar", "Tibbetts", "Voss",
    "Anderson", "Baxter", "Chandler", "Donovan", "Ellison", "Fairbanks",
    "Gallagher", "Hutchins", "Ingram", "Jenkins", "Kirkland", "Lancaster",
    "Mosley", "Nunez", "Osborne", "Pemberton", "Radcliffe", "Stanton",
    "Thorne", "Underwood", "Valdez", "Whitmore", "Yancey", "Zimmerman",
    "Ashworth", "Blackwood", "Crenshaw", "Draper", "Eastman", "Fenwick",
    "Garrison", "Holloway", "Isley", "Jernigan", "Kingsley", "Larkspur",
    "Montague", "Norwood", "Overby", "Prescott", "Quigley", "Ravenscroft",
    "Stallworth", "Tillman", "Upshaw", "Vandergriff", "Wexford", "Ashby",
    "Brightwater", "Culpepper", "Dunmore", "Everhart", "Farrow",
    "Gladstone", "Heathcote", "Ivory", "Jorgensen", "Kilbride", "Lockridge",
    "Mabry", "Nightingale", "Ormsby", "Pettibone", "Quarles", "Ridgeway",
    "Sutherland", "Thackeray", "Underhill", "Vanhorn", "Wallingford",
    "Xiong", "Yardley", "Zellweger", "Amaro", "Benavidez", "Carranza",
    "Delvalle", "Escamilla", "Figueroa", "Guerrero", "Hinojosa",
    "Izaguirre", "Jaramillo", "Loera", "Munoz", "Navarrete", "Orellana",
    "Palacios", "Quezada", "Rivas", "Saldivar", "Trevino", "Urias",
    "Valenzuela", "Wenceslao", "Ybarra", "Zaragoza", "Amador", "Bautista",
    "Contreras",
]

# the four customer source systems this profile resolves person
# identities across, each with its own identifier scheme and field set
PERSON_SOURCE_SYSTEMS = ["loyalty", "support", "survey", "warranty"]

# per-system record counts, fixed so the total is exactly 200,000, the same
# total as the facility dataset, so the two profiles run at the same scale
PERSON_SOURCE_RECORD_COUNTS = {
    "loyalty": 70_000,
    "support": 60_000,
    "survey": 40_000,
    "warranty": 30_000,
}
assert sum(PERSON_SOURCE_RECORD_COUNTS.values()) == 200_000

N_PEOPLE = 50_000

# the fixed date every age/birth-year figure in this module is computed
# against. Fixed and in the past, not wall-clock "today", so a generated
# dataset is exactly reproducible on any machine, on any date; intentionally
# defined independently of erdq.contacts.AS_OF (same calendar date, chosen
# to keep person.py, a generation module, free of a dependency on the
# governance layer, the same independence entities.py keeps from
# contacts.py).
AGE_REFERENCE_DATE = date(2026, 6, 15)

# the unit each source feed's own field declares for its numeric age
# figure: some feeds capture a self-reported age in years, others (a
# survey's age band, a warranty form's birth-year field) retain only a
# birth year, a real and common data-minimization practice. This is metadata the matcher and the drift detector are allowed
# to know, the identical role erdq.reference.UNIT_CONVENTION plays for the
# facility side's storage_capacity/max_payload.
DECLARED_AGE_UNIT = {
    "loyalty": "age_years",
    "support": "age_years",
    "survey": "birth_year",
    "warranty": "birth_year",
}


def _age_years(dob: date, as_of: date = AGE_REFERENCE_DATE) -> int:
    return as_of.year - dob.year - ((as_of.month, as_of.day) < (dob.month, dob.day))


def generate_people(n: int, seed: int) -> pd.DataFrame:
    """Builds n true, distinct person identities.

    Each has a canonical first/last name, a true date of birth, and a true
    10-digit phone number, all fabricated. Ages are drawn uniformly between
    18 and 85 as of AGE_REFERENCE_DATE, an adult customer population.
    This is the single truth every source feed's record is a corrupted,
    partial view of, the same role entities.py plays for facilities.
    """
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        first = rng.choice(PERSON_FIRST_NAMES)
        last = rng.choice(PERSON_LAST_NAMES)
        age = rng.randint(18, 85)
        birth_year = AGE_REFERENCE_DATE.year - age
        birth_month = rng.randint(1, 12)
        birth_day = rng.randint(1, 28)  # avoids month-length edge cases; a generator simplification, not a corruption model
        dob = date(birth_year, birth_month, birth_day)
        phone = (
            f"{rng.randint(2, 9)}{rng.randint(0, 9)}{rng.randint(0, 9)}"
            f"{rng.randint(2, 9)}{rng.randint(0, 9)}{rng.randint(0, 9)}"
            f"{rng.randint(0, 9)}{rng.randint(0, 9)}{rng.randint(0, 9)}{rng.randint(0, 9)}"
        )
        rows.append(
            {
                "entity_id": f"PER-{i:06d}",
                "first_name": first,
                "last_name": last,
                "dob": dob,
                "phone": phone,
            }
        )
    return pd.DataFrame(rows)


def build_loyalty_records(people: pd.DataFrame, n: int, rng: random.Random) -> pd.DataFrame:
    """Loyalty-program system: member ID, full name, phone as '(NPA) NXX-XXXX'."""
    ids = list(range(len(people)))
    picks = rng.choices(ids, k=n)
    rows = []
    for seq, idx in enumerate(picks):
        o = people.iloc[idx]
        name = _ocr_typo(f"{o.first_name} {o.last_name}", rng, rate=0.05)
        phone = f"({o.phone[0:3]}) {o.phone[3:6]}-{o.phone[6:10]}"
        age_true = _age_years(o.dob)
        # member-declared age at enrollment, occasionally a year off
        reported_age = float(max(18, age_true + rng.choice([-1, 0, 0, 0, 1])))
        rows.append(
            {
                "person_id": f"LOY-{seq:07d}",
                "name": name,
                "phone": phone,
                "date_of_birth": "",
                "reported_age": reported_age,
                "entity_id": o.entity_id,
            }
        )
    return pd.DataFrame(rows)


def build_support_records(people: pd.DataFrame, n: int, rng: random.Random) -> pd.DataFrame:
    """Customer-support system: ticket-contact ID, 'Last, First' name
    (sometimes with a truncated first name, a rushed-manual-entry pattern),
    date of birth as MM/DD/YYYY (sometimes blank, sometimes transposed)."""
    ids = list(range(len(people)))
    picks = rng.choices(ids, k=n)
    rows = []
    for seq, idx in enumerate(picks):
        o = people.iloc[idx]
        first = o.first_name
        if rng.random() < 0.15:
            first = first[: rng.randint(3, 4)]
        name = f"{o.last_name}, {first}"

        if rng.random() < 0.05:
            dob_str = ""
        else:
            dob_str = o.dob.strftime("%m/%d/%Y")
            if rng.random() < 0.05:
                dob_str = _transpose_typo(dob_str, rng)

        age_true = _age_years(o.dob)
        reported_age = float(max(18, age_true + rng.choice([-1, 0, 0, 0, 1])))
        rows.append(
            {
                "person_id": f"SUP-{seq:06d}",
                "name": name,
                "phone": "",
                "date_of_birth": dob_str,
                "reported_age": reported_age,
                "entity_id": o.entity_id,
            }
        )
    return pd.DataFrame(rows)


def build_survey_records(people: pd.DataFrame, n: int, rng: random.Random) -> pd.DataFrame:
    """Customer-survey system: response ID, severely partial name (first
    initial plus last name, sometimes last name only), no phone or DOB,
    and a coarse birth year derived from an age-band answer instead."""
    ids = list(range(len(people)))
    picks = rng.choices(ids, k=n)
    rows = []
    for seq, idx in enumerate(picks):
        o = people.iloc[idx]
        last = o.last_name.upper()
        if rng.random() < 0.2:
            last = last[:6]
        if rng.random() < 0.1:
            name = last
        else:
            name = f"{o.first_name[0].upper()} {last}"

        birth_year_true = o.dob.year
        # an age-band midpoint, coarser than an enrollment-declared age
        reported_age = float(birth_year_true + rng.randint(-4, 4))
        rows.append(
            {
                "person_id": f"SVY-{seq:08d}",
                "name": name,
                "phone": "",
                "date_of_birth": "",
                "reported_age": reported_age,
                "entity_id": o.entity_id,
            }
        )
    return pd.DataFrame(rows)


def build_warranty_records(people: pd.DataFrame, n: int, rng: random.Random) -> pd.DataFrame:
    """Warranty-registration system: registration ID, name (occasional
    manual-entry transposition typo), phone as 'XXX.XXX.XXXX' (a different
    punctuation convention than the loyalty system, sometimes withheld)."""
    ids = list(range(len(people)))
    picks = rng.choices(ids, k=n)
    rows = []
    for seq, idx in enumerate(picks):
        o = people.iloc[idx]
        name = f"{o.first_name} {o.last_name}"
        if rng.random() < 0.08:
            name = _transpose_typo(name, rng)

        if rng.random() < 0.05:
            phone = ""
        else:
            phone = f"{o.phone[0:3]}.{o.phone[3:6]}.{o.phone[6:10]}"

        birth_year_true = o.dob.year
        # birth year typed into the registration form, sometimes off by a year or two
        reported_age = float(birth_year_true + rng.randint(-2, 2))
        rows.append(
            {
                "person_id": f"WAR-{seq:09d}",
                "name": name,
                "phone": phone,
                "date_of_birth": "",
                "reported_age": reported_age,
                "entity_id": o.entity_id,
            }
        )
    return pd.DataFrame(rows)


BUILDERS = {
    "loyalty": build_loyalty_records,
    "support": build_support_records,
    "survey": build_survey_records,
    "warranty": build_warranty_records,
}


def generate_person_dataset(seed: int = 20260601) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Orchestrates generate_people() + BUILDERS into one evaluation set,
    the person-side analog of erdq.generator.generate_dataset."""
    people = generate_people(N_PEOPLE, seed=seed)

    frames = []
    for i, source in enumerate(PERSON_SOURCE_SYSTEMS):
        n = PERSON_SOURCE_RECORD_COUNTS[source]
        source_rng = random.Random(seed * 1000 + i)
        df = BUILDERS[source](people, n, source_rng)
        df.insert(0, "source_system", source)
        frames.append(df)

    records = pd.concat(frames, ignore_index=True)
    records.insert(0, "record_id", [f"PREC-{i:07d}" for i in range(len(records))])
    return people, records
