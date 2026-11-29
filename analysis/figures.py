"""Builds the three write-up figures from eval/run.py results.

  uv run --no-project --with matplotlib python analysis/figures.py \
      --run "Opus 5.5 high=runs/a/results.json" --run "Opus 5.5 no verify=runs/b/results.json" \
      --main "Opus 5.5 high" --failures analysis/failures.csv --out analysis/fig

Figure 1: mean dev score against mean estimated cost per task, one point per
configuration, with the score/cost Pareto frontier.
Figure 2: per-task score of the main configuration, coloured by grading type.
Figure 3: failure categories per configuration, from a hand-labelled CSV
(columns: config, task, category) filled in after reading the trajectories.

Cost = (input - cached) * PRICE_IN + cached * PRICE_CACHED + output * PRICE_OUT,
per million tokens, from the token counts that results.json records.
`--demo` draws the figures from invented numbers, marked as such, to check
the layout.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
from collections import Counter, defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# reference palette (light mode), slots in fixed order
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
GRADING = {"checks": SERIES[0], "checks-judge": SERIES[1], "rubric": SERIES[2]}
PRICES = {"opus": (4.0, 20.0, 0.20)}


def style(ax):
  ax.set_facecolor(SURFACE)
  for side in ("top", "right"):
    ax.spines[side].set_visible(False)
  for side in ("left", "bottom"):
    ax.spines[side].set_color(INK2)
  ax.tick_params(colors=INK2, labelsize=9)
  ax.grid(True, color=GRID, linewidth=0.8)
  ax.set_axisbelow(True)


def task_cost(tokens, price):
  if not tokens:
    return 0.0
  p_in, p_out, p_cached = price
  cached = tokens.get("cache", 0)
  return ((tokens.get("input", 0) - cached) * p_in + cached * p_cached + tokens.get("output", 0) * p_out) / 1e6


def load(path, price):
  data = json.load(open(path))
  rows = data["tasks"]
  return {
      "score": data["score"],
      "cost": sum(task_cost(r.get("tokens"), price) for r in rows) / max(1, len(rows)),
      "tasks": {r["id"]: r["score"] for r in rows},
      "model": data.get("model", ""),
  }


def grading_types():
  here = os.path.dirname(os.path.abspath(__file__))
  path = os.path.join(here, "..", "..", "ple", "eval", "dev_set.yaml")
  types = {}
  if os.path.exists(path):
    current = None
    for line in open(path):
      line = line.strip()
      if line.startswith("- id:"):
        current = line.split(":", 1)[1].strip()
      elif line.startswith("grading:") and current:
        types[current] = line.split(":", 1)[1].strip()
  return types


def frontier(points):
  """Points not beaten on both score (higher) and cost (lower)."""
  best = []
  for name, cost, score in sorted(points, key=lambda p: (p[1], -p[2])):
    if not best or score > best[-1][2]:
      best.append((name, cost, score))
  return best


def fig_frontier(runs, out, note):
  fig, ax = plt.subplots(figsize=(7, 4.6), facecolor=SURFACE)
  style(ax)
  models = sorted({r["model"] for r in runs.values()})
  colour = {m: SERIES[i % 3] for i, m in enumerate(models)}
  points = [(n, r["cost"], r["score"]) for n, r in runs.items()]
  edge = frontier(points)
  ax.plot([p[1] for p in edge], [p[2] for p in edge], color=INK2, linewidth=1.5, linestyle="--", zorder=1,
          label="score/cost frontier")
  for name, r in runs.items():
    ax.scatter(r["cost"], r["score"], s=70, color=colour[r["model"]], edgecolor=SURFACE, linewidth=2, zorder=3)
    ax.annotate(name, (r["cost"], r["score"]), textcoords="offset points", xytext=(7, 4), fontsize=8.5, color=INK)
  for m in models:
    ax.scatter([], [], s=50, color=colour[m], label=m)
  ax.axhline(0.138, color=SERIES[7], linewidth=1, alpha=0.7)
  ax.annotate("prize floor 0.138", (ax.get_xlim()[0], 0.138), textcoords="offset points", xytext=(4, 4),
              fontsize=8, color=INK2)
  ax.set_xlabel("estimated model cost per task (USD)", color=INK, fontsize=10)
  ax.set_ylabel("mean dev score (29 tasks)", color=INK, fontsize=10)
  ax.set_title("Score against cost" + note, color=INK, fontsize=12, loc="left")
  ax.legend(frameon=False, fontsize=8.5, loc="lower right")
  fig.tight_layout()
  fig.savefig(f"{out}/fig1_frontier.png", dpi=180)


def fig_tasks(run, types, out, note):
  rows = sorted(run["tasks"].items(), key=lambda kv: kv[1])
  fig, ax = plt.subplots(figsize=(7, 7.5), facecolor=SURFACE)
  style(ax)
  ax.grid(True, axis="x", color=GRID)
  ax.grid(False, axis="y")
  y = range(len(rows))
  ax.barh(list(y), [s for _, s in rows], height=0.7, color=[GRADING.get(types.get(t), INK2) for t, _ in rows],
          edgecolor=SURFACE, linewidth=2)
  ax.set_yticks(list(y))
  ax.set_yticklabels([t for t, _ in rows], fontsize=8)
  ax.set_xlim(0, 1)
  ax.set_xlabel("task score", color=INK, fontsize=10)
  from matplotlib.patches import Patch
  ax.legend(handles=[Patch(color=c, label=g) for g, c in GRADING.items()], frameon=False, fontsize=8.5,
            loc="lower right", title="graded by", title_fontsize=8.5)
  ax.set_title("Score per dev task" + note, color=INK, fontsize=12, loc="left")
  fig.tight_layout()
  fig.savefig(f"{out}/fig2_tasks.png", dpi=180)


def fig_failures(rows, out, note):
  per = defaultdict(Counter)
  for r in rows:
    per[r["config"]][r["category"]] += 1
  cats = [c for c, _ in Counter(r["category"] for r in rows).most_common()]
  if len(cats) > 7:
    keep = set(cats[:6])
    for counts in per.values():
      other = sum(v for k, v in counts.items() if k not in keep)
      for k in list(counts):
        if k not in keep:
          del counts[k]
      counts["other"] += other
    cats = cats[:6] + ["other"]
  configs = list(per)
  fig, ax = plt.subplots(figsize=(7, 1.4 + 0.6 * len(configs)), facecolor=SURFACE)
  style(ax)
  ax.grid(True, axis="x", color=GRID)
  ax.grid(False, axis="y")
  left = [0] * len(configs)
  for i, c in enumerate(cats):
    vals = [per[k][c] for k in configs]
    ax.barh(configs, vals, left=left, height=0.55, color=SERIES[i], edgecolor=SURFACE, linewidth=2, label=c)
    left = [a + b for a, b in zip(left, vals)]
  ax.set_xlabel("tasks (of 29) with this main failure", color=INK, fontsize=10)
  ax.legend(frameon=False, fontsize=8, ncol=min(4, len(cats)), loc="upper center", bbox_to_anchor=(0.5, -0.35))
  ax.set_title("Where the points were lost" + note, color=INK, fontsize=12, loc="left")
  fig.tight_layout()
  fig.savefig(f"{out}/fig3_failures.png", dpi=180)


def demo():
  random.seed(4)
  types = grading_types() or {f"task-{i}": "checks" for i in range(29)}
  ids = list(types)
  def run(model, base, cost):
    return {"model": model, "cost": cost, "tasks": {t: max(0, min(1, random.gauss(base, 0.22))) for t in ids}}
  runs = {
      "Opus high": run("claude-opus-5-5", 0.42, 6.1),
      "Opus high, no verify": run("claude-opus-5-5", 0.36, 4.0),
      "Opus max": run("claude-opus-5-5", 0.44, 11.5),
      "Gemini high": run("gemini-4-argon", 0.33, 3.2),
      "gpt-oss high": run("gpt-oss-120b", 0.18, 0.6),
  }
  for r in runs.values():
    r["score"] = sum(r["tasks"].values()) / len(r["tasks"])
  cats = ["missing part", "wrong number", "unit error", "format/path", "violated constraint", "time/cost cut"]
  fails = [{"config": c, "task": t, "category": random.choice(cats)} for c in ("Opus high", "Opus high, no verify")
           for t in random.sample(ids, 14)]
  return runs, types, fails


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument("--run", action="append", default=[], help="LABEL=path/to/results.json")
  ap.add_argument("--main")
  ap.add_argument("--failures")
  ap.add_argument("--out", default="analysis/fig")
  ap.add_argument("--demo", action="store_true")
  a = ap.parse_args()
  os.makedirs(a.out, exist_ok=True)
  if a.demo:
    runs, types, fails = demo()
    note = "  [DEMO: invented numbers]"
    main_run = runs["Opus high"]
  else:
    runs = {}
    for spec in a.run:
      label, path = spec.split("=", 1)
      model = json.load(open(path)).get("model", "")
      price = next((p for k, p in PRICES.items() if k in model.lower()), PRICES["opus"])
      runs[label] = load(path, price)
    types = grading_types()
    fails = list(csv.DictReader(open(a.failures))) if a.failures else []
    note = ""
    main_run = runs[a.main or next(iter(runs))]
  fig_frontier(runs, a.out, note)
  fig_tasks(main_run, types, a.out, note)
  if fails:
    fig_failures(fails, a.out, note)
  print("wrote", a.out)


if __name__ == "__main__":
  main()
