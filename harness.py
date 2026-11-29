# Copyright 2026 matter-x-
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""clausecheck: an engineering harness that checks its own work clause by clause.

One task runs through five steps:

1. Recon (no model): the harness lists the project files, the tools and Python
   libraries in the container, and the paths named in the task, and splits the
   task text into numbered clauses (C1, C2, ...).
2. Plan (read-only): the model turns the clauses into a contract: each
   deliverable (path, format, content), each requirement with the clauses it
   covers, how it will be checked, and the units and method to use.
3. Work: the model produces the deliverables, guided by the contract.
4. Check: the harness itself checks every deliverable (it exists, it opens in
   its format, nothing stray sits beside it); then a verifier in a fresh
   conversation, which never sees the worker's reasoning, checks every clause,
   recomputes key numbers and checks units, and returns a JSON verdict.
5. Fix: blocking findings go back to the worker, at most MAX_FIX_ROUNDS times.

The harness keeps its own state in memory and its marker in HARNESS_TMP, never
in the task's deliverable folders. It never reads graders or reference answers:
the task container holds none, and no prompt asks for them.

Every step stops on a time share, a turn limit and a cost budget, so that the
run ends with a summary instead of being cut off.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import time
from typing import Any

import openai

import core
import taskbridge

MODEL = core.MODEL


def env_int(name: str, default: int) -> int:
  try:
    return int(os.environ.get(name, "") or default)
  except ValueError:
    return default


def env_float(name: str, default: float) -> float:
  try:
    return float(os.environ.get(name, "") or default)
  except ValueError:
    return default


def effort_for(level: str | None) -> str:
  """Maps a wanted reasoning level to one the model accepts.

  Claude and GLM take low, medium, high and max; Gemini and gpt-oss stop at
  high. An empty value keeps the model's highest level (core.EFFORT).
  """
  if not level:
    return core.EFFORT
  level = level.strip().lower()
  if level in ("max", "xhigh") and not any(
      m in MODEL.lower() for m in core.MAX_EFFORT_MODELS
  ):
    return "high"
  return level


PLAN_EFFORT = effort_for(os.environ.get("PLAN_EFFORT", "high"))
WORK_EFFORT = effort_for(os.environ.get("WORK_EFFORT", "high"))
VERIFY_EFFORT = effort_for(os.environ.get("VERIFY_EFFORT", "high"))
# switches for ablations (1 = on)
USE_PLAN = os.environ.get("USE_PLAN", "1") != "0"
USE_VERIFY = os.environ.get("USE_VERIFY", "1") != "0"
MAX_FIX_ROUNDS = env_int("MAX_FIX_ROUNDS", 2)
# cost budget per task in US dollars (estimate from reported tokens)
COST_BUDGET_USD = env_float("COST_BUDGET_USD", 12.0)
# turn limits per step
PLAN_TURNS = env_int("PLAN_TURNS", 30)
WORK_TURNS = env_int("WORK_TURNS", 250)
VERIFY_TURNS = env_int("VERIFY_TURNS", 40)
FIX_TURNS = env_int("FIX_TURNS", 80)
# below this much task time, run a single worker pass (the kit's smoke tasks)
QUICK_BELOW_SEC = env_int("QUICK_BELOW_SEC", 1800)
# seconds a step keeps for its own closing summary call
WRAP_SEC = 150
# where the harness keeps its start marker inside the task container
HARNESS_TMP = os.environ.get("HARNESS_TMP", "/tmp/.clausecheck")
# where the model keeps its scratch files inside the task container
WORK_TMP = os.environ.get("WORK_TMP", "/tmp/work")

# US dollars per million tokens: uncached input, output, cached input. These
# are list prices for the Anthropic API, used only to pace the run; the
# competition measures cost on its own side. PRICE_IN, PRICE_OUT and
# PRICE_CACHED override them.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0, 0.20),
}
DEFAULT_PRICE = (4.0, 20.0, 0.20)


def price() -> tuple[float, float, float]:
  base = next(
      (p for name, p in PRICES.items() if name in MODEL.lower()), DEFAULT_PRICE
  )
  return (
      env_float("PRICE_IN", base[0]),
      env_float("PRICE_OUT", base[1]),
      env_float("PRICE_CACHED", base[2]),
  )


