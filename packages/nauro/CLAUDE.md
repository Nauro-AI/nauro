# CLAUDE.md — Nauro

Nauro is a local CLI + MCP server that maintains versioned project context for AI coding agents across repos and tools.

The root `CLAUDE.md` holds the architecture, commands, tools, conventions and layout.

## CLI spelling of the MCP tools

The shared MCP tools in the `cli/autogen.py` allowlist become CLI commands, with hyphens for underscores. For example: `nauro check-decision <approach>` (surface related decisions without writing) and `nauro propose-decision <rationale> [--title TITLE] [--operation add|update|supersede] [--affected-decision-id ID] [--rejected JSON] [--files-affected PATH ...]`. `add` and `supersede` require `--title`; `update` appends rationale only and refuses it. `update` and `supersede` require `--affected-decision-id`.

On a local or legacy project, `propose-decision` commits in one call once validation passes; similar decisions come back as advisory `similar_decisions` on the same response. On a project on generation authority, it only prepares a draft and commits nothing. After approval, commit the draft with `nauro propose-decision --request-mode submit --operation-id ID --payload-digest DIGEST`, using the saved values and no other content.

`list[str]` flags (`--files-affected`, `--resolves-questions`) repeat: `--files-affected a.py --files-affected b.py`. `list[dict]` flags (`--rejected`) take a single JSON value: inline (`'[{...}]'`), `@file.json`, or `-` to read from stdin.
