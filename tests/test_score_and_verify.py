import pytest

from foreman.clients.millionverifier import map_result
from foreman.stages.export import ExportFilters, keep, to_row
from foreman.stages.fallback import needs_fallback
from foreman.stages.score import decision_makers, email_sort_key, person_score, role_weight
from foreman.stages.verify import verification_queue


@pytest.mark.parametrize(
    ("role", "weight"),
    [
        ("Owner", 1.0),
        ("Co-Owner & Master Plumber", 1.0),
        ("President & Master HVACR Contractor", 0.95),
        ("General Manager", 0.7),
        ("Office Manager", 0.4),  # "manager" beats "office" in order; still below threshold
        ("Lead Service Technician", 0.1),
        ("", 0.3),
        (None, 0.3),
    ],
)
def test_role_weight(role, weight):
    assert role_weight(role) == weight


def test_person_score_corroboration_and_cap():
    assert person_score("Owner", 0.8, 1) == 0.8
    assert person_score("Owner", 0.8, 2) == 0.9
    assert person_score("Owner", 0.95, 4) == 1.0


def _person(pid, score):
    return {"id": pid, "decision_maker_score": score, "full_name": f"Person {pid} Test"}


def test_decision_makers_threshold_and_fallback():
    assert [p["id"] for p in decision_makers([_person(1, 0.9), _person(2, 0.5),
                                              _person(3, 0.2)])] == [1, 2]
    # nobody clears the bar: best guess is still returned
    assert [p["id"] for p in decision_makers([_person(3, 0.2)])] == [3]


def _email(cid, status="unknown", origin="pattern", rank=None, person=1, role=False):
    return {"id": cid, "verification_status": status, "origin": origin, "pattern_rank": rank,
            "person_id": person, "is_role_inbox": role, "suppressed": False,
            "value": f"e{cid}@x.test"}


def test_email_sort_prefers_valid_then_scraped_then_rank():
    emails = [
        _email(1, "unverifiable", "pattern", 1),
        _email(2, "unknown", "scraped"),
        _email(3, "valid", "pattern", 3),
        _email(4, "unverifiable", "pattern", 2),
    ]
    assert [e["id"] for e in sorted(emails, key=email_sort_key)] == [3, 2, 1, 4]


@pytest.mark.parametrize(
    ("result", "quality", "status"),
    [("ok", "good", "valid"), ("ok", "risky", "risky"), ("catch_all", "risky", "unverifiable"),
     ("invalid", "bad", "invalid"), ("disposable", "bad", "invalid"),
     ("unknown", None, "unknown")],
)
def test_millionverifier_mapping_never_marks_catch_all_valid(result, quality, status):
    assert map_result(result, quality) == status


def test_verification_queue_order():
    people = [_person(1, 0.95), _person(2, 0.1)]
    emails = [
        _email(10, origin="pattern", rank=2),
        _email(11, origin="pattern", rank=1),
        _email(12, origin="scraped"),
        _email(13, origin="scraped", person=None),
        _email(14, origin="scraped", person=None, role=True),
        {**_email(15, origin="scraped"), "suppressed": True},
    ]
    queue = verification_queue(people, emails)
    assert [[e["id"] for e in g] for g in queue] == [[12, 11, 10], [13]]


def test_hunter_only_without_valid_owner_email():
    people = [_person(1, 0.95)]
    assert needs_fallback(people, [_email(1, "unverifiable")])["id"] == 1
    assert needs_fallback(people, [_email(1, "valid")]) is None
    assert needs_fallback([], []) is None


def test_export_row_and_filters():
    raw = {"name": "Ridgeway", "domain": "ridgewayhvac.test", "trade": "HVAC",
           "county": "Morris County, NJ", "full_name": "Mike Kowalski", "role": "President",
           "decision_maker_score": 0.95, "evidence": "Mike Kowalski,\nPresident",
           "email": "mike.kowalski@ridgewayhvac.test", "verification_status": "unverifiable",
           "email_origin": "scraped", "phone": "(973) 555-0177",
           "source_urls": "https://ridgewayhvac.test/about-us"}
    row = to_row(raw)
    assert row["confidence"] == "0.95"
    assert row["evidence"] == "Mike Kowalski, President"
    assert keep(raw, ExportFilters(min_confidence=0.9))
    assert not keep(raw, ExportFilters(verified_only=True))
    assert not keep(raw, ExportFilters(min_confidence=0.96))