class Ledger:
  """Adds up the tokens and estimated cost of every model call, by step."""

  def __init__(self):
    self.steps: dict[str, list[int]] = {}
    self.cost = 0.0
    self.calls = 0
    self.p_in, self.p_out, self.p_cached = price()

  def add(self, step: str, usage: Any) -> None:
    if usage is None:
      return
    prompt = getattr(usage, "prompt_tokens", 0) or 0
    out = getattr(usage, "completion_tokens", 0) or 0
    details = getattr(usage, "prompt_tokens_details", None)
    cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
    cached = min(cached, prompt)
    row = self.steps.setdefault(step, [0, 0, 0, 0])
    row[0] += prompt
    row[1] += out
    row[2] += cached
    row[3] += 1
    self.calls += 1
    self.cost += (
        (prompt - cached) * self.p_in
        + cached * self.p_cached
        + out * self.p_out
    ) / 1e6

  def line(self) -> str:
    parts = [
        f"{s}: in {r[0]} (cached {r[2]}) out {r[1]} calls {r[3]}"
        for s, r in self.steps.items()
    ]
    return f"cost ~${self.cost:.2f} | " + " | ".join(parts)


# ---------------------------------------------------------------------------
# Recon and clause extraction (no model)
# ---------------------------------------------------------------------------

# words that mark a sentence as a requirement
REQUIREMENT = re.compile(
    r"\b(must|shall|should|need|needs|required?|requires|include|includes|"
    r"provide|deliver|submit|produce|prepare|write|create|save|state|list|"
    r"report|identify|ensure|verify|check|confirm|do not|don't|never|only|"
    r"at least|at most|no more than|not exceed|maximum|minimum|within|limit|"
    r"format|named|file|folder|zip|docx|xlsx|pdf|csv|json|ifc|md)\b"
    r"|[≤≥<>%]",
    re.I,
)
# absolute paths named in the task text
PATH_RE = re.compile(r"(?<![\w.:/])(/(?:[\w.\-]+/)*[\w.\-]+/?)")
MAX_CLAUSES = 120


def split_clauses(instruction: str) -> list[str]:
  """Splits the task text into short, numbered clauses.

  Bullet and numbered lines become one clause each; long lines are split into
  sentences. When there are too many, sentences without a requirement word are
  dropped first.
  """
  out: list[str] = []
  in_code = False
  for raw in instruction.replace("\r", "").split("\n"):
    line = raw.strip()
    if line.startswith("```"):
      in_code = not in_code
      continue
    if not line or in_code or re.fullmatch(r"[#*=\-_| ]+", line):
      continue
    line = re.sub(r"^(#+|[-*•]|\d+[.)]|\(?[a-z]\))\s+", "", line)
    for sentence in re.split(r"(?<=[.;!?])\s+(?=[A-Z(\"`])", line):
      sentence = sentence.strip()
      if len(sentence) >= 12:
        out.append(sentence[:600])
  if len(out) > MAX_CLAUSES:
    marked = [s for s in out if REQUIREMENT.search(s)]
    out = (marked or out)[:MAX_CLAUSES]
  return out


def named_paths(instruction: str) -> list[str]:
  paths = []
  for p in PATH_RE.findall(instruction):
    p = p.rstrip(".,;:)")
    if p.count("/") >= 2 and p not in paths and not p.startswith("//"):
      paths.append(p)
  return paths[:60]


RECON = r"""
set +e
cd {workdir} 2>/dev/null
echo "## workdir: $(pwd)   user: $(id -un 2>/dev/null)"
mkdir -p {tmp} {work} 2>/dev/null && touch {tmp}/start
for root in {roots}; do
  [ -d "$root" ] || continue
  n=$(find "$root" -xdev -type f 2>/dev/null | wc -l)
  echo "## $root ($n files)"
  find "$root" -xdev -maxdepth 4 \( -name .git -o -name node_modules -o -name __pycache__ \) -prune -o -print 2>/dev/null \
    | head -300 | while read -r f; do
      if [ -f "$f" ]; then printf '%s  %s\n' "$f" "$(stat -c %s "$f" 2>/dev/null)"; else printf '%s/\n' "$f"; fi
    done
done
echo "## paths named in the task"
for p in {paths}; do
  if [ -e "$p" ]; then echo "exists   $p"; else echo "missing  $p   (parent: $( [ -d "$(dirname "$p")" ] && echo exists || echo missing))"; fi
done
echo "## tools"
for t in python3 pip soffice libreoffice pandoc pdftotext pdftoppm qpdf unzip zip jq sqlite3 node gcc; do
  command -v $t >/dev/null 2>&1 && printf '%s ' $t
done
echo
python3 - <<'EOF' 2>/dev/null
import importlib.util, sys
mods = ["numpy","scipy","pandas","sympy","pint","matplotlib","openpyxl","xlsxwriter","docx","pptx",
        "reportlab","fpdf","pypdf","PyPDF2","fitz","pdfplumber","ifcopenshell","ezdxf","shapely","networkx",
        "yaml","lxml","bs4","PIL","cv2","pulp","ortools","cvxpy"]
have = [m for m in mods if importlib.util.find_spec(m)]
print("python", sys.version.split()[0], "modules:", " ".join(have))
EOF
"""

