# Synthesis Contract

## Overview

The synthesis layer should express what the project knows across papers, not repeat full per-paper summaries.

## Allowed Files

Primary targets:

- `wiki/concepts/*.md`
- `wiki/syntheses/overview.md`
- `wiki/syntheses/comparisons.md`
- `wiki/syntheses/open_questions.md`

Secondary targets when justified:

- `wiki/index.md`
- `wiki/log.md`

## Required Behavior

- ground synthesis in existing paper pages and the evidence matrix
- use the canonical paper label format when linking or naming papers: `Lastname Year - Short Title`
- surface disagreements, limitations, and thin evidence honestly
- prefer stable themes over flashy rewrites
- keep changes reviewable and bounded
- create new concept pages when recurring concepts are clearly supported across papers
- update existing concept pages to reflect agreements, contradictions, scope conditions, and uncertainty across papers

## Do Not Touch

- `sources/markdown/`
- `references.bib`
- cache or state files

## Desired Content

### `overview.md`

- main themes
- emerging project interpretation
- strongest evidence areas
- areas still unresolved

### `comparisons.md`

- cross-paper contrasts in methods, settings, findings, and mechanisms
- agreements and contradictions

### `open_questions.md`

- concrete unanswered questions
- hypotheses worth checking
- missing evidence or papers

### `wiki/concepts/*.md`

- define the concept in project-relevant terms
- synthesize what multiple papers say about it
- cite concrete supporting and conflicting papers
- note scope conditions, limitations, and unresolved disagreements
- avoid turning concept pages into copies of single-paper summaries