def test_retired_founder_capped_below_decision_maker_threshold():
    from foreman.stages.score import DECISION_MAKER_MIN

    assert person_score("Founder", 0.9, 1, is_decision_maker=False) < DECISION_MAKER_MIN
    assert person_score("Founder", 0.9, 1, is_decision_maker=True) == 0.9
    assert person_score("Founder", 0.9, 1, is_decision_maker=None) == 0.9  # records sources


def test_role_inbox_never_queued_as_a_persons_email():
    people = [_person(1, 0.95)]
    emails = [_email(1, origin="scraped", role=True), _email(2, origin="pattern", rank=1)]
    assert [[e["id"] for e in g] for g in verification_queue(people, emails)] == [[2]]


def test_not_a_decision_maker_is_never_picked_even_as_best_guess():
    gone = {**_person(1, 0.37), "is_decision_maker": False}
    assert decision_makers([gone]) == []
    current = {**_person(2, 0.2), "is_decision_maker": True}
    assert [p["id"] for p in decision_makers([gone, current])] == [2]


def test_many_sources_never_lift_a_non_decision_maker():
    assert person_score("Senior Advisor", 0.95, 10, is_decision_maker=False) == 0.3


def _obs(role, conf, dm):
    return {"role": role, "evidence": role, "confidence": conf, "is_decision_maker": dm}


def test_merge_current_owner_beats_founder_history():
    from foreman.repo import merge_person

    m = merge_person(_obs("Founder", 0.95, False), _obs("Owner", 0.9, True))
    assert (m["role"], m["is_decision_maker"]) == ("Owner", True)
    m = merge_person(_obs("Owner", 0.9, True), _obs("Founder (retired)", 0.99, False))
    assert (m["role"], m["is_decision_maker"]) == ("Owner", True)


def test_merge_current_advisor_role_is_not_overridden_by_weaker_owner_claim():
    from foreman.repo import merge_person

    m = merge_person(_obs("Senior Advisor", 0.95, False), _obs("Owner", 0.7, True))
    assert (m["role"], m["is_decision_maker"]) == ("Senior Advisor", False)
    m = merge_person(_obs("Owner", 0.7, True), _obs("Senior Advisor", 0.95, False))
    assert (m["role"], m["is_decision_maker"]) == ("Senior Advisor", False)


def test_namesake_detection():
    from foreman.stages.score import is_namesake

    assert is_namesake("Ryan Poust", "rpoustinc.com", "R. Poust Inc")
    assert is_namesake("John Faber", "jmfplumbingandheating.com", "JMF Plumbing & Heating")
    assert is_namesake("Brian Eckhardt", "eckhardtmechanical.com", None)
    assert is_namesake("Vince Curcio", "curcioplumbing.com", "Curcio Plumbing")
    assert is_namesake("Ralph Poust Jr.", "rpoustinc.com", None)  # suffix ignored
    assert not is_namesake("Shawn", "lockwoodplumbingheating.com", None)  # first name only
    assert not is_namesake("Don Hubbard", "benjaminfranklinplumbing.com",
                           "Benjamin Franklin Plumbing")
    assert not is_namesake("Amy Lee", "leeplumbing.com", None)  # surname too short to trust
    assert not is_namesake("Jim Fox", "rpoustinc.com", None)  # nothing in common


def test_namesake_scored_as_likely_owner_unless_former():
    from foreman.stages.score import person_score

    # "Master Plumber", model unsure: the company is named after him, so a likely owner.
    assert person_score("Master Plumber", 0.9, 1, False, namesake=True) >= 0.6
    # No role at all, low confidence: still medium because of the name.
    assert person_score(None, 0.3, 1, None, namesake=True) >= 0.6
    # The page said he's the former owner: stays out.
    assert person_score("Former owner (R. Poust & Son)", 0.9, 1, False, namesake=True) <= 0.3
    # Owner-level title marked not current = a past owner, even with the family name.
    assert person_score("Owner", 0.9, 1, False, namesake=True) <= 0.3
    # Not a namesake: unchanged.
    assert person_score("Master Plumber", 0.9, 1, None) < 0.7
