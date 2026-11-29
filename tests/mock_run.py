"""Local end-to-end test with a fake evaluator and a scripted fake model.

No Docker, no model key, no task data: the "task container" is a temporary
folder on this machine, and the model is a tiny HTTP server that streams
scripted Chat Completions replies. It checks the protocol and the pipeline:
recon -> plan -> work -> file check -> verify (FIX) -> fix -> verify (PASS).

Run from the repository root:
  uv run --with openai==3.26.1 --with websockets==15.0.1 python tests/mock_run.py
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import websockets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port() -> int:
  with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    return s.getsockname()[1]


CALLS: list[str] = []


def script(messages: list[dict]) -> dict:
  """Chooses the fake model's reply from the conversation so far."""
  system = messages[0]["content"]
  if isinstance(system, list):
    system = system[0]["text"]
  last = messages[-1]
  def text_of(m):
    c = m.get("content")
    if isinstance(c, list):
      return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""
  sandbox = os.environ["MOCK_SANDBOX"]
  report = f"{sandbox}/out/report.md"
  if "lead engineer planning" in system:
    CALLS.append("plan")
    if last["role"] == "user" and "Inspect the files" in text_of(last):
      return {"tool": ("bash", {"command": "ls -la"})}
    plan = {
        "deliverables": [{"path": report, "format": "md", "must_contain": "the beam check"}],
        "requirements": [{"id": "R1", "clauses": ["C1"], "text": "write the report", "hard": True,
                          "check": "open it"}],
        "inputs": [], "method": ["M = wL^2/8"], "units": "SI", "assumptions": [], "risks": [],
    }
    return {"text": "Plan:\n```json\n" + json.dumps(plan) + "\n```"}
  if "independent checking engineer" in system:
    CALLS.append("verify")
    if last["role"] != "tool":
      return {"tool": ("read_file", {"path": report})}
    ok = "FIXED" in text_of(last)
    verdict = {"verdict": "PASS" if ok else "FIX", "items": [] if ok else [
        {"id": "C2", "status": "wrong", "evidence": "report.md", "fix": "M must be 12.5 kN*m, not 10",
         "blocking": True}], "recomputed": []}
    return {"text": "```json\n" + json.dumps(verdict) + "\n```"}
  if "expert engineer doing a task" in system:
    CALLS.append("work")
    if last["role"] == "tool":
      return {"text": f"Delivered {report}: bending moment M = 12.5 kN*m (w = 10 kN/m, L = 3.16 m)."}
    fixing = "independent checker reviewed" in text_of(last)
    body = "# Beam check\nM = 12.5 kN*m FIXED\n" if fixing else "# Beam check\nM = 10 kN*m DRAFT\n"
    return {"tool": ("write_file", {"path": report, "content": body})}
  CALLS.append("other")
  return {"text": "done"}


class Model(BaseHTTPRequestHandler):
  def log_message(self, *a):
    pass

  def do_POST(self):
    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
    assert body.get("reasoning_effort") in ("high", "max", "medium", "low"), body.get("reasoning_effort")
    reply = script(body["messages"])
    self.send_response(200)
    self.send_header("Content-Type", "text/event-stream")
    self.end_headers()
    def chunk(delta, finish=None, usage=None):
      data = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": body["model"],
              "choices": [{"index": 0, "delta": delta, "finish_reason": finish}] if delta is not None else []}
      if usage:
        data["usage"] = usage
      self.wfile.write(f"data: {json.dumps(data)}\n\n".encode())
    if "tool" in reply:
      name, args = reply["tool"]
      chunk({"role": "assistant", "tool_calls": [{"index": 0, "id": f"c{len(CALLS)}", "type": "function",
                                                  "function": {"name": name, "arguments": json.dumps(args)}}]})
      chunk({}, "tool_calls")
    else:
      chunk({"role": "assistant", "content": reply["text"]})
      chunk({}, "stop")
    chunk(None, usage={"prompt_tokens": 2000, "completion_tokens": 300, "total_tokens": 2300,
                       "prompt_tokens_details": {"cached_tokens": 1500}})
    self.wfile.write(b"data: [DONE]\n\n")


