# Autolit

Autolit is a Zotero-backed Codex skill + CLI that helps with the literature review and synthesis workflow in research projects. It syncs with a local Zotero library collection, converts paper PDFs to markdown files (using [marker](https://github.com/datalab-to/marker)), distills/summarizes each paper, and maintains a [Karpathy-style](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) wiki knowledge base.


## Install

Point Codex to this repo to install.

###  Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- local Zotero running with the local API enabled
- Better BibTeX installed in Zotero
- `marker-pdf==1.8.0` (newer versions are too slow)
- local [Codex CLI](https://developers.openai.com/codex/cli/reference) installed and logged in if you want to run `autolit distill`
- optionally `OPENAI_API_KEY` if you want local Marker to try LLM-assisted conversion first

Install the CLI via uv:

```bash
uv tool install /path/to/autolit
```




## Usage and Workflow
Despite the name, `autolit` is not meant to fully automate the literature review process.
The human researcher selects, reads, vets, and adds papers to the Zotero collection.
`autolit` connects to the Zotero collection, converts the papers in the collection to markdown, summarizes and distills each paper, synthesizes across papers, maintains a wiki.
The human can point their AI agent to the wiki, converse with it, explore ideas, and ask to update the wiki as needed.

From a research repo, the usual pattern is:

```bash
cd /path/to/my-research-repo
autolit init my_zotero_collection
autolit sync
autolit distill
```

Then switch to interactive Codex for synthesis:

```text
Use $autolit to synthesize the literature wiki in this repo.
```


### 1. Initialize a workspace

`autolit init` creates `./literature`, connects it to one Zotero collection, and writes `literature/autolit.toml`.

Examples:

```bash
autolit init name-of-zotero-collection
```

If you need to discover the exact collection name first:

```bash
autolit list-collections
```

### 2. Sync with Zotero

`autolit sync` is the deterministic import and conversion phase.

It:

- reads the configured Zotero collection
- regenerates `literature/references.bib`
- converts new or changed PDFs into markdown with local Marker (using cached markdowns if present)
- refreshes `literature/sources/markdown/`
- archives papers that left the collection
- emits pending bundle files for paper distillation

Examples:

```bash
autolit sync
autolit sync --verbose
```

Notes:
- Autolit caches markdown files under `~/Zotero/autolit-cache` so the same paper is not converted multiple times
- Autolit uses local Marker only.
- It prefers repo-local resolution such as `.venv/bin/marker_single` or `uv run marker_single`.
- If `OPENAI_API_KEY` is available, it first tries local Marker with LLM flags.
- If that fails, it falls back to plain local Marker conversion.

### 3. Distill and summarize each paper

`autolit distill` processes pending paper bundles one paper at a time through parallel local `codex exec` workers.

It:

- launches one isolated worker per pending bundle
- uses up to 10 workers by default
- uses the packaged [paper-distill-contract.md](/Users/parasu/.codex/skills/autolit/references/paper-distill-contract.md) contract
- merges and finalizes successful papers sequentially

Examples:

```bash
autolit distill
autolit distill --jobs 6
autolit distill --limit 2
autolit distill --only WN2G3BG3
autolit distill --verbose
```

You can also distill interactively in the Codex app when you want closer supervision:

```text
Use $autolit to distill pending papers in this repo using subagents.
```
Using subagents is important to isolate context (one paper can easily fill up the context.)

### 4. Synthesize across papers

Synthesis is the cross-paper reasoning phase.

Use `$autolit` skill in the Codex app once sync and distill have already populated the paper pages and evidence matrix:

```text
Use $autolit to synthesize the literature wiki in this repo.
```

Synthesis is responsible for the cross-paper layer, including:

- `literature/wiki/concepts/*.md`
- `literature/wiki/syntheses/overview.md`
- `literature/wiki/syntheses/comparisons.md`
- `literature/wiki/syntheses/open_questions.md`

### 5. Other Commands

#### `autolit status`

Reports workspace counts and ingest state.

```bash
autolit status
```

#### `autolit doctor`

Checks the local setup:

- workspace config
- Zotero local API
- Better BibTeX JSON-RPC
- Marker command resolution
- Codex CLI resolution
- cache directory
- `OPENAI_API_KEY` availability

```bash
autolit doctor
```

## Sample autolit repo

See a sample on AI in Hiring created by autolit here: https://github.com/parasurama/autolit-ai-hiring