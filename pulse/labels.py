"""Turn a failed job into one label from a fixed list. Log text is read in memory and never returned or stored."""
import re

OTHER = "other"


def allowed(cfg):
    return {n for n, _ in cfg["labels"]} | {n for n, _ in cfg["step_labels"]} | {OTHER}


def from_log(text, cfg):
    # Runner setup prints tool names that look like failures, so read only lines near an error marker, then the tail.
    lines = [re.sub(r"^\S+Z ", "", l) for l in text.splitlines()]
    marks = [i for i, l in enumerate(lines) if "##[error]" in l]
    end = marks[0] if marks else len(lines)
    window = "\n".join(lines[max(0, end - 80):end + 1])
    for name, pattern in cfg["labels"]:
        if re.search(pattern, window, re.I | re.M):
            return name
    return OTHER


def from_step(step, cfg):
    for name, pattern in cfg["step_labels"]:
        if re.search(pattern, step or "", re.I):
            return name
    return OTHER
