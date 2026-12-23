"""A small stdio MCP server backed by OpenCode's official ACP command."""

import contextlib
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

VERSION = "1.0.2"
INSTANCE_ID = uuid.uuid4().hex
MAX_ACTIVE = 4
MAX_JOBS = 100
MAX_TEXT = 200_000
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ProtocolError(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


def find_cli():
    override = os.environ.get("OPENCODE_CLI")
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            raise ProtocolError("OPENCODE_CLI does not point to a file.")
        return str(path.resolve())
    for name in ("opencode.exe", "opencode-cli.exe", "opencode", "opencode-cli"):
        candidate = shutil.which(name)
        if candidate and Path(candidate).suffix.lower() not in (".cmd", ".bat"):
            return candidate
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
        candidates = list((root / "rune-opencode.stable/cli").glob("*/opencode-cli.exe"))
        if candidates:
            return str(max(candidates, key=lambda path: path.stat().st_mtime))
    raise ProtocolError("OpenCode CLI not found. Install OpenCode or set OPENCODE_CLI.")


def working_directory(value=None):
    if not value:
        raise ValueError("Pass an absolute workspace directory.")
    path = Path(value).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("cwd must be an existing absolute directory.")
    return str(path.resolve())


@contextlib.contextmanager
def session_lock(session_id):
    """Prevent two bridge instances from prompting the same saved session."""
    root = Path(os.environ.get("OPENCODE_BRIDGE_STATE", Path.home() / ".opencode-bridge"))
    root.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(session_id.encode("utf-8")).hexdigest() + ".lock"
    with (root / name).open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ProtocolError("This OpenCode session is busy in another bridge task.") from exc
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


class ACP:
    def __init__(self, cwd, on_update=None, permission_policy="deny"):
        self.process = subprocess.Popen(
            [find_cli(), "acp"], cwd=cwd, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", errors="replace", bufsize=1,
            creationflags=CREATE_NO_WINDOW,
        )
        self.messages = queue.Queue(maxsize=2048)
        self.closed = threading.Event()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.next_id = 0
        self.on_update = on_update
        self.session_id = None
        self.permission_policy = permission_policy
        self.denied = 0
        self.capabilities = {}
        self.config_options = []

    def _enqueue(self, item):
        while not self.closed.is_set():
            try:
                self.messages.put(item, timeout=0.2)
                break
            except queue.Full:
                pass

    def _read(self):
        try:
            for line in self.process.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict):
                    self._enqueue(message)
        finally:
            self._enqueue(None)

    def send(self, message):
        self.process.stdin.write(json.dumps(message, ensure_ascii=True) + "\n")
        self.process.stdin.flush()

    def notify(self, method, params):
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def handle(self, message):
        method = message["method"]
        params = message.get("params", {})
        if method == "session/update" and params.get("sessionId") == self.session_id:
            update = params.get("update", {})
            if update.get("sessionUpdate") == "config_option_update":
                self.remember_config(update)
        if (method == "session/update" and self.on_update
                and params.get("sessionId") == self.session_id):
            self.on_update(params.get("update", {}))
        if "id" not in message:
            return
        response = {"jsonrpc": "2.0", "id": message["id"]}
        if method == "session/request_permission":
            options = params.get("options", [])
            wanted = "allow_once" if self.permission_policy == "allow_once" else "reject_once"
            option = next((item for item in options if item.get("kind") == wanted), None)
            if self.permission_policy != "allow_once" or not option:
                self.denied += 1
            outcome = {"outcome": "cancelled"}
            if option:
                outcome = {"outcome": "selected", "optionId": option["optionId"]}
            response["result"] = {"outcome": outcome}
        else:
            # No client-provided file, terminal, authentication, or UI capabilities.
            response["error"] = {"code": -32601, "message": "Client capability unavailable"}
        self.send(response)

    def request(self, method, params, timeout=30, cancel=None):
        self.next_id += 1
        request_id = self.next_id
        self.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        cancelling = False
        timed_out = False
        while True:
            now = time.monotonic()
            if not cancelling and (now >= deadline or (cancel and cancel.is_set())):
                timed_out = now >= deadline and not (cancel and cancel.is_set())
                if method != "session/prompt":
                    if timed_out:
                        raise TimeoutError("ACP request timed out: " + method)
                    raise Cancelled("Task cancelled.")
                cancelling = True
                deadline = now + 5
                self.notify("session/cancel", {"sessionId": params["sessionId"]})
            if cancelling and now >= deadline:
                if timed_out:
                    raise TimeoutError("OpenCode prompt timed out.")
                raise Cancelled("Task cancelled.")
            try:
                message = self.messages.get(timeout=min(0.2, max(0.01, deadline - now)))
            except queue.Empty:
                continue
            if message is None:
                if cancelling:
                    if timed_out:
                        raise TimeoutError("OpenCode prompt timed out.")
                    raise Cancelled("Task cancelled.")
                raise ProtocolError("OpenCode ACP exited before responding to " + method)
            if "method" in message:
                self.handle(message)
            elif message.get("id") == request_id:
                if cancelling:
                    if timed_out:
                        raise TimeoutError("OpenCode prompt timed out.")
                    raise Cancelled("Task cancelled.")
                if "error" in message:
                    error = message["error"]
                    raise ProtocolError(f"{method}: {error.get('code')} {error.get('message')}")
                return message.get("result") or {}

    def initialize(self, cancel=None):
        response = self.request("initialize", {
            "protocolVersion": 1, "clientCapabilities": {},
            "clientInfo": {"name": "opencode-bridge", "version": VERSION},
        }, cancel=cancel)
        self.capabilities = response.get("agentCapabilities", {})
        if response.get("protocolVersion") != 1:
            raise ProtocolError("Unsupported ACP protocol version.")
        return response

    def remember_config(self, result):
        if isinstance(result.get("configOptions"), list):
            self.config_options = result["configOptions"]

    def set_option(self, config_id, value, cancel=None):
        result = self.request("session/set_config_option", {
            "sessionId": self.session_id, "configId": config_id, "value": value,
        }, cancel=cancel)
        self.remember_config(result)
        if current_option(self.config_options, config_id) != value:
            raise ProtocolError(f"OpenCode did not confirm {config_id}={value}. No prompt was sent.")

    def close(self):
        self.closed.set()
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
        self.reader.join(timeout=2)
        self.process.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class Job:
    def __init__(self, args):
        self.id = uuid.uuid4().hex
        self.args = args
        self.cancel = threading.Event()
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.state = "queued"
        self.session_id = args.get("session_id")
        self.text = ""
        self.truncated = False
        self.stop_reason = None
        self.error = None
        self.denied = 0
        self.tool_updates = 0
        self.selection = None

    def update(self, update):
        with self.lock:
            kind = update.get("sessionUpdate")
            if kind == "agent_message_chunk":
                chunk = update.get("content", {}).get("text", "")
                available = MAX_TEXT - len(self.text)
                self.text += chunk[:available]
                self.truncated |= len(chunk) > available
            elif kind in ("tool_call", "tool_call_update"):
                self.tool_updates += 1

    def snapshot(self):
        with self.lock:
            return {
                "bridge_version": VERSION, "instance_id": INSTANCE_ID,
                "job_id": self.id, "state": self.state, "session_id": self.session_id,
                "cwd": self.args["cwd"], "response": self.text,
                "response_truncated": self.truncated, "stop_reason": self.stop_reason,
                "error": self.error, "permission_denials": self.denied,
                "tool_updates": self.tool_updates,
                "selection": self.selection,
            }