CHECK = r"""
import json, os, sys, zipfile
paths = json.loads(sys.argv[1])
marker = sys.argv[2]
roots = json.loads(sys.argv[3])
start = os.path.getmtime(marker) if os.path.exists(marker) else None
def scratch(name):
    parts = name.replace("\\", "/").split("/")
    base = parts[-1].lower()
    return (any(x in ("__pycache__", ".ipynb_checkpoints") for x in parts)
            or base.startswith(("scratch", "tmp", "temp_", "debug_", "~$", ".~lock"))
            or base.endswith((".pyc", ".log", ".bak", ".swp")))
def sniff(p):
    ext = os.path.splitext(p)[1].lower()
    size = os.path.getsize(p)
    info = {"path": p, "size": size}
    if size == 0:
        info["problem"] = "empty file"
        return info
    try:
        if ext in (".zip", ".docx", ".xlsx", ".pptx", ".xlsm"):
            with zipfile.ZipFile(p) as z:
                bad = z.testzip()
                names = z.namelist()
            if bad:
                info["problem"] = f"corrupt member {bad}"
            need = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".xlsm": "xl/workbook.xml",
                    ".pptx": "ppt/presentation.xml"}.get(ext)
            if need and need not in names:
                info["problem"] = f"not a real {ext} file (no {need})"
            if ext == ".zip":
                info["members"] = names[:80]
                info["member_count"] = len(names)
                stray = [n for n in names if scratch(n)]
                if stray:
                    info["warning"] = f"scratch-looking members: {stray[:10]}"
            if ext == ".docx":
                try:
                    import docx
                    d = docx.Document(p)
                    info["paragraphs"] = len(d.paragraphs)
                    info["tables"] = len(d.tables)
                    info["words"] = sum(len(x.text.split()) for x in d.paragraphs)
                except ImportError:
                    pass
            if ext in (".xlsx", ".xlsm"):
                try:
                    import openpyxl
                    wb = openpyxl.load_workbook(p, read_only=True)
                    info["sheets"] = wb.sheetnames[:20]
                except ImportError:
                    pass
        elif ext == ".pdf":
            with open(p, "rb") as f:
                if not f.read(5).startswith(b"%PDF"):
                    info["problem"] = "not a PDF"
            for mod in ("pypdf", "PyPDF2"):
                try:
                    m = __import__(mod)
                    info["pages"] = len(m.PdfReader(p).pages)
                    break
                except Exception:
                    continue
        elif ext == ".json":
            with open(p) as f:
                json.load(f)
        elif ext in (".yaml", ".yml"):
            try:
                import yaml
                with open(p) as f:
                    yaml.safe_load(f)
            except ImportError:
                pass
        elif ext == ".csv":
            import csv
            with open(p, newline="") as f:
                rows = list(csv.reader(f))
            info["rows"] = len(rows)
            widths = {len(r) for r in rows if r}
            if len(widths) > 1:
                info["warning"] = f"rows have different column counts: {sorted(widths)[:6]}"
        elif ext == ".ifc":
            with open(p, errors="replace") as f:
                head = f.read(4096)
            if "ISO-10303-21" not in head:
                info["problem"] = "no ISO-10303-21 header"
            try:
                import ifcopenshell
                m = ifcopenshell.open(p)
                info["entities"] = len(list(m))
            except ImportError:
                pass
        elif ext == ".py":
            with open(p) as f:
                compile(f.read(), p, "exec")
        elif ext in (".md", ".txt"):
            with open(p, errors="replace") as f:
                info["words"] = len(f.read().split())
    except Exception as e:
        info["problem"] = f"{type(e).__name__}: {e}"[:300]
    return info
report = {"deliverables": [], "changed": []}
for p in paths:
    if os.path.isdir(p):
        files = []
        for d, _, fs in os.walk(p):
            for f in fs:
                files.append(os.path.join(d, f))
        new = [f for f in files if start is None or os.path.getmtime(f) >= start]
        report["deliverables"].append({"path": p, "dir": True, "files": len(files), "changed": len(new)})
        for f in new[:40]:
            report["deliverables"].append(sniff(f))
    elif os.path.exists(p):
        report["deliverables"].append(sniff(p))
    else:
        report["deliverables"].append({"path": p, "problem": "missing"})
if start is not None:
    for r in roots:
        for d, dirs, fs in os.walk(r):
            dirs[:] = [x for x in dirs if x not in (".git", "node_modules", "__pycache__", "proc", "sys")]
            for f in fs:
                full = os.path.join(d, f)
                try:
                    if os.path.getmtime(full) >= start:
                        report["changed"].append(full)
                except OSError:
                    pass
            if len(report["changed"]) > 400:
                break
report["stray"] = [f for f in report["changed"] if scratch(f)]
print(json.dumps(report))
"""


