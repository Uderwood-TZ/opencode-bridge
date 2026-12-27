<div align="center">

<img src="assets/hero.svg" alt="OpenCode Bridge" width="100%" />

[![Release v1.0.2](https://img.shields.io/badge/release-v1.0.2-268552?style=flat-square)](https://github.com/Uderwood-TZ/opencode-bridge/releases/tag/v1.0.2) [![Windows](https://img.shields.io/badge/Windows-local-1672AE?style=flat-square)](#quick-start) [![MCP](https://img.shields.io/badge/MCP-stdio-46556C?style=flat-square)](https://modelcontextprotocol.io/) [![MIT license](https://img.shields.io/badge/license-MIT-4C596A?style=flat-square)](LICENSE)

[Quick start](#quick-start) &nbsp;·&nbsp; [Tools](#tools) &nbsp;·&nbsp; [Models and reasoning](#model-and-reasoning-selection) &nbsp;·&nbsp; [Changelog](CHANGELOG.md) &nbsp;·&nbsp; [中文](#中文简介)

</div>

Delegate a review or a coding task to **`@OpenCode`** in your current workspace. The bridge uses the official [OpenCode ACP interface](https://opencode.ai/docs/cli/acp/) and the providers you already configured.

> `@OpenCode` Review the cancellation path in this project. Find a failing interleaving and suggest a regression test.

Use `list_models` to see reasoning options for the workspace. Keep the `job_id` to check progress and the `session_id` to resume the conversation later.

**Related projects** &nbsp;·&nbsp; [Example and setup](https://uderwood-tz.github.io/codex-bridges/projects/opencode/) &nbsp;·&nbsp; [All 11 plugins](https://uderwood-tz.github.io/codex-bridges/#marketplace)

Ask [Antigravity](https://github.com/Uderwood-TZ/antigravity-bridge) for a second review in plan mode, or explore a UI prototype in [Grok](https://github.com/Uderwood-TZ/grok-web-bridge) Build.

## What you can do

| Capability | Details |
| --- | --- |
| **Delegate** | Ask OpenCode to review a file, investigate a bug, or implement an authorized change in a specified workspace. |
| **Parallel work** | Up to four active tasks per MCP instance, each with a private ACP process. |
| **Keep talking** | Resume a saved OpenCode conversation by its session ID, including from a later Codex conversation. |
| **Choose your model and effort** | Discover live models and per-model reasoning levels, then explicitly select both. |
| **Stay in control** | Poll for partial output, cancel tasks, set timeouts, and inspect permission denials. |
| **Live discovery** | Inspect the actual bridge tool schemas, protocol version, and active instance through MCP. |
| **Stay on your desktop** | Windows subprocesses use `CREATE_NO_WINDOW`. The bridge does not interact with the GUI. |
| **Minimal setup** | Python standard library only. No proxy, API-key storage, or extra daemon required. |

## Quick start

### Prerequisites

- Windows with the ChatGPT/Codex desktop app and local plugin support.
- [OpenCode CLI](https://opencode.ai/docs/) or OpenCode Desktop with its bundled ACP-capable CLI.
- Python 3.10+ (the Codex runtime's bundled Python is detected when available).
- A working model configured in OpenCode. Provider usage and authentication follow your existing OpenCode setup.

### Install from GitHub

```powershell
codex plugin marketplace add Uderwood-TZ/opencode-bridge
codex plugin add opencode@opencode-bridge
```

<details>
<summary>Install from a local clone</summary>

```powershell
git clone https://github.com/Uderwood-TZ/opencode-bridge.git
cd opencode-bridge
codex plugin marketplace add .
codex plugin add opencode@opencode-bridge
```

</details>

Open a fresh local Codex conversation and choose **`@OpenCode`**. The plugin is an independent GitHub marketplace package.

### Try it

> `@OpenCode` Review this repository for concurrency bugs and explain the failure cases.

> `@OpenCode` Use a different model to independently check my mathematical derivation.

> `@OpenCode` Run the requested tests in the background, then return the failure details to Codex.

> `@OpenCode` Continue the earlier investigation using its saved OpenCode session.

## Tools

| MCP tool | Purpose |
| --- | --- |
| `status` | Discover the CLI version and complete an ACP handshake. |
| `list_tools` | Return the live MCP instance's exported tool descriptors, version, and instance ID. |
| `list_models` | Query currently enabled models in a workspace and the selected model's supported reasoning efforts. |
| `ask` | Start a task and wait up to 45 seconds for the answer. |
| `start_task` | Start a background task immediately and receive a job ID. |
| `get_task` | Poll a job, optionally waiting up to 45 seconds. |
| `cancel_task` | Request ACP cancellation and return the latest state. |
| `list_sessions` | List the workspace's saved OpenCode sessions, with cursor pagination when available. |

Both task entry points accept the following options.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `prompt` | Required | Task description. |
| `cwd` | Required | Existing absolute workspace directory. |
| `mode` | `plan` | OpenCode's plan agent for analysis, or `build` for authorized changes. |
| `model` | Workspace default | Optional enabled OpenCode model ID. |
| `reasoning_effort` | Model/session default | Optional exact reasoning-level ID advertised by the selected model. |
| `session_id` | New session | Optional existing session to resume in its project. |
| `timeout_seconds` | 600 | Prompt timeout, from 10 to 3600 seconds. |
| `permission_policy` | `deny` | Reject interactive permission prompts, or allow single-use approvals in explicitly authorized build tasks. |

Keep the returned `job_id` for polling and cancellation. Keep the `session_id` for conversation recovery. Jobs are tracked in the currently running MCP instance and expire when that instance closes. OpenCode saves its conversations independently. The bridge uses OS file locks to prevent overlapping prompts to the same saved session from different bridge instances.

### Model and reasoning selection

Ask `@OpenCode` to list the models enabled in your current workspace. Then query the desired model to see its current effort levels. Available levels vary by model and provider. The bridge sets the model first, queries its current configuration, and sets the requested effort via the official ACP config option. Explicit unsupported settings fail before a prompt is sent. Completed jobs report the confirmed `selection` for the model and reasoning effort.

> `@OpenCode` Use the selected model with its high reasoning effort to review this proof. Check the available configuration before starting.

Task results include the stop reason, errors, count of rejected permissions, and collected assistant text. Very long text is truncated at 200,000 characters with a visible flag. A provider request may continue briefly during cancellation while the agent handles the ACP notification.

## Configuration

The default discovery checks the PATH, then the versioned Windows Desktop CLI cache. Set either environment variable in the environment used to launch Codex if your installation needs an override.

| Variable | Purpose |
| --- | --- |
| `OPENCODE_CLI` | Absolute path to the official OpenCode executable. |
| `OPENCODE_BRIDGE_PYTHON` | Absolute path to a compatible Python executable. |
| `OPENCODE_BRIDGE_STATE` | Optional directory for per-session lock files. Use the same directory across instances. |

Structured messages travel over standard input and output. The bridge launches ACP with no network listener. OpenCode itself may call the configured model provider and tools.

### Permissions and workspace access

OpenCode's configured workspace, agents, tools, and access rules remain in effect. Plan mode is the OpenCode plan agent, whose exact capabilities depend on the user's configuration. Build mode should be used for authorized changes. The bridge rejects interactive permission requests by default and can optionally select single-use approvals for authorized build tasks. It never responds by opening a GUI or automatically granting permanent permissions.

Use different workspaces or isolated worktrees for simultaneous editing tasks. The bridge prevents overlapping prompts to a single saved session, but does not coordinate edits to the same files across separate sessions or external clients.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| CLI not found | Install OpenCode or supply `OPENCODE_CLI`. |
| Provider or authorization error | Check the provider configured in OpenCode. The bridge uses existing CLI authorization. |
| Session busy | Poll or cancel its existing task before resuming. |
| Unknown job | The original MCP instance may have closed. Find the saved session using `list_sessions`. |
| Plugin missing from the composer | Confirm installation with `codex plugin list`, then open a fresh local conversation. |
| Permission denied | Inspect the returned `permission_denials` and OpenCode's project permission settings. |

### Live tool inventory and direct MCP registration

The repository includes a doctor that queries Codex's **actual** MCP inventory in a thread, then invokes the returned `status` and `list_tools` tools to compare their live version and instance ID. From a local clone:

```powershell
python doctor.py
python doctor.py --refresh --live
```

`--refresh` requests the official MCP configuration reload from the running app-server control socket when available. If the socket is unavailable, the report identifies its scope as `fresh-app-server`; that check does not refresh a previously opened conversation. `--live` additionally makes a real model call and can consume provider quota.

If the bridge is installed but its namespace is missing from a new conversation, you can register it directly in the same Codex user MCP configuration while retaining the `@OpenCode` plugin:

```powershell
python doctor.py --register --refresh --live
```

The direct entry uses the current clone's server path. Keep that clone available and update it when upgrading. An existing conversation may retain its startup tool list until Codex refreshes or starts a new local conversation. The bridge cannot modify the host's already-issued tool definitions.

For removal of only the direct entry, use `codex mcp remove opencode`. The marketplace plugin can remain installed.

## Development

```powershell
python tests/smoke.py
# Optional live provider test (may consume model quota)
python tests/smoke.py --live
```

The offline smoke test verifies MCP initialization, tool discovery, invalid workspace handling, and cross-process session locking. The live test additionally exercises ACP initialization, concurrent prompts across independent MCP instances, saved session recovery, file creation in a temporary directory, and cancellation.

## Credits & license

OpenCode Bridge is an independent community project. It uses the official [OpenCode ACP protocol](https://opencode.ai/docs/cli/acp/) and [Model Context Protocol](https://modelcontextprotocol.io/). It is distributed under the [MIT License](LICENSE).

## 中文简介

用 [Antigravity](https://github.com/Uderwood-TZ/antigravity-bridge) 的 plan 模式复核修改，或在 [Grok](https://github.com/Uderwood-TZ/grok-web-bridge) Build 中推敲界面原型。 [查看示例](https://uderwood-tz.github.io/codex-bridges/projects/opencode/#zh) · [中文插件目录](https://uderwood-tz.github.io/codex-bridges/zh/#marketplace)

选择 `@OpenCode` 后，用 `list_models` 查看工作区可用的模型和推理档位。当前进程内用 `job_id` 查进度。跨对话继续时，请保留 `session_id`。

---

[Back to quick start](#quick-start) &nbsp;·&nbsp; [Release notes](https://github.com/Uderwood-TZ/opencode-bridge/releases) &nbsp;·&nbsp; [Report an issue](https://github.com/Uderwood-TZ/opencode-bridge/issues/new)