jobs = {}
jobs_lock = threading.Lock()
shutdown_event = threading.Event()


def config_option(options, config_id):
    return next((item for item in options if item.get("id") == config_id), {})


def current_option(options, config_id):
    return config_option(options, config_id).get("currentValue")


def available_options(options, config_id):
    def flatten(items):
        for item in items:
            if "value" in item:
                yield {"id": item["value"], "name": item.get("name", item["value"])}
            elif isinstance(item.get("options"), list):
                yield from flatten(item["options"])
    return list(flatten(config_option(options, config_id).get("options", [])))


def configure_session(client, session_id, opened, mode, model, effort, cancel=None):
    client.session_id = session_id
    client.remember_config(opened)
    client.request("session/set_mode", {
        "sessionId": session_id, "modeId": mode,
    }, cancel=cancel)
    models = available_options(client.config_options, "model")
    model_ids = [item["id"] for item in models]
    if model and model not in model_ids:
        # ACP also supports a model/variant suffix. Keep that syntax compatible.
        matched = next((item for item in sorted(model_ids, key=len, reverse=True)
                        if model.startswith(item + "/")), None)
        if matched:
            suffix = model[len(matched) + 1:]
            if effort and effort != suffix:
                raise ValueError("Conflicting model variant and reasoning_effort.")
            model, effort = matched, suffix
        else:
            raise ValueError("Unavailable OpenCode model: " + model + ". Use list_models.")
    if model:
        client.set_option("model", model, cancel)
    if effort:
        allowed = [item["id"] for item in available_options(client.config_options, "effort")]
        if effort not in allowed:
            raise ValueError("Unavailable reasoning effort for this model: " + effort
                             + ". Available: " + (", ".join(allowed) or "(none)"))
        client.set_option("effort", effort, cancel)
    return {"model": current_option(client.config_options, "model"),
            "reasoning_effort": current_option(client.config_options, "effort"),
            "mode": mode}