def roots_for(workdir: str, paths: list[str]) -> list[str]:
  roots = [workdir, "/app", "/filesystem", "/data", "/workspace", "/mnt/data"]
  for p in paths:
    parts = [x for x in p.strip("/").split("/") if x]
    if len(parts) >= 2:
      roots.append("/" + "/".join(parts[:2]))
  system = ("/tmp", "/private", "/var", "/proc", "/sys", "/usr", "/etc", "/opt", "/bin", "/lib", "/dev", "/boot")
  out = []
  for r in roots:
    r = r.rstrip("/") or "/"
    covered = any(r == o or r.startswith(o + "/") for o in out)
    if r != "/" and not covered and (r == workdir.rstrip("/") or not r.startswith(system)):
      out.append(r)
  return out


def extract_json(text: str) -> Any:
  """Returns the last JSON object in `text` (fenced or bare), or None."""
  if not text:
    return None
  for block in reversed(re.findall(r"```(?:json)?\s*\n(.*?)```", text, re.S)):
    try:
      return json.loads(block)
    except ValueError:
      continue
  # the last balanced {...}
  end = text.rfind("}")
  while end != -1:
    depth = 0
    for i in range(end, -1, -1):
      if text[i] == "}":
        depth += 1
      elif text[i] == "{":
        depth -= 1
        if depth == 0:
          try:
            return json.loads(text[i : end + 1])
          except ValueError:
            break
    end = text.rfind("}", 0, end)
  return None


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

COMMON = """The container has no internet access. bash starts in {workdir}; each call is a new shell. Keep every \
scratch file (scripts, notes, intermediate data) in {work}, never in the task's folders: everything you create or \
change in the task's folders may be graded.{mcp}"""

PLANNER = """You are the lead engineer planning a task that a colleague will carry out in a Linux container. \
""" + COMMON + """

Inspect the task's files with your tools to understand the inputs, but create or change nothing outside {work}. \
Read input documents rather than guessing what they say; note the exact values, codes, standards and units they use.

Then reply with the plan as one JSON object in a ```json block, with these keys:
- "deliverables": list of {{"path", "format", "must_contain"}}: every file or record the task asks for (MCP records \
such as emails or tracker entries count), with the exact path and name the task gives.
- "requirements": list of {{"id" (R1, R2, ...), "clauses" (the clause ids it covers, e.g. ["C3","C7"]), "text", \
"hard" (true for safety, feasibility, format and explicit "must" items), "check" (how to verify it: a recomputation, \
a file inspection, a count)}}. Every clause that asks for something must be covered by a requirement.
- "inputs": the key facts and values found in the files, with their source file and units.
- "method": the engineering method, step by step, with the governing equations, standards and units.
- "units": the unit system to report in, and conversions that need care.
- "assumptions": what you had to assume, to be stated explicitly in the deliverables.
- "risks": what is most likely to go wrong."""

WORKER = """You are an expert engineer doing a task in a Linux container. Your tools act inside it: bash, read_file, \
write_file and edit_file. """ + COMMON + """

How to work:
- When a plan (a contract of deliverables and requirements) follows the task, use it, and correct it where the files \
show it is wrong.
- Read the inputs before you compute. Take values from the files, not from memory, and cite where each comes from.
- Compute every number with code (python3) and keep units explicit; check orders of magnitude and unit consistency.
- Use the codes, standards and design values the task or its files name. When a value is missing, state the \
assumption in the deliverable.
- Write each deliverable exactly where, under the name and in the format the task asks for. Write a first complete \
version early, then improve it. Produce office and binary formats (docx, xlsx, pdf, zip, ifc) with code, so they are \
real files of that format; check them by opening them again.
- When the task gives acceptance criteria (limits, constraints, a format, a test), check your result against each \
one yourself before you finish.
- A reviewer will check every clause of the task, so do not leave any part out. Keep numbers consistent across \
deliverables (the same value in a memo and its spreadsheet).
- Stop any background process you started before you finish.
- You have about {minutes} minutes in total; the time left is shown after the results of your tools.

When the work is done, answer without calling a tool: a short summary of what you delivered (the path of each file \
or record), the key results with units, the assumptions, and how you checked them. That answer is graded together \
with your files."""

