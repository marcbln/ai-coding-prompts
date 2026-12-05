# Using it

Task-first guide for humans. The agent contract lives in
[../SKILL.md](../SKILL.md); the internals are in
[how-it-works.md](how-it-works.md).

Every command below assumes:

```sh
POV=~/.config/opencode/skills/projects-overview-writer/pov.py   # or the skill source
```

and runs from anywhere — the bundle defaults to `~/devel/projects-overview`.

## 1. Before you start

- `uv` installed; run the script as `uv run --script $POV ...`. The shebang pulls
  in PyYAML, so plain `python3 pov.py` only works if PyYAML is installed
  system-wide.
- The repositories named in each entry's `path` exist. Missing ones become
  `unresolved`; see §6.
- `gather` takes roughly 50 s for 400 entries (8 threads, one `git log` per
  repo). It is read-only and safe to rerun.
- Nothing is written to `index.md`, `log.md` or `registry/` at any point.

## 2. First backfill

The order matters: evidence → drafts → review → write → verify.

```sh
uv run --script $POV gather            # 1. collect evidence
uv run --script $POV status -v         # 2. see what is thin before writing anything
uv run --script $POV compose           # 3. render drafts (no bundle writes yet)
uv run --script $POV apply --dry-run --preview 2   # 4. read a couple of drafts
uv run --script $POV apply             # 5. write the bodies
uv run --script $POV check --strict    # 6. verify the lane was respected
```

`status -v` is the triage: look at `low confidence` and `unresolved` first, those
are the entries whose prose will be thinnest.

`apply` fills the body **and** an empty `tags: []`. It skips anything that is no
longer the placeholder, so a second run is a no-op unless you ask for `--force`.

## 3. Worked example (safe to repeat)

One entry is enough to see the whole cycle. This copies a real entry, blanks
its body back to `_Not written yet._`, and runs everything against a scratch
bundle — the real bundle is untouched.

```sh
DEMO=/tmp/pov-demo
rm -rf "$DEMO"; mkdir -p "$DEMO/private/marcbln__ruleman"
python3 - "$DEMO" <<'PY'
import pathlib, re, sys
src = pathlib.Path.home()/"devel/projects-overview/private/marcbln__ruleman/project.md"
dst = pathlib.Path(sys.argv[1])/"private/marcbln__ruleman/project.md"
fm = re.match(r"^---\n.*?\n---\n", src.read_text(), re.S).group(0)
dst.write_text(fm + "\n_Not written yet._\n")
PY

uv run --script $POV --bundle "$DEMO" gather
uv run --script $POV --bundle "$DEMO" status -v
uv run --script $POV --bundle "$DEMO" compose
uv run --script $POV --bundle "$DEMO" apply --dry-run --preview 1
```

```text
$ pov.py --bundle /tmp/pov-demo gather
evidence: 1 entries -> /tmp/pov-demo/.ctx/pov/evidence.json

$ pov.py --bundle /tmp/pov-demo status -v
entries: 1
  archetype  own-active     1
  confidence high           1
  with chats 1

by scope:
  private    1

$ pov.py --bundle /tmp/pov-demo compose
drafts: 1 entries -> /tmp/pov-demo/.ctx/pov/drafts.json

$ pov.py --bundle /tmp/pov-demo apply --dry-run --preview 1

===== private/marcbln__ruleman (own-active/high) =====
## Overview

ai-rule-manager owns the conventions corpus and the pure resolver. It is a library + CLI: no server, no database, no HTTP. Built with Python and Typer. Active — last commit 2026-12-03, 44 commits in the last 90 days.
...
(dry run) would write 1 entries, 0 already written
```

Apply for real, then verify:

```sh
uv run --script $POV --bundle "$DEMO" apply
uv run --script $POV --bundle "$DEMO" check --strict
uv run --script $POV --bundle "$DEMO" refresh
```

```text
$ pov.py --bundle /tmp/pov-demo apply
applied 1 entries, skipped 0 already written

$ pov.py --bundle /tmp/pov-demo check --strict
entries: 1  placeholders: 0
OK: 0 errors, 0 warnings

$ pov.py --bundle /tmp/pov-demo refresh

0 of 1 entries are stale
```

Run `apply` again and it reports `applied 0 entries, skipped 1 already written` —
that is the hand-edit guarantee, not a failure.

## 4. Refresh one repository

After new commits (or new chats) the body is older than the repo:

