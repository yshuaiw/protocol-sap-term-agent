// The four focused-mode categories, in register order (project proposal).
export const CATEGORY_GROUPS = [
  ['treatment', 'Treatment groups'],
  ['visit', 'Visits'],
  ['endpoint', 'Endpoints'],
  ['label', 'Document-defined labels'],
];

// Concepts grouped by category, register order kept inside each group; an unknown category goes last, never dropped.
export function groupConcepts(concepts) {
  const known = new Set(CATEGORY_GROUPS.map(([key]) => key));
  const groups = CATEGORY_GROUPS.map(([key, title]) => ({key, title, concepts: concepts.filter(c => c.category === key)}));
  const other = concepts.filter(c => !known.has(c.category));
  if (other.length) groups.push({key: 'other', title: 'Other categories', concepts: other});
  return groups;
}
