# How it works

The design rule is simple: **evidence is deterministic, prose is derived, and
nothing is invented.** The script never calls a model, so a rerun over unchanged
sources produces byte-identical bodies.

## Pipeline

```mermaid
flowchart LR
    R["repositories at entry.path"] --> G[gather]
    S["session-recall index"] --> G
    A[".ctx/pov/aliases.json"] --> G
    G --> E[".ctx/pov/evidence.json"]
    E --> C[compose]
    C --> D[".ctx/pov/drafts.json"]
    D --> P[apply]
    P --> B["project.md<br/>body + empty tags"]
    B --> K[check --strict]
    H["bundle git HEAD"] --> K
    B --> F[refresh]
    E --> F
```

`gather` and `compose` write only under `.ctx/pov/` (gitignored). `apply` is the
only command that touches `project.md`; `check` and `refresh` write nothing.

## The three artifacts

| File | Written by | Contents |
|---|---|---|
| `.ctx/pov/evidence.json` | `gather` | bundle path, `generated_at`, session-index path, aliases, one record per entry |
| `.ctx/pov/drafts.json` | `compose` | `generated_at`, per entry: `body`, `tags`, `archetype`, `confidence`, `sources` |
| `.ctx/pov/aliases.json` | you (optional) | `slug -> absolute path`, used when a repo moved and its remote changed too |

A record in `evidence.json` (abridged):

```json
{
  "slug": "private/marcbln__ruleman",
  "recorded_path": "/home/marc/devel/ruleman",
  "path": "/home/marc/devel/ruleman",
  "exists": true,
  "resolved": false,
  "internal": true,
  "git": { "ok": true, "last_commit": "2026-12-03", "first_commit": "2026-10-20",
           "commits": 44, "commits_90d": 44, "recent_subjects": ["…"] },
  "stack": ["Python", "Typer"],
  "files":  { "names": { "readme": "README.md", "agents": "AGENTS.md", "vision": "", "goals": "" },
              "dirs":  { "_ai": true, "docs": true, "specs": true, "tests": true, "src": true } },
  "purpose": "…", "purpose_source": "AGENTS.md §Purpose",
  "readme_lead": "…", "manifest_description": "…",
  "lead": "…", "lead_source": "AGENTS.md §Purpose",
  "goals": [], "artifacts": { "plans": ["…"], "epics": ["…"], "adrs": ["…"] },
  "top_dirs": ["_ai", "catalog"], "recent_focus": ["rules", "cli"],
  "sessions": { "count": 28, "last": "2026-11-06", "titles": ["…"] },
  "upstream": "https://github.com/marcbln/ruleman",
  "archetype": "own-active", "confidence": "high"
}
```

`purpose_source` / `lead_source` are the audit hook: they name the file and
section a sentence came from.

## How the Overview lead is chosen

First match wins, in this order:

1. `AGENTS.md` / `CLAUDE.md` descriptive section — `Purpose`, `What this is`,
   `Overview`, `About`, …
2. README lead — first descriptive paragraph, setext tagline, or bullet intro.
3. Manifest description — `composer.json`, `package.json`, `pyproject.toml`,
   `pubspec.yaml`.
4. Path + stack + state only. The honest thin case.

Candidates are rejected when they are not descriptions of the project:

| Rejected as | Example |
|---|---|
| instructions | "Do not edit generated files", agent rule lists |
| setup / commands | `npm install`, `git clone`, `docker compose up` |
| credentials or config | "You need an API key", `Settings - System - Plugins` |
| URL dumps | a README that is a list of links |
| mixed list + prose | a guideline block, not a tagline |
| framework boilerplate | "Welcome to the Symfony Standard Edition", "This document contains…" |
| stubs | "Add a description here", lorem ipsum |

Rejecting is deliberate: a wrong lead is worse than a thin one, because the thin
one is visible and gets a human pass.

## Goals policy

