import pytest

from foreman.stages.email_infer import (
    candidates,
    classify_mx,
    company_pattern,
    detect_pattern,
    render,
)


def test_default_candidates_in_rank_order():
    got = candidates("Mike", "Kowalski", "ridgewayhvac.test")
    assert got == [
        ("mike@ridgewayhvac.test", "first", 1),
        ("mike.kowalski@ridgewayhvac.test", "first.last", 2),
        ("mkowalski@ridgewayhvac.test", "flast", 3),
        ("mikekowalski@ridgewayhvac.test", "firstlast", 4),
    ]


def test_known_company_pattern_goes_first():
    got = candidates("Linda", "Park", "acme.test", preferred="flast")
    assert [e for e, _, _ in got] == [
        "lpark@acme.test", "linda@acme.test", "linda.park@acme.test", "lindapark@acme.test",
    ]
    assert [r for _, _, r in got] == [1, 2, 3, 4]


def test_detected_only_pattern_can_be_preferred():
    got = candidates("Linda", "Park", "acme.test", preferred="first_last")
    assert got[0] == ("linda_park@acme.test", "first_last", 1)
    assert len(got) == 5


@pytest.mark.parametrize(
    ("first", "last", "expected"),
    [
        ("José", "Núñez", "jose.nunez@x.test"),
        ("Sean", "O'Brien", "sean.obrien@x.test"),
        ("Anne-Marie", "Van Houten", "annemarie.vanhouten@x.test"),
    ],
)
def test_render_cleans_names(first, last, expected):
    assert render("first.last", first, last, "x.test") == expected


def test_render_refuses_empty_parts():
    assert render("first.last", "", "Smith", "x.test") is None


@pytest.mark.parametrize(
    ("email", "pattern"),
    [
        ("mike@x.test", "first"),
        ("mike.kowalski@x.test", "first.last"),
        ("mkowalski@x.test", "flast"),
        ("mikekowalski@x.test", "firstlast"),
        ("mike_kowalski@x.test", "first_last"),
        ("kowalskim@x.test", "lastf"),
        ("service@x.test", None),
    ],
)
def test_detect_pattern(email, pattern):
    assert detect_pattern(email, "Mike", "Kowalski") == pattern


def test_company_pattern_learned_from_scraped_email():
    people = [
        {"id": 1, "first_name": "Mike", "last_name": "Kowalski"},
        {"id": 2, "first_name": "Linda", "last_name": "Park"},
    ]
    emails = [
        {"origin": "scraped", "value": "office@x.test", "person_id": None},
        {"origin": "scraped", "value": "lpark@x.test", "person_id": 2},
    ]
    assert company_pattern(people, emails, "x.test") == "flast"


def test_company_pattern_ignores_other_domains_and_patterns():
    people = [{"id": 1, "first_name": "Mike", "last_name": "Kowalski"}]
    emails = [
        {"origin": "scraped", "value": "mike.kowalski@gmail.com", "person_id": 1},
        {"origin": "pattern", "value": "mkowalski@x.test", "person_id": 1},
    ]
    assert company_pattern(people, emails, "x.test") is None


@pytest.mark.parametrize(
    ("hosts", "provider"),
    [
        (["aspmx.l.google.com", "alt1.aspmx.l.google.com"], "google"),
        (["ridgewayhvac-test.mail.protection.outlook.com"], "microsoft"),
        (["mx1.secureserver.net"], "custom"),
        ([], "none"),
    ],
)
def test_classify_mx(hosts, provider):
    assert classify_mx(hosts) == provider