```sh
uv run --script $POV gather
uv run --script $POV refresh                     # slug <TAB> reason, then a count
uv run --script $POV compose --only 'marcbln__ruleman'
uv run --script $POV apply --force --only 'marcbln__ruleman'
uv run --script $POV check --strict
```

`refresh` compares the body's `_Updated YYYY-MM-DD` footer with the repo's last
commit and last session date. A body with no footer counts as stale; so does a
remaining placeholder.

`--only` is a regex on the slug (`private/marcbln__ruleman`), so
`--only '^private/'` slices by scope. Always pass the same `--only` to
`compose` and `apply`; composing rewrites `drafts.json`.

## 5. Audit a sentence

Every body ends with its sources. To trace one claim:

```sh
# 1. the footer says which kinds of source were used
tail -1 ~/devel/projects-overview/private/marcbln__ruleman/project.md

# 2. the evidence records the exact field and where it came from
jq '.entries["private/marcbln__ruleman"] | {lead, lead_source, purpose_source, confidence}' \
  ~/devel/projects-overview/.ctx/pov/evidence.json
```

```json
{
  "lead": "ai-rule-manager owns the conventions corpus and the pure resolver. It is a library + CLI: no server, no database, no HTTP.",
  "lead_source": "AGENTS.md §Purpose",
  "purpose_source": "AGENTS.md §Purpose",
  "confidence": "high"
}
```

`uv run --script $POV show 'marcbln__ruleman'` prints the harvested fields in
human form plus the current draft; add `--evidence` to append the full JSON for
that entry (inside a fenced block, so pipe through `sed` if you want to `jq` it).

If the sentence is wrong, the fix belongs in the **source**, not the body:
improve the `Purpose` section of `AGENTS.md` (or the README lead), re-run
`gather`, then `compose` + `apply --force --only <slug>`.

## 6. Recover a moved or renamed repository

A missing `path` is first matched by `origin` remote against other checkouts
under `~/devel`, `/topdata` and `~/Syncthing`. If the remote was renamed too,
add an explicit alias — `slug` → real path. The entry below (`local__ghost`,
pointing at a deleted path) is illustrative; substitute the real slug:

```sh
cd ~/devel/projects-overview
mkdir -p .ctx/pov
cat > .ctx/pov/aliases.json <<'JSON'
{
  "private/local__ghost": "/home/marc/.config/docdeck"
}
JSON
uv run --script $POV gather
uv run --script $POV show 'local__ghost' | sed -n '1,4p'
```

```text
# private/local__ghost

- archetype: own-active  confidence: low
- path: /home/marc/.config/docdeck  exists: True  resolved: True
```

Without the alias the same entry is `unresolved` and says so in its body:

```text
- archetype: unresolved  confidence: low
- path: /tmp/opencode/does-not-exist  exists: False  resolved: False
```

A resolved move is disclosed in the body ("Located at …; the recorded path … no
longer exists"). A genuinely missing repo is never guessed.

## 7. Review in slices

Wide backfills produce wide diffs. Write by scope, review, then the next:

```sh
uv run --script $POV apply --only '^private/' --dry-run
uv run --script $POV apply --only '^private/'
git -C ~/devel/projects-overview diff --stat
uv run --script $POV apply --only '^topdata/'
```

`--no-tags` leaves frontmatter alone if you are only refreshing prose.

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ModuleNotFoundError: yaml` | run with `python3` | use `uv run --script` |
| `no evidence yet; run \`pov.py gather\` first` | `refresh`/`show` before gathering | run `gather` |
| body unchanged after `apply` | body is not a placeholder | `--force` (explicitly) |
| no `Chats` line | session index missing or stale | reindex session-recall, or accept it |
| `check`: `protected file modified: index.md` | a write reached `sb`'s lane | revert that file; the writer must not change it |
| `check`: `frontmatter 'path' changed` | frontmatter edited by hand | restore from `HEAD`; only `tags` may change |
| `check`: `still a placeholder` (`--strict`) | entry never composed/applied | `compose` then `apply` |
| `unresolved` entries | recorded path gone, no alias, no remote match | add `aliases.json` (§6) or restore the checkout |
| `gather` seems slow | one `git log` per repo, Shopware-sized repos dominate | wait; it is read-only and rerunnable |

Exit codes: `0` success, `1` check violations (or a bad `show` regex), `2` bad
invocation or missing evidence.
