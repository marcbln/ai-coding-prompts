# AI Coding Prompts

A collection of AI coding prompts, templates, and workflows for various development tasks and IDE integrations.

## Global Workflows

The `global-commands/` directory contains global system prompts (workflows) for AI coding agents. Every file in
that directory becomes a slash command in OpenCode (`/name`) and a workflow in Windsurf (`@name`); the file name
without the `.md` extension is the trigger.

## Command Reference

### Shortcut Commands

The short ones exist to be typed dozens of times a day — hence the one and two letter names.

| File                    | Trigger               | Description                                                                                          |
| :---------------------- | :-------------------- | :--------------------------------------------------------------------------------------------------- |
| `aa.md`                 | `/aa`                 | **Work fully autonomously**: no questions, own decisions, keep iterating until genuinely great.      |
| `c.md`                  | `/c`                  | Continue — resume the current work without new instructions.                                         |
| `r.md`                  | `/r`                  | Ask for a recommendation plus the reasoning behind it.                                               |
| `wtf.md`                | `/wtf`                | Ask the agent what it is currently doing (stress check when it went off track).                      |
| `gc.md`                 | `/gc`                 | Commit all changes with a descriptive message, then push.                                            |
| `gcb.md`                | `/gcb`                | Same as `/gc`, plus a `composer.json` version bump when it makes sense.                              |
| `ip.md`                 | `/ip`                 | Run the `implement-plan` skill against an existing plan file.                                        |
| `dd.md`                 | `/dd`                 | Open documents (or a folder) in docdeck.                                                             |
| `report.md`             | `/report`             | Generate the right session report (bug / bugfix / analysis / implementation) and open it in docdeck. |
| `generate-changelog.md` | `/generate-changelog` | Analyze git diffs and append a semantic-versioned `CHANGELOG.md` entry.                              |
| `tokenscope.md`         | `/tokenscope`         | Analyze token usage for the current session, broken down by category.                                |

### `/aa` — Work Fully Autonomously

`/aa` is the shortest way to say *"you're in charge — don't come back until it's great."*

**What the name means.** `aa` is **a**pprove **a**ll. It stands in for the permission prompt that keeps
interrupting long runs ("do you want to proceed?" → yes, to everything, this whole time). The doubled letter is
also the fastest thing to type: both keystrokes are one key, so it settles into muscle memory instead of being
looked up.

**What it sends.** The command expands to:

> Work fully autonomously from start to finish: don't stop to ask me questions, make the decisions yourself, and
> keep iterating until it's genuinely great.

**Two ways to use it.**

- `/aa` — switch the current work into autonomous mode. Applies to what you were already doing, or pair it with a
  task in the same message.
- `/aa <task>` — hand over a task with full autonomy, e.g. `/aa make the checkout flow pass on mobile Safari`.

**When to use it.** Work you would trust yourself to finish without check-ins: refactors, "get the tests green",
polish passes, and multi-file changes with a clear goal.

**When not to use it.** Anything irreversible or ambiguous in scope — destructive migrations, deleting data,
pricing or legal decisions. Autonomy removes the checkpoints, not the consequences; scope it well first, or use
the plan/skill commands to firm up the goal before letting go.

## BDD Workflow Agents

This repository includes a specialized 4-phase workflow for implementing features using BDD (Behavior Driven Development) and TDD (Test Driven Development) principles. Each phase is handled by a specific agent prompt to ensure separation of concerns.


| Agent File                  | Phase                 | Role             | Description                                                                             |
| :---------------------------- | :---------------------- | :----------------- | :---------------------------------------------------------------------------------------- |
| `bdd1_architect_agent.md`   | **Phase 1: Design**   | Architect        | Translates raw requests into Gherkin feature files (`.feature`) and architecture plans. |
| `bdd2_tdd_red_agent.md`     | **Phase 2: Red**      | Tester / SDET    | Scaffolds empty classes and writes*failing* tests based on the specifications.          |
| `bdd3_tdd_green_agent.md`   | **Phase 3: Green**    | Developer        | Implements the minimal logic required to make the tests pass.                           |
| `bdd4_maintenance_agent.md` | **Phase 4: Refactor** | QA / Maintenance | Analyzes execution logs to fix regressions or update tests for code/UI changes.         |

