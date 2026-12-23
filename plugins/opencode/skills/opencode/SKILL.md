---
name: opencode
description: Use the local OpenCode ACP agent for delegated coding, analysis, independent review and follow-up conversations when the user mentions OpenCode.
---

Use the OpenCode MCP tools supplied by this plugin. Pass the absolute directory of the user's intended workspace. Use `status` to diagnose connectivity and `list_tools` to read the descriptors from the active MCP instance. If the host does not expose the OpenCode namespace, check the actual host tool inventory and use the repository's doctor to diagnose the installation. A configured plugin is not proof that a previously opened conversation has discovered it.

Use `ask` for short tasks, and `start_task` followed by `get_task` for long or parallel work. Poll unfinished jobs until a terminal state. Keep both the job ID and the OpenCode session ID. A later conversation can resume with `session_id` in the same workspace, and `list_sessions` can recover saved IDs. Avoid simultaneously delegating edits to the same files.

Use `list_models` with the target workspace to retrieve its live provider/model IDs. Query again with the requested model to get exactly its supported reasoning effort IDs. Pass the chosen `model` and `reasoning_effort` to `ask` or `start_task`. Preserve explicit user preferences and verify the returned `selection`. If the user names a level or model that is unavailable, report the actual choices. Do not substitute silently.

Select `plan` for questions, analysis, and reviews. Select `build` when the user authorizes changes. For explicitly authorized interactive tool permissions, `permission_policy=allow_once` accepts only single-use ACP requests. Otherwise keep the default `deny`. A plan agent is controlled by the user's OpenCode configuration.

Use `cancel_task` when the user requests cancellation. Treat partial output, timeouts, permission denials, and nonstandard stop reasons as such. Verify any material code changes independently. If the CLI reports a provider or authentication problem, report it without exposing credentials or launching a login UI.

Use only headless ACP calls. Do not open or manipulate the OpenCode desktop application.
