/** Названия упражнений выбранного типа — для подсказок в форме и графике. */
export function uniqueNames(entries, kind) {
  return [
    ...new Set(
      entries.filter((entry) => entry.kind === kind).map((entry) => entry.name),
    ),
  ];
}