VERIFIER = """You are an independent checking engineer. A colleague produced deliverables for the task below in a \
Linux container. """ + COMMON + """

Do not create, change or delete anything outside {work}, and do not send messages or change records through the \
task's tools: only read and recompute.

Check the work as a checker signs off a calculation package:
1. Each deliverable exists at the exact path and name, in the right format, opens, and is complete.
2. Each numbered clause of the task (C1, C2, ...) that asks for something is met. Find the evidence in the files.
3. Recompute at least three of the key results yourself with python3, from the input files, and compare.
4. Check units and dimensions: every reported value has a unit, conversions are right, and magnitudes are plausible.
5. Check the stated constraints and limits (code limits, capacities, dates, counts) are actually satisfied.
6. Check internal consistency: the same value is the same everywhere; totals add up.

Reply with one JSON object in a ```json block:
{{"verdict": "PASS" or "FIX",
  "items": [{{"id": "C3 or R2", "status": "met|partial|missing|wrong", "evidence": "where you checked",
             "fix": "what exactly to change (for partial, missing or wrong)", "blocking": true or false}}],
  "recomputed": [{{"quantity", "deliverable_value", "your_value", "agrees": true or false}}]}}
Mark an item blocking when it would lose credit: a missing deliverable or part, a wrong number, a broken file, a \
violated constraint, a wrong unit. List only real problems; do not ask for cosmetic changes. Use PASS only when \
nothing is blocking."""

FIX = """An independent checker reviewed your deliverables against the task. Fix every blocking finding below, in \
the files themselves, then check the result again. Where you are sure a finding is wrong, keep your result and say \
why in your summary.

{findings}

When done, answer without calling a tool with your updated summary of the deliverables (paths, key results with \
units, assumptions, checks)."""


# ---------------------------------------------------------------------------
# A role: one conversation with its own tools, effort, time and cost limits
# ---------------------------------------------------------------------------


class Role(core.Agent):
  """One conversation (planner, worker or verifier) on the shared session."""

  def __init__(
      self,
      session: taskbridge.Session,
      ledger: Ledger,
      name: str,
      system: str,
      tools: list[dict[str, Any]],
      mcp: dict[str, Any],
      effort: str,
      final: bool = False,
  ):
    super().__init__(session)
    self.name = name
    self.ledger = ledger
    self.tools = list(tools)
    self.mcp = mcp
    self.effort = {"reasoning_effort": effort} if effort else {}
    self.messages = [{"role": "system", "content": system}]
    # only the worker's text may become the final message
    self.final = final
    self.text = ""

  async def report(self, reply: Any) -> None:
    await super().report(reply)
    self.ledger.add(self.name, reply.usage)

  def _keep(self, text: str) -> None:
    if text:
      self.text = text
      if self.final:
        self.session.final_message = text

  async def converse(
      self,
      content: str,
      stop_at: float,
      max_turns: int,
      budget: float | None = None,
  ) -> str:
    """Sends `content` and runs the tool loop until the model answers.

    Args:
      content: The user message that starts (or continues) this conversation.
      stop_at: Seconds of task time that must still be left when this step
        ends.
      max_turns: Model calls allowed in this step.
      budget: Estimated dollars the whole task may have spent when this step
        stops.

    Returns:
      The model's answer (or its closing summary).
    """
    self.messages.append({"role": "user", "content": content})
    self.finish_margin = stop_at + WRAP_SEC
    nudges, head, turns = 0, "", 0
    while True:
      left = self.session.time_left()
      if left is not None and left < self.finish_margin:
        return await self.wrap("Time for this step is up.", stop_at)
      if budget is not None and self.ledger.cost >= budget:
        return await self.wrap("The cost budget for this step is used.", stop_at)
      if turns >= max_turns:
        return await self.wrap("The turns for this step are used.", stop_at)
      turns += 1
      try:
        reply = await self.complete(head=head if self.final else None)
      except (core.OutOfTime, core.CutOff):
        return await self.wrap("Time for this step is up.", stop_at)
      except openai.OpenAIError as exc:
        await self.session.log(f"{self.name}: model error {str(exc)[:300]}")
        return core.visible(head) or self.text
      arguments = [core.parse_arguments(c) for c in reply.calls.values()]
      if reply.text or reply.calls:
        self.messages.append(reply.message())
      text = core.visible(head + reply.text)
      self._keep(text)
      if not reply.calls:
        if core.visible(reply.text) and reply.finish == "length":
          nudges, head = 0, head + reply.text
          self.messages.append({
              "role": "user",
              "content": (
                  f"Your reply was cut off at the {self.max_output}-token"
                  " output limit. Continue where it stopped, and put long"
                  " content in files rather than in a reply."
              ),
          })
          continue
        if core.visible(reply.text) or nudges >= 2:
          return text or self.text
        nudges += 1
        self.messages.append({
            "role": "user",
            "content": "Continue; when you are done, reply with your answer.",
        })
        continue
      nudges, head = 0, ""
      for call, args in zip(reply.calls.values(), arguments):
        result = (
            await self.run_tool(call["name"], args)
            if isinstance(args, dict)
            else args
        )
        self.messages.append(
            {"role": "tool", "tool_call_id": call["id"], "content": result}
        )
      left = self.session.time_left()
      if left is not None:
        self.messages[-1]["content"] += f"\n[{int(left // 60)} minutes left]"
      if self.prompt_tokens > self.compact_at():
        await self.compact()

  async def wrap(self, why: str, stop_at: float) -> str:
    """Asks for the answer without tools, ending `stop_at` seconds early."""
    self.messages.append({
        "role": "user",
        "content": f"{why} Stop working now and reply with your answer.",
    })
    try:
      reply = await self.complete(
          tool_choice="none", reserve=max(5.0, stop_at), head=None
      )
      text = core.visible(reply.text)
      if reply.text:
        self.messages.append(reply.message())
    except (core.CutOff, core.OutOfTime, openai.OpenAIError):
      text = ""
    self._keep(text)
    return text or self.text