`## Goals` is **stated intent only**:

1. `_ai/VISION.md`, `GOALS.md`, README `Goals`/`Objectives`/`Why`/`Purpose`,
   `AGENTS.md` scope — each line tagged with its source.
2. If nothing is stated: active plans (`_ai/backlog/active/`, `specs/<feature>/`)
   as `In flight: …`, and epics as `Epic: …`. Plans are used only for repos with
   a 2025+ commit.
3. If still nothing: `Current focus, observed from commit scopes: …` — the only
   inference, and labelled as such.
4. Otherwise `_Not stated in the sources._`.

Commit subjects never become goals implicitly; the `Current focus` line is the
one place commit scopes are allowed, and it says so.

## Archetypes and confidence

| Archetype | Condition | Effect on the body |
|---|---|---|
| `own-active` | internal, git ok, last commit ≥ 2025-01-01 | stack + state + recent work |
| `own-dormant` | internal, git ok, older | `Dormant — last commit …` |
| `unversioned` | internal, no usable git | no commit facts |
| `external` | owner not one of the bundle's scopes | `Upstream \`owner/repo\` — url`, no stack sentence |
| `unresolved` | recorded path missing, no alias, no remote match | says so; never guesses |

Confidence is a score, not a judgement call:

```
2 × purpose + 1 × readme_lead + 1 × manifest_description + 1 × goals + 1 × git.ok
≥ 4 → high      ≥ 2 → medium      else → low
```

Unresolved entries are always `low`. `status -v` lists low-confidence and
unresolved slugs so you can review the thinnest prose first.

## Tags

Tags are derived, never hand-written by the tool:

- language/framework from extension and manifest evidence (`python`, `php`,
  `shopware`, `symfony`, `vue`, …)
- shape from dependencies (`cli` for Typer/Click, `tui` for Textual, `web` for
  FastAPI, `mcp-server` for FastMCP)

They are written only into an **empty** `tags: []`, capped at 6, sorted. To add a
vocabulary entry, extend `LANG_TAGS` / `DEP_HINTS` in `pov.py` — do not edit 400
frontmatters.

## What `check --strict` enforces

| Check | Severity |
|---|---|
| placeholder still present | error in `--strict` |
| `## Overview` / `## Goals` / `## Notes` present | error |
| `_Updated … sources: …_` footer present | warning in `--strict` |
| `tags` is a list of lowercase ASCII strings, ≤ 6 | error / warning |
| frontmatter fields (`title`, `owner`, `repo`, `scope`, `path`, `resource`, `generated`) unchanged vs `HEAD` | error |
| `index.md`, `log.md`, `registry/` modified | error |
| any other modified file | warning |

Exit `1` if there is any error, or any warning under `--strict`. That is the lane
guard: if the body writer reached into `sb`'s files, the gate fails instead of
silently rewriting the bundle.

## Determinism and idempotency

- No model call anywhere; every sentence is assembled from harvested text or git
  facts.
- `apply` skips any body that is no longer a placeholder, so human polish
  survives reruns. `--force` is the explicit override.
- With unchanged sources, `gather → compose → apply --force` is byte-stable:
  the same 405 bodies hash identically across runs.
- Only `generated_at` and the `_Updated` date change over time.

## Staleness

`refresh` re-reads `evidence.json` and compares ISO dates lexicographically:

- no footer → stale (`no footer date`)
- still a placeholder → stale
- `git.last_commit > footer date` → stale
- `sessions.last > footer date` → stale

It is a report, not a watcher; nothing runs on a schedule.

## Non-goals

- Does not touch frontmatter (except empty `tags`), `index.md`, `log.md`,
  `registry/`.
- Does not follow renames by guesswork: alias or matching `origin` remote only.
- Does not invent stack, goals, or descriptions; gaps stay visible.
- Does not summarise arbitrary prose with a model, so it cannot drift into
  plausible fiction.
