"""从 scores JSON 生成 markdown 摘要表（论文表图由 reports/ 再加工）。"""
from __future__ import annotations


def render_summary(results: dict) -> str:
    lines = ["| system | run | metric | value |", "|---|---|---|---|"]
    for system, runs in sorted(results.items()):
        for run_id, block in sorted(runs.items()):
            for key, val in sorted(block.items()):
                lines.append(f"| {system} | {run_id} | {key} | `{val}` |")
    return "\n".join(lines) + "\n"