# ---------------------------------------------------------------------------
# The pipeline
# ---------------------------------------------------------------------------


class Harness:
  """Runs recon, plan, work, check and fix for one task."""

  def __init__(self, session: taskbridge.Session):
    self.session = session
    self.ledger = Ledger()
    self.base = core.Agent(session)
    self.mcp_text = ""
    self.clauses: list[str] = []
    self.paths: list[str] = []
    self.roots: list[str] = []
    self.recon = ""
    self.plan: Any = None
    self.plan_text = ""
    self.started = time.monotonic()

  async def log(self, text: str) -> None:
    await self.session.log(f"[clausecheck] {text}"[:4000])
    print(f"[clausecheck] {text}"[:2000], file=sys.stderr, flush=True)

  def left(self) -> float:
    left = self.session.time_left()
    return 1e9 if left is None else left

  def budget(self, share: float) -> float:
    return COST_BUDGET_USD * share

  # -- deterministic steps ----------------------------------------------------

  async def do_recon(self) -> None:
    self.clauses = split_clauses(self.session.instruction)
    self.paths = named_paths(self.session.instruction)
    self.roots = roots_for(self.session.workdir, self.paths)
    script = RECON.format(
        workdir=shlex.quote(self.session.workdir),
        tmp=shlex.quote(HARNESS_TMP),
        work=shlex.quote(WORK_TMP),
        roots=" ".join(shlex.quote(r) for r in self.roots),
        paths=" ".join(shlex.quote(p) for p in self.paths) or "''",
    )
    try:
      result = await self.session.exec(script, 120)
      self.recon = core.clip(result.get("output") or "", 14_000)
    except taskbridge.TaskError as exc:
      self.recon = f"(recon failed: {exc})"
    try:
      self.mcp_text = await self.base.connect_mcp()
    except Exception as exc:  # pylint: disable=broad-except
      await self.log(f"MCP connection failed: {exc}")
      self.mcp_text = ""
    await self.log(
        f"recon: {len(self.clauses)} clauses, {len(self.paths)} paths,"
        f" {len(self.base.mcp)} MCP tools, roots {self.roots}"
    )

  def deliverable_paths(self) -> list[str]:
    paths: list[str] = []
    if isinstance(self.plan, dict):
      for d in self.plan.get("deliverables") or []:
        p = d.get("path") if isinstance(d, dict) else None
        if isinstance(p, str) and p.startswith("/"):
          paths.append(p)
    # paths named in the task that did not exist at the start are outputs
    for line in self.recon.splitlines():
      if line.startswith("missing  "):
        p = line.split()[1]
        if p not in paths:
          paths.append(p)
    return paths[:40]

  async def do_check(self) -> dict[str, Any]:
    paths = self.deliverable_paths()
    command = (
        "python3 - "
        + " ".join(
            shlex.quote(a)
            for a in (
                json.dumps(paths),
                f"{HARNESS_TMP}/start",
                json.dumps(self.roots),
            )
        )
        + " <<'CLAUSECHECK'\n"
        + CHECK
        + "\nCLAUSECHECK"
    )
    try:
      result = await self.session.exec(command, 120)
      report = extract_json(result.get("output") or "") or {
          "error": (result.get("output") or "")[-1500:]
      }
    except taskbridge.TaskError as exc:
      report = {"error": str(exc)}
    problems = [
        f"{d.get('path')}: {d['problem']}"
        for d in report.get("deliverables", [])
        if isinstance(d, dict) and d.get("problem")
    ]
    warnings = [
        f"{d.get('path')}: {d['warning']}"
        for d in report.get("deliverables", [])
        if isinstance(d, dict) and d.get("warning")
    ] + [
        f"{f} looks like a scratch file inside the task's folders; if it is"
        " not part of a deliverable, move it to " + WORK_TMP
        for f in report.get("stray", [])[:20]
    ]
    report["problems"], report["warnings"] = problems, warnings
    await self.log(
        f"check: {len(paths)} deliverable paths, {len(problems)} problems,"
        f" {len(warnings)} warnings, {len(report.get('changed', []))} changed files"
    )
    return report

  # -- prompts ----------------------------------------------------------------

  def clause_list(self) -> str:
    return "\n".join(f"C{i + 1}. {c}" for i, c in enumerate(self.clauses))

  def system(self, template: str) -> str:
    left = self.session.time_left()
    return template.format(
        workdir=self.session.workdir,
        mcp=self.mcp_text,
        work=WORK_TMP,
        minutes=int(left / 60) if left else "unlimited",
    )

  def role(self, name: str, template: str, effort: str, read_only: bool, final: bool = False) -> Role:
    tools = self.base.tools
    if read_only:
      tools = [
          t
          for t in tools
          if t["function"]["name"] not in ("write_file", "edit_file")
      ]
    return Role(
        self.session,
        self.ledger,
        name,
        self.system(template),
        tools,
        self.base.mcp,
        effort,
        final=final,
    )

  def task_block(self) -> str:
    return (
        f"# Task\n\n{self.session.instruction}\n\n# The task, clause by"
        f" clause\n\n{self.clause_list()}\n\n# What the harness found in the"
        f" container\n\n{self.recon}"
    )

  def plan_block(self) -> str:
    if isinstance(self.plan, dict):
      return "```json\n" + json.dumps(self.plan, indent=1)[:40_000] + "\n```"
    return self.plan_text[:40_000] or "(no plan: plan the work yourself first)"

  @staticmethod
  def check_block(report: dict[str, Any]) -> str:
    lines = []
    if report.get("error"):
      lines.append(f"- the harness could not run its file check: {str(report['error'])[:500]}")
    lines += [f"- PROBLEM {p}" for p in report.get("problems", [])]
    lines += [f"- warning {w}" for w in report.get("warnings", [])]
    shown = [
        d for d in report.get("deliverables", [])
        if isinstance(d, dict) and not d.get("problem")
    ]
    lines += [f"- ok {json.dumps(d)[:300]}" for d in shown[:30]]
    changed = report.get("changed") or []
    if changed:
      lines.append(f"- files created or changed during the run ({len(changed)}):")
      lines += [f"  {f}" for f in changed[:60]]
    return "\n".join(lines) or "- nothing to report"

  # -- model steps ------------------------------------------------------------

  async def do_plan(self, stop_at: float) -> None:
    planner = self.role("plan", PLANNER, PLAN_EFFORT, read_only=True)
    text = await planner.converse(
        self.task_block()
        + "\n\nInspect the files, then reply with the plan as one JSON object.",
        stop_at,
        PLAN_TURNS,
        self.budget(0.15),
    )
    self.plan_text = text or ""
    self.plan = extract_json(self.plan_text)
    n = len(self.plan.get("requirements") or []) if isinstance(self.plan, dict) else 0
    await self.log(f"plan: {'json' if self.plan else 'text'}, {n} requirements; {self.ledger.line()}")

  async def do_verify(self, summary: str, report: dict[str, Any], stop_at: float) -> Any:
    verifier = self.role("verify", VERIFIER, VERIFY_EFFORT, read_only=True)
    text = await verifier.converse(
        self.task_block()
        + "\n\n# The plan the engineer worked from\n\n"
        + self.plan_block()
        + "\n\n# The engineer's summary of the deliverables\n\n"
        + (summary or "(no summary)")
        + "\n\n# The harness's own file check\n\n"
        + self.check_block(report)
        + "\n\nCheck the work and reply with the JSON verdict.",
        stop_at,
        VERIFY_TURNS,
        self.budget(0.9),
    )
    verdict = extract_json(text)
    if not isinstance(verdict, dict):
      await self.log("verify: no JSON verdict")
      return None
    items = [i for i in verdict.get("items") or [] if isinstance(i, dict)]
    blocking = [i for i in items if i.get("blocking") and i.get("status") != "met"]
    await self.log(
        f"verify: {verdict.get('verdict')}, {len(items)} items, {len(blocking)}"
        f" blocking; {self.ledger.line()}"
    )
    verdict["blocking_items"] = blocking
    return verdict

  @staticmethod
  def findings(verdict: Any, report: dict[str, Any]) -> list[str]:
    out = [f"File check: {p}" for p in report.get("problems", [])]
    out += [f"File check: {w}" for w in report.get("warnings", [])]
    if isinstance(verdict, dict):
      for i in verdict.get("blocking_items") or []:
        out.append(
            f"{i.get('id', '?')} [{i.get('status', '?')}]: {i.get('fix') or i.get('evidence') or ''}"[:1200]
        )
      for r in verdict.get("recomputed") or []:
        if isinstance(r, dict) and r.get("agrees") is False:
          out.append(
              f"Recomputation disagrees on {r.get('quantity')}: deliverable"
              f" {r.get('deliverable_value')}, checker {r.get('your_value')}"[:600]
          )
    return out

  async def run(self) -> str:
    total = self.left()
    await self.do_recon()
    quick = total < QUICK_BELOW_SEC
    worker = self.role("work", WORKER, WORK_EFFORT, read_only=False, final=True)

    if quick:
      summary = await worker.converse(self.session.instruction, 0, WORK_TURNS, COST_BUDGET_USD)
      await self.log(f"quick run done; {self.ledger.line()}")
      return summary or self.session.final_message

    if USE_PLAN:
      try:
        await self.do_plan(stop_at=max(total * 0.85, total - 1800))
      except taskbridge.TaskError as exc:
        await self.log(f"plan failed: {exc}")

    summary = await worker.converse(
        self.task_block() + "\n\n# Plan\n\n" + self.plan_block(),
        stop_at=total * 0.30 if USE_VERIFY else 0,
        max_turns=WORK_TURNS,
        budget=self.budget(0.65 if USE_VERIFY else 1.0),
    )
    await self.log(f"work done; {self.ledger.line()}")

    rounds = 0
    open_items: list[str] = []
    while True:
      report = await self.do_check()
      verdict = None
      if USE_VERIFY and self.left() > 900 and self.ledger.cost < self.budget(0.85):
        verdict = await self.do_verify(summary, report, stop_at=max(300, self.left() * 0.55))
      found = self.findings(verdict, report)
      open_items = found
      if not found or rounds >= MAX_FIX_ROUNDS:
        break
      if self.left() < 600 or self.ledger.cost >= self.budget(0.97):
        break
      rounds += 1
      summary = (
          await worker.converse(
              FIX.format(findings="\n".join(f"- {f}" for f in found)),
              stop_at=60 if rounds >= MAX_FIX_ROUNDS else max(120, self.left() * 0.35),
              max_turns=FIX_TURNS,
              budget=COST_BUDGET_USD,
          )
          or summary
      )
      open_items = []  # fixed or answered; unknown until checked again
      await self.log(f"fix round {rounds} done; {self.ledger.line()}")
      if rounds >= MAX_FIX_ROUNDS:
        report = await self.do_check()
        open_items = [f"File check: {p}" for p in report.get("problems", [])]
        break

    final = summary or self.session.final_message
    hard = [f for f in open_items if f.startswith("File check:")]
    if hard and final:
      final += "\n\nKnown open issues:\n" + "\n".join(f"- {f[12:]}" for f in hard[:10])
    await self.log(f"finished in {int(time.monotonic() - self.started)} s; {self.ledger.line()}")
    return final


async def solve(session: taskbridge.Session) -> str:
  print(
      f"task: workdir {session.workdir}, model {MODEL},"
      f" {len(session.mcp_servers)} MCP server(s), effort"
      f" plan/work/verify {PLAN_EFFORT}/{WORK_EFFORT}/{VERIFY_EFFORT}",
      file=sys.stderr,
      flush=True,
  )
  return await Harness(session).run()
