/** Names shown on the map. Tier 1 always, tier 2 and 3 when there is room (zoomed in). Borders: Natural Earth (public domain). */
export const COUNTRIES: [string, number, number][] = [
  ["Belgium", 5.22, 50.42], ["Netherlands", 5.05, 51.72], ["Germany", 6.85, 50.72], ["France", 3.45, 49.95], ["Luxembourg", 6.1, 49.82],
];
export const CITIES: [string, number, number, 1 | 2 | 3][] = [
  ["Brussels", 4.352, 50.847, 1], ["Antwerp", 4.402, 51.219, 1], ["Ghent", 3.722, 51.054, 1], ["Liège", 5.573, 50.633, 1], ["Charleroi", 4.444, 50.411, 1],
  ["Bruges", 3.224, 51.209, 2], ["Namur", 4.867, 50.467, 2], ["Mons", 3.952, 50.454, 2], ["Hasselt", 5.338, 50.931, 2], ["Arlon", 5.816, 49.684, 2], ["Bastogne", 5.716, 50.004, 2],
  ["Leuven", 4.701, 50.879, 2], ["Ostend", 2.919, 51.226, 2], ["Kortrijk", 3.265, 50.828, 3], ["Halle", 4.237, 50.734, 3], ["Nivelles", 4.328, 50.597, 3],
  ["La Louvière", 4.188, 50.478, 3], ["Mechelen", 4.478, 51.028, 3], ["Aalst", 4.039, 50.938, 3], ["Wavre", 4.609, 50.717, 3], ["Mol", 5.117, 51.191, 3], ["Tournai", 3.389, 50.606, 3],
  ["Lille", 3.058, 50.632, 2], ["Maastricht", 5.691, 50.851, 2], ["Aachen", 6.084, 50.775, 2],
];
