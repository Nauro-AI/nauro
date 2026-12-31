# CLAUDE.md — Nauro

Nauro is a local CLI + MCP server that maintains versioned project context for AI coding agents across repos and tools.

The root `CLAUDE.md` holds the architecture, commands, tools, conventions and layout.

## CLI spelling of the MCP tools

The shared MCP tools in the `cli/autogen.py` allowlist become CLI commands, with hyphens for underscores. For example: `nauro check-decision <approach>` (surface related decisions without writing) and `nauro propose-decision <rationale> [--title TITLE] [--operation add|update|supersede] [--affected-decision-id ID] [--rejected JSON] [--files-affected PATH ...]` (single-call commit on Tier 1 clean; Tier 2 BM25 hits surface as advisory `similar_decisions` on the same response). `add` and `supersede` require `--title`; `update` appends rationale only and refuses it. `update` and `supersede` require `--affected-decision-id`.

`list[str]` flags (`--files-affected`, `--resolves-questions`) repeat: `--files-affected a.py --files-affected b.py`. `list[dict]` flags (`--rejected`) take a single JSON value: inline (`'[{...}]'`), `@file.json`, or `-` to read from stdin.
