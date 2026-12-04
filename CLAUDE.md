# WitUS Guardrail Lab

A teaching model of AI workflow orchestration, built for BAM's own learning and for videos (witus
`plans/43-governed-workflow-sandbox.md`). Python 3.12, uv, pytest, ruff, strict mypy. Not a WitUS ecosystem
product: it is not in the product registry and has no deployment.

## Project rules (from plan 43, section 0)

1. **No vendor names.** This repo is public. No company or product name, logo, screenshot or copied
   documentation anywhere in code, UI, docs, commit messages or videos, including the companies whose public
   stories the templates are loosely modeled on. Every screen says "A teaching model of AI workflow orchestration."
2. **Open standard.** Workflows are CNCF Serverless Workflow documents, validated against the vendored v1.0.3
   schema. Our AI and approval conventions are ours, not any vendor's.
3. **Every result is labeled "Simulated result."** Every simulated number comes from ASSUMPTIONS.md, with its
   reason. Never present a simulated number as a measurement.
4. **Facts about real companies** come only from the witus dossier's cited sources, never from AI chats.

## Ecosystem repo identity (don't confuse these)

The site **brandanthonymcdonald.com** (BAM's personal portfolio) lives in
`/Users/bam/Code_NOiCloud/ai-builds/claude/bam-landing-page/`, **NOT** `bam-portfolio`.
`/Users/bam/Code_NOiCloud/projects/bam-portfolio/` is the retired legacy static site. Do not edit, revive, or
delete it on Claude's own initiative. Portfolio work goes in `bam-landing-page`.

## Shared rules (pointers; full text in gemini/witus/CLAUDE.md)

- **Branch hygiene:** branch, commit, push, stop; BAM merges. Re-check `git branch --show-current` before every
  commit. Activate the guard once per clone: `git config core.hooksPath .githooks`.
- **Operator tasks:** anything BAM does outside the editor gets a file in `./plans/user-tasks/` (index
  `00-descriptions.md`; read the witus queue first).
- **Plans:** `./plans/NN-description-of-plan.md` (gitignored).
- **Citations:** APA 7 for any publishable writing; AI tools are never a source.
- **Authoritative values:** never assert a guessed external value.
- **Writing style:** plain, sixth-grade level; no em or en dashes; no exclamation points.

## Gates

`uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`.
