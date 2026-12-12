/* The `?members=` pre-fill: the member list hands its selection to another
 * page's create form (a new excursion, a new message) the way the Django admin's
 * ``create_object_from`` redirected to an add form with ``?members=[ids]``. */

/** The query string carrying `ids` to the target page. */
export function memberSelectionSearch(ids: number[]): string {
  return `?members=${ids.join(",")}`;
}

/** The member ids in a `members` query parameter; nothing for a missing or malformed one. */
export function parseMemberSelection(value: string | null): number[] {
  if (!value) return [];
  return value
    .split(",")
    .map(Number)
    .filter((n) => Number.isInteger(n) && n > 0);
}
