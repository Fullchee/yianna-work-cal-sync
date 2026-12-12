# AGENTS.md

## Branch policy

**Always work on and commit to `main`.**

- Do not create feature branches, topic branches, or pull requests unless the user explicitly asks.
- Do not `git checkout -b`, do not `git switch -c`, do not push to any branch other than `main`.
- Commit directly to `main` and push to `origin main`.
- Keep history linear: do not rewrite or rebase published commits.

## What this project is

Syncs Yianna's UHN biochemistry shift schedule (a SharePoint `.xlsx`, republished
weekly) into her macOS Calendar (`yiannazhang01@gmail.com`).

Pipeline: Brave MV3 extension fetches the workbook with her existing session →
hands the bytes to a native messaging host → `parse_schedule.py` builds
`cache/events.json` → `write_calendar.jxa` writes Apple Calendar events.

Read `HANDOFF.md` first. It contains verified probe results, dead ends that must
not be re-explored, and the current blocker list.

## Hard rules

- **No `127.0.0.1` HTTP listener.** Brave's Local Network Access permission blocks
  it and hangs the caller. Native messaging only. See `HANDOFF.md` §6.
- **No Swift.** The Command Line Tools SDK and compiler on this machine are
  mismatched; nothing compiles. Use JXA (`osascript -l JavaScript`).
- **No LLM in the sync path.** Code→event mapping is a deterministic lookup in
  `resources/codes.json`.
- **Never delete calendar events that lack a `biochem-sync-id:` marker** in their
  notes. Only touch events this tool created.
- **Abort on zero parsed events.** Never wipe the calendar from a bad parse.
- **No file downloads.** The user will not enable a save dialog. Bytes move in memory.
- **Verify the workbook before parsing**: zip magic `50 4B 03 04` plus an `xl/`
  entry. A stale SharePoint session returns HTML with HTTP 200.
