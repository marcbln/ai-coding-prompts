# projects-overview-writer

Fills the `## Overview` / `## Goals` / `## Notes` bodies of a
`projects-overview` OKF bundle (default `~/devel/projects-overview`) from
evidence that can be named: git history, `README`/`AGENTS`/manifests, `_ai/`
plans and ADRs, and local opencode sessions. `sb` owns the scaffold
(`index.md`, `log.md`, `registry/`, frontmatter); this skill writes only the
body and an empty `tags: []`.

## Pick your entry point

| You are… | Read | Why |
|---|---|---|
| an agent using the skill | [SKILL.md](SKILL.md) | the contract: evidence order, hard rules, exit codes |
| a human running it | [docs/using-it.md](docs/using-it.md) | task → command, worked example, troubleshooting |
| changing or reviewing it | [docs/how-it-works.md](docs/how-it-works.md) | the JSON artifacts, archetypes, what `check` enforces |

## Quick start

```sh
POV=~/.config/opencode/skills/projects-overview-writer/pov.py   # or the repo source
uv run --script $POV gather                 # ~50 s for ~400 entries
uv run --script $POV status -v
uv run --script $POV compose
uv run --script $POV apply --dry-run --preview 2
uv run --script $POV apply
uv run --script $POV check --strict
```

`--bundle DIR` or `$PROJECTS_OVERVIEW` selects the bundle; the default is
`~/devel/projects-overview`.

## Requirements

- [`uv`](https://docs.astral.sh/uv/) — the script's shebang installs its only
  dependency (PyYAML). Run it as `uv run --script`, not `python3`.
- `git` — every fact about a repository comes from `git log`/`remote`.
- Repositories must exist locally at the `path` recorded in each entry, unless
  an alias or a matching `origin` remote lets the writer find them.
- Optional: the session-recall index (`~/.local/share/opencode/session-search/index.db`)
  for the `Chats` line. Without it the bodies simply omit chats.

## Discovery

`agent-composer` installs the skill by symlink into every enabled target, so this
directory is the source of truth and the docs travel with it:

```sh
agent-composer skill add projects-overview-writer --source own
agent-composer sync --check
```

(`skillman` is retired; its skill backend now lives in `agent-composer skill …`.)
A manual `ln -s .../global-skills/projects-overview-writer ~/.config/opencode/skills/`
works too; `SKILL.md` and the docs are read from the same directory.

## Boundaries

- Never writes `index.md`, `log.md`, `registry/`, or frontmatter other than an
  empty `tags: []`. `check --strict` fails if any of that changes.
- Never overwrites a body a human has written; `apply` skips it. `--force`
  regenerates.
- Never invents. A gap is rendered as `_Not stated in the sources._` rather
  than filled with plausible text.
