import data from "./counties.json";

export type StateCounties = { code: string; name: string; counties: string[] };

// Every US county and equivalent (parishes, boroughs), from the Census Bureau's county list.
// Rebuild with: python scripts/build_counties.py
export const STATES: StateCounties[] = data as StateCounties[];
