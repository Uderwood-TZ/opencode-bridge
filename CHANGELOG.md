# Changelog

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
