# Paper Distill Contract

## Paper Page

Write one paper page per item under `wiki/papers/`.

Include:

- YAML frontmatter with at least `item_key`, `citation_key`, and `status`
- for current papers in the active Zotero collection, use `status: active`
- H1 using the canonical paper label format: `Lastname Year - Short Title`
- full citation with the full original paper title
- research question
- setting and context
- data
- method or identification
- key findings
- limitations
- evidence notes
- linked concepts

Prefer concise, grounded prose.

Use the same canonical paper label everywhere the paper is referenced in the wiki.

## Distill Result File

Paper distillers do not edit shared wiki files directly. Instead, write one JSON result file at the bundle's `result_path`.

The result file must contain:

- `item_key`
- `paper_label`
- `citation_key`
- `paper_page_path`
- `paper_page_content`
- `evidence_rows`
- `log_entry`

## Evidence Rows

`evidence_rows` must be a list of objects. Each row must contain:

- `concept`
- `claim`
- `method`
- `outcome`
- `evidence`
- `pages`

These rows should cover only the current paper unless a direct correction is necessary.

## Log Entry

`log_entry` should be one concise markdown bullet for `wiki/log.md`.

Include:

- timestamp
- canonical paper label
- brief note on what changed

## Concept Pages

Paper distillation does not create or update `wiki/concepts/*.md`.

- use the paper page's `linked concepts` section to name relevant concepts
- keep concept-page creation and cross-paper tightening for the synthesize phase