def list_models(cwd, model=None, mode="plan"):
    """Read the workspace's live model catalog and effort levels for one model."""
    directory = working_directory(cwd)
    if mode not in ("plan", "build"):
        raise ValueError("Unsupported mode.")
    with ACP(directory) as client:
        client.initialize()
        opened = client.request("session/new", {"cwd": directory, "mcpServers": []})
        session_id = opened["sessionId"]
        try:
            selected = configure_session(client, session_id, opened, mode, model, None)
            return {"bridge_version": VERSION, "selection": selected,
                    "models": available_options(client.config_options, "model"),
                    "reasoning_efforts": available_options(client.config_options, "effort")}
        finally:
            # Delete only the empty session created for this inventory query.
            if "delete" in client.capabilities.get("sessionCapabilities", {}):
                client.request("session/delete", {"sessionId": session_id})


def run_job(job):
    args = job.args
    client = None
    try:
        with job.lock:
            job.state = "running"
        if job.cancel.is_set():
            raise Cancelled("Task cancelled.")
        old_session = args.get("session_id")
        with contextlib.ExitStack() as stack:
            if old_session:
                stack.enter_context(session_lock(old_session))
            client = stack.enter_context(ACP(args["cwd"], permission_policy=args["permission_policy"]))
            client.initialize(job.cancel)
            params = {"cwd": args["cwd"], "mcpServers": []}
            if old_session:
                params["sessionId"] = old_session
                method = "session/resume"
                if "resume" not in client.capabilities.get("sessionCapabilities", {}):
                    method = "session/load"
                created = client.request(method, params, cancel=job.cancel)
                session_id = old_session
            else:
                created = client.request("session/new", params, cancel=job.cancel)
                session_id = created["sessionId"]
                stack.enter_context(session_lock(session_id))
                with job.lock:
                    job.session_id = session_id
            selected = configure_session(client, session_id, created, args["mode"],
                                         args.get("model"), args.get("reasoning_effort"), job.cancel)
            with job.lock:
                job.selection = selected
            # Ignore replayed history during session/load; collect only this prompt.
            client.session_id = session_id
            client.on_update = job.update
            result = client.request("session/prompt", {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": args["prompt"]}],
            }, timeout=args["timeout_seconds"], cancel=job.cancel)
            with job.lock:
                job.stop_reason = result.get("stopReason")
                final_state = ("cancelled" if job.stop_reason == "cancelled" else
                               "completed" if job.stop_reason == "end_turn" else "stopped")
        with job.lock:
            job.state = final_state
    except Exception as exc:
        with job.lock:
            job.state = ("cancelled" if isinstance(exc, Cancelled) else
                         "timed_out" if isinstance(exc, TimeoutError) else "failed")
            job.error = str(exc)
    finally:
        with job.lock:
            job.denied = client.denied if client else 0
        job.done.set()


