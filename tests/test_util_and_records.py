import pytest

from foreman.records.bbb import PROFILE_RE, parse_profile
from foreman.records.nj_hvacr import parse_results, profession_for
from foreman.util.domains import domain_of, is_company_domain
from foreman.util.html import page_text
from foreman.util.names import name_key, split_name


@pytest.mark.parametrize(
    ("raw", "domain"),
    [
        ("https://www.AcmeHVAC.com/about", "acmehvac.com"),
        ("acmeplumbing.com", "acmeplumbing.com"),
        ("http://shop.acme.co.uk/x", "acme.co.uk"),
        ("ridgewayhvac.test", "ridgewayhvac.test"),
        ("", ""),
    ],
)
def test_domain_of(raw, domain):
    assert domain_of(raw) == domain


def test_non_company_domains():
    assert not is_company_domain("facebook.com")
    assert not is_company_domain("gmail.com")
    assert is_company_domain("acmehvac.com")


@pytest.mark.parametrize(
    ("full", "first", "last"),
    [
        ("Mike Kowalski", "Mike", "Kowalski"),
        ("Mr. Michael J. Kowalski Jr.", "Michael", "Kowalski"),
        ('Robert "Bob" Smith', "Robert", "Smith"),
        ("Pieter van der Berg", "Pieter", "van der Berg"),
    ],
)
def test_split_name(full, first, last):
    n = split_name(full)
    assert (n.first, n.last) == (first, last)


def test_split_name_rejects_single_token():
    assert split_name("Mike") is None


def test_name_key_matches_spelling_variants():
    assert name_key("Mr. Mike O'Brien Jr.") == name_key("mike obrien") == "mike obrien"


def test_bbb_profile_link_pattern():
    url = ("https://www.bbb.org/us/nj/rockaway/profile/heating-and-air-conditioning/"
           "ridgeway-heating-cooling-0221-90012345")
    assert PROFILE_RE.match(url)
    assert not PROFILE_RE.match("https://www.bbb.org/search?find_text=ridgeway")


def test_bbb_profile_parsing(fixture_html):
    found = parse_profile(page_text(fixture_html("bbb_profile.html")))
    assert [(n, r) for n, r, _ in found] == [
        ("Michael Kowalski", "President"),
        ("Linda Park", "Office Manager"),
    ]


def test_nj_results_parsing():
    html = """
    <table id="datagrid_results">
      <tr><th>Full Name</th><th>License Number</th><th>Profession</th><th>License Type</th>
          <th>License Status</th><th>City</th><th>State</th></tr>
      <tr><td><a href="Details.aspx?x=1">KOWALSKI, MICHAEL</a></td><td>19HC00123400</td>
          <td>HVACR</td><td>Master HVACR Contractor</td><td>Active</td><td>ROCKAWAY</td>
          <td>NJ</td></tr>
      <tr><td colspan="7"><span>1</span></td></tr>
    </table>"""
    rows = parse_results(html)
    assert len(rows) == 1
    assert rows[0]["license_type"] == "Master HVACR Contractor"
    assert rows[0]["status"] == "Active"


def test_nj_profession_mapping():
    assert profession_for("HVAC contractors") == "HVACR"
    assert profession_for("Plumbing") == "Master Plumbers"
    assert profession_for("Electricians") == "Electrical Contractors"
    assert profession_for("Roofing") is None


def test_person_key_folds_nicknames():
    from foreman.util.names import person_key

    assert person_key("Mike Kowalski") == person_key("Mr. Michael Kowalski") == "michael kowalski"
    assert person_key("Linda Park") == "linda park"


def test_duplicate_spelling_is_not_a_second_decision_maker():
    from foreman.stages.score import decision_makers

    people = [
        {"id": 1, "decision_maker_score": 1.0, "full_name": "Mike Kowalski"},
        {"id": 2, "decision_maker_score": 0.9, "full_name": "Michael Kowalski",
         "duplicate": True},
    ]
    assert [p["id"] for p in decision_makers(people)] == [1]


def test_places_search_stops_on_empty_pages_and_caps_at_three():
    import httpx

    from foreman.clients import places

    calls = []

    def page(i):
        return [{"id": f"p{i}-{n}", "displayName": {"text": f"Co {i}-{n}"},
                 "websiteUri": f"https://co{i}{n}.test", "businessStatus": "OPERATIONAL"}
                for n in range(20)]

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json={"places": page(1), "nextPageToken": "t1"})
        # Google keeps returning a token with nothing new: must not loop.
        return httpx.Response(200, json={"places": page(1)[:5], "nextPageToken": "t2"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    found, n = places.search("plumbers in Sussex County, NJ", api_key="k", client=client)
    assert len(found) == 20 and n == 2 and len(calls) == 2

    calls.clear()

    def endless(request):
        calls.append(request)
        return httpx.Response(200, json={"places": page(len(calls)), "nextPageToken": "t"})

    client = httpx.Client(transport=httpx.MockTransport(endless))
    found, n = places.search("q", api_key="k", client=client)
    assert n == 3 and len(found) == 60  # 60-result cap, three pages
