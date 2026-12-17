# CLAUDE.md

@AGENTS.md

## Notes for Claude

- **Helping an admin set up the server.** Follow "How to help an admin set it up" in
  AGENTS.md. Never ask for, echo or write an API key into chat or files; point the admin to
  `tgcli auth login` or their MCP client's config instead.
- **Answering tenant questions with these tools.** Prefer `who_can_access` and `user_access`
  for access questions, and say when a result was truncated.
- **Changing the code.** Run the tests before and after, keep the server read-only, and add a
  CHANGELOG line under `[Unreleased]`.
