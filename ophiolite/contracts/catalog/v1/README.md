# A project's data assets (E221)

The home page and a project's page show what data a project holds and what changed lately: one list, newest change
first, with who changed each item last and when, and a count by type. Slice 0 fixes the contract and the two reads;
the pages that show them are later slices. Nothing in the answer is stored, and reading it changes nothing.

- `data-assets-schema.json` (`ophiolite.data-assets/1`, generated from `services/project_gateway/data_assets.py`):
  the page one reader is served (`DataAssets`); in `$defs/DataAssetSummary` the count by type; in
  `$defs/DataAssetsRequest` the body of `catalog/recent` (`project_id`, `limit` 1 to 100, default 20, and an opaque
  `cursor` taken from a previous page's `next`) and in `$defs/DataAssetSummaryRequest` the body of `catalog/summary`
  (`project_id`). `next` is null on the last page.

## The fields and how they are computed

All times are RFC 3339 in UTC with a `Z` suffix, to the second. Each answer is one read at its `as_of`.

- Rows are the items the reader may read, as the project's inventory lists them: retained items (uploaded, derived,
  recipes; one row per item, at its head) and the native catalog's items. An item the reader may not read is not a
  row and is not counted.
- `name`: the item's recorded name; null with `problem: name-not-recorded` when none is recorded.
- `updated_by`, `updated_at`: the newest entry of the item's version history; a first version, which has no entry,
  is its owner and its creation time. Native items record neither: both null with `problem: not-recorded`.
- An author with no name in `display.member_names` (one the reader may not see named) keeps the id in `updated_by`
  with `problem: restricted-author`; the page shows the cause, never an empty cell.
- Order: `updated_at` newest first, undated rows last, then `authority` and `asset_id`. An item is one row.
- `display.member_names`: the display name of each person named in `updated_by`, for showing; ids stay the key.
- Summary: one entry per `profile` (a native item without one counts under its `kind`) with the number of items and
  the newest change among them, newest first; `wells` and `wellbores` are the counts the reader may read.

## Fixtures

One synthetic project `p-west`, six items, two people (Ana, Ben), counted by hand:

- `data-assets-page-1.json`, `data-assets-page-2.json`: Ana's two pages at limit 3.
- `data-assets-restricted.json`: Ben's first page; Ben may not read the GR log, so it is not a row.
- `data-asset-summary.json`: the project by type for Ana: two wells, three wellbores.
- `invalid/data-assets-cases.json`: what the schema refuses at its paths, and schema-valid answers the rules in
  `data_assets.problems` refuse with their reasons.