async def evaluator(port: int, sandbox: str) -> dict:
  instruction = (
      "Check a simply supported steel beam under a uniform load w = 10 kN/m.\n"
      f"1. Write the check to {sandbox}/out/report.md as Markdown.\n"
      "2. The report must state the maximum bending moment in kN*m.\n"
  )
  for _ in range(100):
    try:
      ws = await websockets.connect(f"ws://127.0.0.1:{port}", max_size=16 * 2**20)
      break
    except OSError:
      await asyncio.sleep(0.1)
  else:
    raise RuntimeError("server did not start")
  logs = []
  await ws.send(json.dumps({"type": "task", "protocol": 1, "session": "mock", "instruction": instruction,
                            "workdir": sandbox, "limits": {"agent_timeout_sec": int(os.environ.get("MOCK_TIMEOUT", "3600")), "exec_timeout_sec": 600,
                                                           "max_output_bytes": 100000,
                                                           "max_write_bytes": 10000000},
                            "mcp_servers": []}))
  cancelled = False
  async for raw in ws:
    m = json.loads(raw)
    kind = m.get("type")
    if cancelled and kind in ("exec", "read_file", "write_file", "http"):
      # as the evaluator does after a cancel
      await ws.send(json.dumps({"type": "result", "id": m["id"], "ok": False,
                                "error": "cancelled: the time is up"}))
      continue
    if kind == "exec":
      p = await asyncio.create_subprocess_exec("bash", "-c", m["command"], cwd=sandbox,
                                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
      out, _ = await p.communicate()
      await ws.send(json.dumps({"type": "result", "id": m["id"], "exit_code": p.returncode,
                                "output": out.decode(errors="replace")[-100000:], "truncated": False,
                                "timed_out": False}))
    elif kind == "read_file":
      path = m["path"] if m["path"].startswith("/") else os.path.join(sandbox, m["path"])
      try:
        data = open(path, "rb").read()
        await ws.send(json.dumps({"type": "result", "id": m["id"], "ok": True,
                                  "content_b64": base64.b64encode(data).decode(), "size": len(data),
                                  "truncated": False}))
      except OSError as e:
        await ws.send(json.dumps({"type": "result", "id": m["id"], "ok": False, "error": str(e)}))
    elif kind == "write_file":
      path = m["path"] if m["path"].startswith("/") else os.path.join(sandbox, m["path"])
      os.makedirs(os.path.dirname(path), exist_ok=True)
      with open(path, "ab" if m.get("append") else "wb") as f:
        f.write(base64.b64decode(m["content_b64"]))
      await ws.send(json.dumps({"type": "result", "id": m["id"], "ok": True, "size": os.path.getsize(path)}))
    elif kind == "log":
      logs.append(m["text"])
      if os.environ.get("MOCK_CANCEL") and "work done" in m["text"]:
        await ws.send(json.dumps({"type": "cancel", "reason": "timeout"}))
        cancelled = True
    elif kind == "usage":
      pass
    elif kind in ("done", "error"):
      await ws.close()
      return {"end": m, "logs": logs}
  return {"end": None, "logs": logs}


def main() -> int:
  sandbox = tempfile.mkdtemp(prefix="clausecheck-mock-", dir=os.environ.get("MOCK_TMP"))
  os.environ["MOCK_SANDBOX"] = sandbox
  model_port, serve_port = free_port(), free_port()
  httpd = ThreadingHTTPServer(("127.0.0.1", model_port), Model)
  threading.Thread(target=httpd.serve_forever, daemon=True).start()
  env = {**os.environ, "PORT": str(serve_port), "MODEL_NAME": "claude-opus-5-5",
         "MODEL_BASE_URL": f"http://127.0.0.1:{model_port}/v1", "MODEL_API_KEY": "mock",
         "HARNESS_TMP": f"{sandbox}/.harness", "WORK_TMP": f"{sandbox}/.work"}
  server = subprocess.Popen([sys.executable, os.path.join(ROOT, "serve.py")], env=env, cwd=ROOT,
                            stderr=subprocess.PIPE, text=True)
  try:
    result = asyncio.run(asyncio.wait_for(evaluator(serve_port, sandbox), 120))
  finally:
    server.terminate()
    err = server.communicate(timeout=10)[1]
    httpd.shutdown()
  print("\n".join(result["logs"]))
  print("--- stderr tail ---\n" + "\n".join(err.splitlines()[-15:]))
  print("--- end:", json.dumps(result["end"])[:600])
  print("--- model calls:", CALLS)
  content = open(f"{sandbox}/out/report.md").read()
  end = result["end"] or {}
  if os.environ.get("MOCK_CANCEL"):
    ok = end.get("type") == "done" and bool(end.get("final_message"))
  elif int(os.environ.get("MOCK_TIMEOUT", "3600")) < 1800:
    ok = end.get("type") == "done" and set(CALLS) == {"work"} and "DRAFT" in content
  else:
    ok = end.get("type") == "done" and "FIXED" in content and CALLS.count("verify") >= 4
  print("PASS" if ok else "FAIL", "| report:", content.strip().replace("\n", " / "))
  return 0 if ok else 1


if __name__ == "__main__":
  sys.exit(main())
