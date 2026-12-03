"""Write dashboard/lib/counties.json: every US county (and equivalent) by state, from the
Census Bureau's public county code list. Run once; the output is committed.

    python scripts/build_counties.py
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

URL = "https://www2.census.gov/geo/docs/reference/codes2020/national_county2020.txt"
OUT = Path(__file__).resolve().parents[1] / "dashboard" / "lib" / "counties.json"

STATES = {  # FIPS code: (abbreviation, name)
    "01": ("AL", "Alabama"), "02": ("AK", "Alaska"), "04": ("AZ", "Arizona"),
    "05": ("AR", "Arkansas"), "06": ("CA", "California"), "08": ("CO", "Colorado"),
    "09": ("CT", "Connecticut"), "10": ("DE", "Delaware"), "11": ("DC", "District of Columbia"),
    "12": ("FL", "Florida"), "13": ("GA", "Georgia"), "15": ("HI", "Hawaii"),
    "16": ("ID", "Idaho"), "17": ("IL", "Illinois"), "18": ("IN", "Indiana"),
    "19": ("IA", "Iowa"), "20": ("KS", "Kansas"), "21": ("KY", "Kentucky"),
    "22": ("LA", "Louisiana"), "23": ("ME", "Maine"), "24": ("MD", "Maryland"),
    "25": ("MA", "Massachusetts"), "26": ("MI", "Michigan"), "27": ("MN", "Minnesota"),
    "28": ("MS", "Mississippi"), "29": ("MO", "Missouri"), "30": ("MT", "Montana"),
    "31": ("NE", "Nebraska"), "32": ("NV", "Nevada"), "33": ("NH", "New Hampshire"),
    "34": ("NJ", "New Jersey"), "35": ("NM", "New Mexico"), "36": ("NY", "New York"),
    "37": ("NC", "North Carolina"), "38": ("ND", "North Dakota"), "39": ("OH", "Ohio"),
    "40": ("OK", "Oklahoma"), "41": ("OR", "Oregon"), "42": ("PA", "Pennsylvania"),
    "44": ("RI", "Rhode Island"), "45": ("SC", "South Carolina"), "46": ("SD", "South Dakota"),
    "47": ("TN", "Tennessee"), "48": ("TX", "Texas"), "49": ("UT", "Utah"),
    "50": ("VT", "Vermont"), "51": ("VA", "Virginia"), "53": ("WA", "Washington"),
    "54": ("WV", "West Virginia"), "55": ("WI", "Wisconsin"), "56": ("WY", "Wyoming"),
}


def main() -> None:
    text = httpx.get(URL, timeout=60, follow_redirects=True).raise_for_status().text
    by_state: dict[str, list[str]] = {}
    for line in text.splitlines()[1:]:  # STATE|STATEFP|COUNTYFP|COUNTYNS|COUNTYNAME|...
        cols = line.split("|")
        if len(cols) < 5 or cols[1] not in STATES:
            continue  # Puerto Rico and island areas
        by_state.setdefault(STATES[cols[1]][0], []).append(cols[4])
    out = [
        {"code": code, "name": name, "counties": sorted(by_state[code])}
        for code, name in sorted(STATES.values(), key=lambda s: s[1])
    ]
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{OUT}: {len(out)} states, {sum(len(s['counties']) for s in out)} counties")


if __name__ == "__main__":
    main()