def start_task(prompt, cwd, mode="plan", model=None, session_id=None,
               timeout_seconds=600, permission_policy="deny", reasoning_effort=None):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a nonempty string.")
    if mode not in ("plan", "build") or permission_policy not in ("deny", "allow_once"):
        raise ValueError("Unsupported mode or permission policy.")
    if not isinstance(timeout_seconds, int) or not 10 <= timeout_seconds <= 3600:
        raise ValueError("timeout_seconds must be an integer between 10 and 3600.")
    if mode == "plan" and permission_policy != "deny":
        raise ValueError("Plan mode does not grant interactive permissions.")
    if any(value is not None and (not isinstance(value, str) or not value)
           for value in (model, reasoning_effort)):
        raise ValueError("Model and reasoning_effort must be nonempty strings.")
    args = dict(prompt=prompt, cwd=working_directory(cwd), mode=mode, model=model,
                reasoning_effort=reasoning_effort,
                session_id=session_id, timeout_seconds=timeout_seconds,
                permission_policy=permission_policy)
    job = Job(args)
    with jobs_lock:
        if shutdown_event.is_set():
            raise ProtocolError("The bridge is shutting down.")
        active = [other for other in jobs.values() if not other.done.is_set()]
        if len(active) >= MAX_ACTIVE:
            raise ProtocolError("Four bridge tasks are active. Poll or cancel a task and retry.")
        if session_id and any(other.snapshot()["session_id"] == session_id for other in active):
            raise ProtocolError("This session already has an active bridge task.")
        for job_id in list(jobs):
            if len(jobs) < MAX_JOBS:
                break
            if jobs[job_id].done.is_set():
                del jobs[job_id]
        jobs[job.id] = job
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return job.snapshot()


def get_job(job_id):
    with jobs_lock:
        if job_id not in jobs:
            raise ValueError("Unknown job in this MCP instance. Resume using its OpenCode session ID.")
        return jobs[job_id]


def get_task(job_id, wait_seconds=0):
    if not isinstance(wait_seconds, int) or not 0 <= wait_seconds <= 45:
        raise ValueError("wait_seconds must be an integer between 0 and 45.")
    job = get_job(job_id)
    job.done.wait(wait_seconds)
    return job.snapshot()


def cancel_task(job_id):
    job = get_job(job_id)
    if not job.done.is_set():
        job.cancel.set()
        job.done.wait(8)
    return job.snapshot()


def ask(**args):
    result = start_task(**args)
    return get_task(result["job_id"], wait_seconds=45)


def status(cwd=None):
    directory = working_directory(cwd or tempfile.gettempdir())
    cli = find_cli()
    version = subprocess.run([cli, "--version"], cwd=directory,
                             capture_output=True, text=True, timeout=10,
                             check=True, creationflags=CREATE_NO_WINDOW).stdout.strip()
    with ACP(directory) as client:
        agent = client.initialize()
    with jobs_lock:
        active_count = sum(not job.done.is_set() for job in jobs.values())
    return {"bridge_version": VERSION, "cli_version": version, "acp": agent,
            "instance_id": INSTANCE_ID, "tools": list(TOOLS),
            "active_tasks": active_count,
            "max_active_tasks": MAX_ACTIVE}


def list_sessions(cwd, cursor=None):
    directory = working_directory(cwd)
    with ACP(directory) as client:
        client.initialize()
        params = {"cwd": directory}
        if cursor:
            params["cursor"] = cursor
        return client.request("session/list", params)


def schema(properties, required=()):
    return {"type": "object", "properties": properties,
            "required": list(required), "additionalProperties": False}


def tool_inventory():
    return [{"name": name, "description": description, "inputSchema": tool_schema}
            for name, (_, description, tool_schema) in TOOLS.items()]