## Installation (Sync via Symlink)

To use these workflows in Windsurf, symlink this directory to your local Windsurf configuration folder.

**Mac/Linux:**

1. Backup/remove your existing global workflows folder (if empty):
   ```bash
   rm -rf ~/.codeium/windsurf-next/global_workflows
   ```

2. Create the symlink:
   ```bash
   ln -s ~/devel/ai-coding-prompts/global-commands ~/.codeium/windsurf-next/global_workflows
   ```

**Windows:**

1. Backup/remove your existing global workflows folder (if empty):
   ```cmd
   rmdir /s /q %APPDATA%\Codeium\Windsurf\global_workflows
   ```

2. Create the symlink (as Administrator):
   ```cmd
   mklink /D "%APPDATA%\Codeium\Windsurf\global_workflows" "C:\path\to\ai-coding-prompts\global-commands"
   ```

## Management CLI

This repository includes a `prompts` CLI tool to help manage skills and workflows.

**Requirements:**
- [uv](https://github.com/astral-sh/uv) (Python package manager)
- Python 3.12+

**Available Commands:**
```bash
# List all commands
./prompts --help

# Manage skills
./prompts skill list
./prompts skill new "my-new-skill" --desc "Description of the skill"

# Manage workflows
./prompts workflow list
./prompts workflow new "my-workflow" --desc "Description" --auto

# Syncing skills into agent directories is handled by agent-composer:
# agent-composer skill add NAME --source own
# agent-composer sync --only skills --check
```

The CLI handles creating the correct directory structures and scaffold files automatically.

**Mac/Linux:**

1. Backup/remove your existing global skills folder (if empty):
   ```bash
   rm -rf ~/.codeium/windsurf-next/skills
   ```

2. Create the symlink:
   ```bash
   ln -s ~/devel/ai-coding-prompts/global-skills ~/.codeium/windsurf-next/skills
   ```

**Windows:**

1. Backup/remove your existing global skills folder (if empty):
   ```cmd
   rmdir /s /q %APPDATA%\Codeium\Windsurf\global_skills
   ```

2. Create the symlink (as Administrator):
   ```cmd
   mklink /D "%APPDATA%\Codeium\Windsurf\global_skills" "C:\path\to\ai-coding-prompts\global-skills"
   ```

## Available Skills

The skills collection includes specialized tools for:

- **Grasp Family** (understanding-first, inspired by Geoffrey Litt): `grasp-diff` (educational diff walkthrough + comprehension quiz), `grasp-microworld` (interactive state playgrounds that teach by playing), `grasp-shared` (discussion-ready change proposals for teams)
- **Algorithmic Art**: Generate artistic patterns and visualizations
- **Brand Guidelines**: Create and manage brand style guides
- **Canvas Design**: Web-based design tools and utilities
- **Document Co-authoring**: Collaborative document editing
- **Office Documents**: Excel, PowerPoint, and Word automation
- **Frontend Design**: UI/UX design components and utilities
- **Internal Communications**: Slack and team communication tools
- **MCP Builder**: Model Context Protocol development tools
- **PDF Processing**: PDF creation and manipulation
- **Skill Creator**: Tools for creating new skills
- **Theme Factory**: Theme generation and customization
- **Web Artifacts Builder**: Web component and asset generation
- **Webapp Testing**: Automated testing utilities

## Usage

Once installed, the workflows and skills will be available in your agent through:
- Command triggers (e.g. `/aa`, `/gc`, `/r` in OpenCode; `@aa`, `@gc` in Windsurf)
- BDD workflow agents for structured development
- Skills for specialized tasks and automation

Restart Windsurf after installation to ensure all workflows and skills are loaded.
