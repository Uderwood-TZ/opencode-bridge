"""Inspect the actual Codex MCP registry and optionally install a direct entry.

This tool does not manipulate the Codex desktop. If its control socket is
unavailable, it labels fresh app-server verification separately.
"""

import argparse
import json
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parent
SERVER = ROOT / "plugins" / "opencode" / "server.py"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXPECTED_VERSION = json.loads(
    (SERVER.parent / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
)["version"]
EXPECTED_TOOLS = {"status", "list_tools", "list_models", "ask", "start_task", "get_task",
                  "cancel_task", "list_sessions"}


class RPC:
    def __init__(self, command):
        self.process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace", creationflags=CREATE_NO_WINDOW,
        )
        self.messages = queue.Queue()
        self.counter = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.process.stdout:
                try:
                    self.messages.put(json.loads(line))
                except ValueError:
                    continue
        finally:
            self.messages.put(None)

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def request(self, method, params=None, timeout=35):
        self.counter += 1
        message = {"jsonrpc": "2.0", "id": self.counter, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        deadline = time.monotonic() + timeout
        while True:
            try:
                incoming = self.messages.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty as exc:
                raise RuntimeError("Codex timed out during " + method) from exc
            if incoming is None:
                raise RuntimeError("Codex closed the RPC connection during " + method)
            if incoming.get("id") != self.counter:
                continue
            if "error" in incoming:
                raise RuntimeError(method + ": " + str(incoming["error"]))
            return incoming.get("result", {})

    def initialize(self, timeout=10):
        self.request("initialize", {
            "clientInfo": {"name": "opencode-bridge-doctor", "version": EXPECTED_VERSION},
            "capabilities": {"experimentalApi": True},
        }, timeout=timeout)
        self.send({"jsonrpc": "2.0", "method": "initialized"})

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=5)
        self.process.stdout.close()


def register_direct(codex):
    """Register a stable clone-relative server through the supported Codex CLI."""
    subprocess.run([codex, "mcp", "add", "opencode", "--",
                    sys.executable, "-X", "utf8", str(SERVER)],
                   check=True, timeout=30, creationflags=CREATE_NO_WINDOW)


def tool_call(rpc, thread_id, tool, arguments=None):
    reply = rpc.request("mcpServer/tool/call", {
        "threadId": thread_id, "server": "opencode", "tool": tool,
        "arguments": arguments or {},
    }, timeout=75)
    if reply.get("isError"):
        raise RuntimeError(str(reply.get("content")))
    return json.loads(reply["content"][0]["text"])


def inspect(codex, refresh=False, thread_id=None, live=False, model=None, reasoning_effort=None):
    proxy = RPC([codex, "app-server", "proxy"])
    try:
        proxy.initialize(timeout=5)
    except (RuntimeError, OSError):
        proxy.close()
        if thread_id:
            raise RuntimeError("The running Codex control socket is unavailable; "
                               "cannot inspect that existing thread.")
        scope = "fresh-app-server"
        rpc = RPC([codex, "app-server", "--listen", "stdio://"])
        rpc.initialize()
    else:
        scope = "running-app-server"
        rpc = proxy

    workspace = tempfile.TemporaryDirectory(prefix="opencode-doctor-", ignore_cleanup_errors=True)
    try:
        refreshed = False
        if refresh and scope == "running-app-server":
            rpc.request("config/mcpServer/reload")
            refreshed = True
        cwd = workspace.name
        selected = thread_id
        if not selected:
            result = rpc.request("thread/start", {"ephemeral": True, "cwd": cwd})
            selected = result["thread"]["id"]
        result = rpc.request("mcpServerStatus/list", {
            "serverName": "opencode", "threadId": selected,
            "detail": "toolsAndAuthOnly", "limit": 100,
        })
        servers = [item for item in result.get("data", []) if item.get("name") == "opencode"]
        if not servers:
            raise RuntimeError("OpenCode is absent from the selected thread MCP inventory.")
        advertised = set(servers[0].get("tools", {}))
        if advertised != EXPECTED_TOOLS:
            raise RuntimeError("Unexpected host tool inventory: " + str(sorted(advertised)))
        status = tool_call(rpc, selected, "status", {"cwd": cwd})
        inventory = tool_call(rpc, selected, "list_tools")
        if status["bridge_version"] != EXPECTED_VERSION or inventory["bridge_version"] != EXPECTED_VERSION:
            raise RuntimeError("The host is running an unexpected OpenCode bridge version.")
        if inventory["instance_id"] != status["instance_id"]:
            raise RuntimeError("Status and inventory came from different MCP instances.")
        if {tool["name"] for tool in inventory["tools"]} != advertised:
            raise RuntimeError("MCP host and live server tool inventories differ.")
        report = {"scope": scope, "running_host_refreshed": refreshed,
                  "bridge_version": status["bridge_version"],
                  "cli_version": status["cli_version"], "tools": sorted(advertised)}
        if live:
            catalog_args = {"cwd": cwd}
            if model:
                catalog_args["model"] = model
            catalog = tool_call(rpc, selected, "list_models", catalog_args)
            model = catalog["selection"]["model"]
            efforts = [item["id"] for item in catalog["reasoning_efforts"]]
            effort = reasoning_effort or ("high" if "high" in efforts else (efforts[0] if efforts else None))
            arguments = {
                "prompt": "Reply exactly OPENCODE-LIVE-OK. Do not call tools or modify files.",
                "cwd": cwd, "timeout_seconds": 120, "model": model,
            }
            if effort:
                arguments["reasoning_effort"] = effort
            answer = tool_call(rpc, selected, "ask", arguments)
            while answer["state"] in ("queued", "running"):
                answer = tool_call(rpc, selected, "get_task", {
                    "job_id": answer["job_id"], "wait_seconds": 15,
                })
            report["live_model_response"] = answer["response"]
            report["model_count"] = len(catalog["models"])
            report["selection"] = answer["selection"]
            if answer["state"] != "completed" or "OPENCODE-LIVE-OK" not in answer["response"]:
                raise RuntimeError("Live OpenCode call did not complete as expected.")
            if answer["selection"]["model"] != model or (effort and answer["selection"]["reasoning_effort"] != effort):
                raise RuntimeError("OpenCode did not use the requested model and reasoning effort.")
        return report
    finally:
        # Close the app-server connection before removing its workspace on Windows.
        rpc.close()
        workspace.cleanup()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", action="store_true",
                        help="Register OpenCode directly in Codex's user MCP configuration.")
    parser.add_argument("--refresh", action="store_true",
                        help="Request reload from the currently running app server if reachable.")
    parser.add_argument("--thread-id", help="Inspect an existing thread through the running host.")
    parser.add_argument("--live", action="store_true", help="Also invoke a real model prompt.")
    parser.add_argument("--model", help="Select an enabled model for the live test.")
    parser.add_argument("--reasoning-effort", help="Select an available effort for the live test.")
    args = parser.parse_args()
    codex = shutil.which("codex.exe") or shutil.which("codex")
    if not codex:
        parser.error("Codex CLI was not found on PATH.")
    if args.register:
        register_direct(codex)
    report = inspect(codex, refresh=args.refresh, thread_id=args.thread_id, live=args.live,
                     model=args.model, reasoning_effort=args.reasoning_effort)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