def list_tools():
    """Report precisely the descriptors used to answer MCP tools/list."""
    return {"bridge_version": VERSION, "instance_id": INSTANCE_ID,
            "tools": tool_inventory()}


STRING = {"type": "string"}
TASK_FIELDS = {
    "prompt": {"type": "string", "description": "Independent task or follow-up."},
    "cwd": {"type": "string", "description": "Absolute target workspace directory."},
    "mode": {"type": "string", "enum": ["plan", "build"], "default": "plan"},
    "model": {"type": "string", "description": "Exact provider/model ID from live list_models."},
    "reasoning_effort": {"type": "string", "description": "Exact effort ID supported by the selected model, from list_models. Omit to keep the session/model default."},
    "session_id": {"type": "string", "description": "Resume a saved OpenCode session in its workspace."},
    "timeout_seconds": {"type": "integer", "minimum": 10, "maximum": 3600, "default": 600},
    "permission_policy": {"type": "string", "enum": ["deny", "allow_once"], "default": "deny"},
}
TASK_SCHEMA = schema(TASK_FIELDS, ("prompt", "cwd"))
TOOLS = {
    "status": (status, "Check the local OpenCode CLI and ACP handshake.", schema({"cwd": STRING})),
    "list_tools": (list_tools, "Inspect the live OpenCode bridge tool names, schemas, version and instance ID.", schema({})),
    "list_models": (list_models, "List the live workspace models and reasoning efforts available for a selected model.",
                    schema({"cwd": STRING, "model": STRING, "mode": {"type": "string", "enum": ["plan", "build"]}}, ("cwd",))),
    "ask": (ask, "Start an OpenCode task and wait up to 45 seconds. Poll job_id if unfinished.", TASK_SCHEMA),
    "start_task": (start_task, "Start a background OpenCode task and immediately return its job ID.", TASK_SCHEMA),
    "get_task": (get_task, "Get a task's current output and state; optionally wait for completion.",
                 schema({"job_id": STRING, "wait_seconds": {"type": "integer", "minimum": 0, "maximum": 45}}, ("job_id",))),
    "cancel_task": (cancel_task, "Cancel an active task via ACP and return its last state.",
                    schema({"job_id": STRING}, ("job_id",))),
    "list_sessions": (list_sessions, "List saved OpenCode sessions for a workspace, including their IDs.",
                      schema({"cwd": STRING, "cursor": STRING}, ("cwd",))),
}


def dispatch(message):
    method = message.get("method")
    params = message.get("params", {})
    if method == "initialize":
        requested = params.get("protocolVersion", "2024-11-05")
        supported = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        return {"protocolVersion": requested if requested in supported else supported[-1],
                "capabilities": {"tools": {}}, "serverInfo": {"name": "opencode", "version": VERSION}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": tool_inventory()}
    if method == "tools/call":
        try:
            function = TOOLS[params["name"]][0]
            result = function(**params.get("arguments", {}))
        except Exception as exc:
            return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
    raise ProtocolError("Unknown MCP method: " + str(method))


def reply(message, output_lock):
    response = {"jsonrpc": "2.0", "id": message["id"]}
    try:
        response["result"] = dispatch(message)
    except Exception as exc:
        response["error"] = {"code": -32601, "message": str(exc)}
    with output_lock:
        print(json.dumps(response, ensure_ascii=True), flush=True)


def main():
    output_lock = threading.Lock()
    workers = ThreadPoolExecutor(max_workers=8)
    try:
        for line in sys.stdin:
            try:
                message = json.loads(line)
                if not isinstance(message, dict) or "id" not in message:
                    continue
            except ValueError:
                continue
            if message.get("method") == "tools/call":
                workers.submit(reply, message, output_lock)
            else:
                reply(message, output_lock)
    finally:
        with jobs_lock:
            shutdown_event.set()
            active = list(jobs.values())
        for job in active:
            if not job.done.is_set():
                job.cancel.set()
        deadline = time.monotonic() + 10
        for job in active:
            job.done.wait(max(0, deadline - time.monotonic()))
        workers.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    main()
