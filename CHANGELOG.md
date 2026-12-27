# Changelog

### Documentation · 2026-12-28

- Added an English and Chinese guide with a worked example and setup requirements. Linked Antigravity and Grok for related workflows. Existing commands, defaults and plugin versions are unchanged.

### Documentation · 2026-12-25

- Added a project banner, direct links to setup and tools, and a worked Codex prompt. The Chinese overview covers the default workflow.
- Added a cancellation-review example and made the difference between a live job ID and a resumable OpenCode session ID visible before installation.

## 1.0.2

- Added `list_models` for live workspace-specific model discovery and model-dependent reasoning effort options from OpenCode ACP.
- Added explicit `reasoning_effort` on both `ask` and `start_task`, including resumed sessions. Model selection precedes effort selection because supported levels can change when the model changes.
- Verify the effective model and effort from the ACP configuration response before sending a prompt. Unavailable choices fail without submitting the task; no silent model or effort fallback.
- Added confirmed `selection` to job responses, preserved prior model/variant syntax, and removed empty temporary model-catalog sessions when the installed ACP supports session deletion.
- Updated the plugin skill, tool schemas, doctor and smoke tests. The doctor now validates eight tools and can select an exact model and reasoning effort in a real Codex MCP call.

## 1.0.1

- Added `list_tools`, which reports the actual MCP tool descriptors from the current bridge instance using the same source as the protocol's `tools/list` response. The inventory cannot drift from the registered tool table.
- Added a bridge version and instance identifier to status and job results, so a client can distinguish an old process from the currently installed release.
- Added `doctor.py` to query Codex's thread-scoped MCP inventory and check that it matches the live OpenCode server's own inventory, version, and instance ID. It can also run a real model task.
- Added an optional direct user-level MCP registration using the official `codex mcp add` command. This provides the same namespace even when the marketplace plugin is not selected by a new conversation.
- Added official app-server MCP reload support when its running control socket is accessible, with explicit reporting of fresh-app-server verification when it is unavailable. This avoids presenting a fresh process as proof that an already-open conversation updated.
- Added a regression check that compares MCP discovery with the live self-reported tool inventory. Kept the existing cross-process session-lock and live parallel-task checks.
- Fixed Windows diagnostic cleanup by closing the app-server connection before removing its temporary workspace.

## 1.0.0

Initial public release.

- Added a dependency-free Python MCP bridge to the official OpenCode ACP subprocess.
- Added Windows discovery for standalone OpenCode and the versioned CLI bundled with OpenCode Desktop, with an explicit executable override.
- Added a local Codex marketplace and `@OpenCode` plugin, including task delegation guidance.
- Resolved a Windows Codex startup failure caused by using an unresolved plugin-root placeholder in the legacy MCP configuration. The package uses a plugin-relative working directory and a relative launcher.
- Added asynchronous tasks, output polling, bounded response collection, explicit timeouts, and ACP cancellation.
- Added up to four concurrent tasks per MCP instance and cross-process session locking to avoid overlapping prompts to the same saved session.
- Added saved-session listing and follow-up conversations, using ACP resume where supported and load as a compatibility fallback.
- Added configurable models and plan/build agent selection. Interactive permissions are denied by default, with optional single-use approvals for authorized build tasks.
- Added Windows hidden subprocess execution, process cleanup, protocol smoke checks, an OS session-lock regression check, and an opt-in live provider test across two independent MCP instances in a disposable directory.
- Published generic configuration and source code under the MIT license, without embedding local paths, provider credentials, or conversation data.
