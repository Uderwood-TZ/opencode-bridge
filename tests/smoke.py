"""Opt-in end-to-end tests. --live sends small prompts to the configured provider."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

SERVER = Path(__file__).resolve().parents[1] / "plugins" / "opencode" / "server.py"


def check_session_lock():
    sys.path.insert(0, str(SERVER.parent))
    import server
    session_id = "test-" + uuid.uuid4().hex
    with tempfile.TemporaryDirectory() as directory:
        previous = os.environ.get("OPENCODE_BRIDGE_STATE")
        os.environ["OPENCODE_BRIDGE_STATE"] = directory
        try:
            code = ("import server,sys; "
                    "lock=server.session_lock(sys.argv[1]); lock.__enter__(); lock.__exit__(None,None,None)")
            command = [sys.executable, "-c", code, session_id]
            with server.session_lock(session_id):
                blocked = subprocess.run(command, cwd=SERVER.parent, capture_output=True, timeout=10)
                assert blocked.returncode != 0 and b"session is busy" in blocked.stderr
            released = subprocess.run(command, cwd=SERVER.parent, capture_output=True, timeout=10)
            assert released.returncode == 0, released.stderr
        finally:
            if previous is None:
                os.environ.pop("OPENCODE_BRIDGE_STATE", None)
            else:
                os.environ["OPENCODE_BRIDGE_STATE"] = previous
    print("Cross-process session lock and release passed.", flush=True)


class MCP:
    def __init__(self):
        self.process = subprocess.Popen(
            [sys.executable, "-X", "utf8", str(SERVER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8",
        )
        self.next_id = 0

    def request(self, method, params):
        self.next_id += 1
        self.process.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params,
        }) + "\n")
        self.process.stdin.flush()
        result = json.loads(self.process.stdout.readline())["result"]
        if result.get("isError"):
            raise RuntimeError(result["content"][0]["text"])
        return result

    def call(self, name, **args):
        result = self.request("tools/call", {"name": name, "arguments": args})
        return json.loads(result["content"][0]["text"])

    def wait(self, result):
        deadline = time.monotonic() + 160
        while result["state"] in ("queued", "running") and time.monotonic() < deadline:
            result = self.call("get_task", job_id=result["job_id"], wait_seconds=5)
        print("Task", result["state"], result["stop_reason"], result["error"],
              repr(result["response"][:300]), flush=True)
        assert result["state"] == "completed", result
        return result

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=15)
        self.process.stdout.close()


def run(live):
    check_session_lock()
    bridge = MCP()
    other = None
    try:
        assert bridge.request("initialize", {"protocolVersion": "2025-03-26"})["serverInfo"]["name"] == "opencode"
        advertised = bridge.request("tools/list", {})["tools"]
        current = bridge.call("list_tools")
        assert len(advertised) == 8 and current["tools"] == advertised
        assert current["bridge_version"] == "1.0.2"
        try:
            bridge.call("start_task", prompt="test", cwd="relative/path")
        except RuntimeError:
            pass
        else:
            raise AssertionError("Relative workspace accepted")
        print("MCP handshake, discovery and invalid path checks passed.", flush=True)
        if not live:
            return
        other = MCP()
        other.request("initialize", {"protocolVersion": "2025-03-26"})
        with tempfile.TemporaryDirectory(prefix="opencode-bridge-smoke-") as cwd:
            status = bridge.call("status", cwd=cwd)
            print("ACP handshake:", status["cli_version"], flush=True)
            catalog = bridge.call("list_models", cwd=cwd)
            assert catalog["models"]
            model = catalog["selection"]["model"]
            options = [item["id"] for item in catalog["reasoning_efforts"]]
            effort = "high" if "high" in options else (options[0] if options else None)
            selected = {"model": model}
            if effort:
                selected["reasoning_effort"] = effort
            a = bridge.call("start_task", prompt="Remember the codeword ORBIT-742. Reply only ORBIT-742.", cwd=cwd, timeout_seconds=120, **selected)
            b = other.call("start_task", prompt="Reply only with the word PHOTON.", cwd=cwd, timeout_seconds=120)
            a = bridge.wait(a)
            b = other.wait(b)
            assert "ORBIT-742" in a["response"] and "PHOTON" in b["response"]
            assert a["selection"]["model"] == model
            if effort:
                assert a["selection"]["reasoning_effort"] == effort
            rejected = bridge.call("start_task", prompt="This must not run.", cwd=cwd,
                                   model=model, reasoning_effort="invalid-test-effort")
            while rejected["state"] in ("queued", "running"):
                rejected = bridge.call("get_task", job_id=rejected["job_id"], wait_seconds=5)
            assert rejected["state"] == "failed" and "Unavailable reasoning effort" in rejected["error"]
            assert not rejected["response"]
            assert a["session_id"] != b["session_id"]
            resumed = other.call("start_task", prompt="What was the codeword? Reply only with the codeword.", cwd=cwd, session_id=a["session_id"], timeout_seconds=120)
            resumed = other.wait(resumed)
            assert "ORBIT-742" in resumed["response"] and resumed["session_id"] == a["session_id"]
            saved = bridge.call("list_sessions", cwd=cwd)
            assert a["session_id"] in json.dumps(saved)
            build = bridge.call("start_task", prompt="Create one file named smoke.txt in this working directory containing BRIDGE-OK. Do not modify any other file. Reply DONE.", cwd=cwd, mode="build", timeout_seconds=120)
            build = bridge.wait(build)
            assert (Path(cwd) / "smoke.txt").read_text().strip() == "BRIDGE-OK"
            pending = bridge.call("start_task", prompt="Reply with a short poem about stars.", cwd=cwd)
            stopped = bridge.call("cancel_task", job_id=pending["job_id"])
            assert stopped["state"] == "cancelled", stopped
            print("Live model/effort selection, invalid effort rejection, parallel tasks, resume, saved sessions, file creation and cancel passed.", flush=True)
    finally:
        bridge.close()
        if other:
            other.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    run(parser.parse_args().live)
