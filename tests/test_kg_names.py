"""Role normalization and the person variant key."""

import pytest

from backend.kg.names import person_key, role_type

ROLES = [
    ("Directeur Général", ("CEO", False)),
    ("Président", ("CHAIR", False)),
    ("Président Directeur Général", ("CHAIR_CEO", False)),
    ("Président du Conseil d’Administration", ("CHAIR", False)),
    ("Membre du Directoire", ("MANAGEMENT_BOARD_MEMBER", False)),
    ("Présidente", ("CHAIR", False)),
    ("Directeur Général Adjoint", ("DEPUTY_CEO", False)),
    ("Président du Conseil", ("CHAIR", False)),
    ("Président du directoire", ("MANAGEMENT_BOARD_CHAIR", False)),
    ("Directeur Général par intérim", ("CEO", True)),
    ("Directeur Général ( Par Intérim )", ("CEO", True)),
    ("DIRECTEUR GÉNÉRAL", ("CEO", False)),
    ("Président du conseil d'administration", ("CHAIR", False)),
    ("Presidente", ("CHAIR", False)),
    ("Directeurs Généraux Adjoints", ("DEPUTY_CEO", False)),
    ("DGA en charge de la Banque de Détail", ("DEPUTY_CEO", False)),
    ("DGA en charge des Supports & Opérations", ("DEPUTY_CEO", False)),
]


@pytest.mark.parametrize("raw,expected", ROLES)
def test_role_type_all_seen_values(raw, expected):
    assert role_type(raw) == expected


def test_role_type_other_and_pdg():
    assert role_type("Secrétaire général") == ("OTHER", False)
    assert role_type("PDG") == ("CHAIR_CEO", False)


@pytest.mark.parametrize("a,b", [
    ("Mohamed Ali Trabelsi", "Mohammed Ali Trabelsi"),
    ("Mohamed Ali Trabelsi", "Med Ali Trabelsi"),
    ("Mr Mouhamed Ali", "Mohamad Ali"),
    ("M. Trabelsi", "Mohamed Trabelsi"),
    ("Ali Ben Salah", "Ali Bin Salah"),
    ("Ali B. Salah", "Ali Ben Salah"),
    ("Abd El Aziz Mabrouk", "Abdelaziz Mabrouk"),
    ("Abdel Aziz Mabrouk", "Abdul Aziz Mabrouk"),
    ("Mme Sonia Ben Ali", "Sonia ben ali"),
])
def test_person_key_variants_match(a, b):
    assert person_key(a) == person_key(b)


@pytest.mark.parametrize("a,b", [
    ("M'hamed Ben Ali", "Mohamed Ben Ali"),
    ("Mhamed Ali", "Mohamed Ali"),
    ("Mohamed Ali", "Ali Mohamed"),
    ("Ali Ben Salah", "Ali Salah"),
    ("Abdelaziz Mabrouk", "Aziz Mabrouk"),
    ("M. Ali Ben Salah", "Mohamed Ali Ben Salah"),
])
def test_person_key_keeps_different_names_apart(a, b):
    assert person_key(a) != person_key(b)
