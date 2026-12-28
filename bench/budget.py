"""The owner's token and time caps, kept on disk so that no interruption gives spend back.

All four token kinds count: input, cache read, cache creation and output. The CLI reports usage only for a request
that has already been sent, so the cap holds back RESERVE, the largest one request can be: a run is stopped as soon as
one more request of that size might not fit. That needs one request in flight at a time (see arms.arm_env).

The ledger is written before every model process starts and on each usage report. An entry still open when the ledger
is loaded belongs to a runner that died: it is charged as last reported plus RESERVE.
"""
from __future__ import annotations

import fcntl
import json
import math
import os
import threading
import time
from pathlib import Path

KINDS = ("input", "cache_read", "cache_creation", "output")
CONTEXT_WINDOW = 200_000   # arm_env turns the 1M window off
MAX_OUTPUT = 16_000        # arm_env sets CLAUDE_CODE_MAX_OUTPUT_TOKENS to this
RESERVE = CONTEXT_WINDOW + MAX_OUTPUT
BEAT_S = 2.0
QUOTA_STOP = {"five_hour": 0.80, "seven_day": 0.70}
BILLED_OVERAGE = ("allowed", "allowed_warning")   # the account would pay for usage beyond the plan


class BudgetError(RuntimeError):
    pass


def total(usage: dict) -> int:
    return sum(usage.get(k, 0) for k in KINDS)


def over_quota(rate_limit: dict | None) -> str | None:
    windows = (rate_limit or {}).get("unifiedWindows") or {}
    for name, limit in QUOTA_STOP.items():
        used = (windows.get(name) or {}).get("utilization")
        if used is not None and used >= limit:
            return f"{name} utilisation {used:.2f} >= {limit}"
    return None


def plan_stop(rate_limit: dict | None) -> str | None:
    """Why a rate-limit report ends the session."""
    info = rate_limit or {}
    if info.get("isUsingOverage") or info.get("overageStatus") in BILLED_OVERAGE:
        return "extra usage (billed) is enabled or in use: turn it off in the account settings"
    over = over_quota(info)
    return f"plan usage limit: {over}" if over else None


def from_api(u: dict) -> dict:
    return {"input": u.get("input_tokens") or 0, "cache_read": u.get("cache_read_input_tokens") or 0,
            "cache_creation": u.get("cache_creation_input_tokens") or 0, "output": u.get("output_tokens") or 0}


class Meter:
    """Usage of one running session, per API response, from its stream-json events. A response's output is final only
    once its message_delta arrived (`--include-partial-messages`); until then it is charged as MAX_OUTPUT."""

    def __init__(self) -> None:
        self.responses: dict = {}
        self.current: dict = {}   # parent tool use id -> the response being streamed
        self.plan_stop: str | None = None

    def _merge(self, key, usage: dict | None, final: bool = False) -> None:
        if key is None or not usage:
            return
        r = self.responses.setdefault(key, {**dict.fromkeys(KINDS, 0), "final": False})
        for k, v in from_api(usage).items():
            r[k] = max(r[k], v)
        r["final"] = r["final"] or final

    def add(self, d: dict) -> None:
        kind = d.get("type")
        if kind == "stream_event":
            e, parent = d.get("event") or {}, d.get("parent_tool_use_id")
            if e.get("type") == "message_start":
                m = e.get("message") or {}
                self.current[parent] = m.get("id") or len(self.responses)
                self._merge(self.current[parent], m.get("usage"))
            elif e.get("type") == "message_delta":
                self._merge(self.current.get(parent), e.get("usage"), final=True)
        elif kind == "assistant":
            m = d.get("message") or {}
            self._merge(m.get("id") or len(self.responses), m.get("usage"))
        elif kind == "rate_limit_event":
            self.plan_stop = self.plan_stop or plan_stop(d.get("rate_limit_info"))

    def breakdown(self) -> dict:
        """As reported."""
        return {k: sum(r[k] for r in self.responses.values()) for k in KINDS}

    def charged(self) -> int:
        """Never less than the responses seen so far can cost."""
        return sum(total(r) + (0 if r["final"] else max(0, MAX_OUTPUT - r["output"])) for r in self.responses.values())


class Budget:
    """One ledger per phase. Wall time is the time runners were running, summed over resumes."""

    def __init__(self, path: Path, max_tokens: int | None = None, max_minutes: float | None = None) -> None:
        self.path, self.max_tokens, self.max_minutes = path, max_tokens, max_minutes
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(path.with_suffix(".lock"), "w")
        try:
            fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._file.close()
            raise BudgetError(f"another runner holds {path}")
        state = {"tokens": 0, "wall_s": 0.0, "open": None, "running": False}
        if path.exists():
            try:
                state = json.loads(path.read_text())
                self.tokens, self._wall = int(state["tokens"]), float(state["wall_s"])
                left_open = state["open"]
                if left_open is not None:
                    self.tokens += int(left_open["tokens"]) + RESERVE
                self._wall += BEAT_S if state["running"] else 0.0
            except (ValueError, KeyError, TypeError) as e:
                self._file.close()
                raise BudgetError(f"cannot read the spend ledger {path}: {e}")
        else:
            self.tokens, self._wall = 0, 0.0
        self._open: int | None = None
        self._start = time.monotonic()
        self._lock = threading.RLock()
        self._done = threading.Event()
        self._save()
        self._beat = threading.Thread(target=self._heartbeat, daemon=True)
        self._beat.start()

    def wall_s(self) -> float:
        return self._wall + time.monotonic() - self._start

    def _save(self, running: bool = True) -> None:
        with self._lock:
            state = {"tokens": self.tokens, "wall_s": round(self.wall_s(), 1), "running": running,
                     "open": None if self._open is None else {"tokens": self._open},
                     "max_tokens": self.max_tokens, "max_minutes": self.max_minutes}
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w") as f:
                f.write(json.dumps(state) + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)

    def _heartbeat(self) -> None:
        while not self._done.wait(BEAT_S):
            self._save()

    def room(self) -> float:
        """Tokens a session may report before it has to be stopped."""
        return math.inf if self.max_tokens is None else self.max_tokens - RESERVE - self.tokens

    def seconds_left(self) -> float:
        return math.inf if self.max_minutes is None else self.max_minutes * 60 - self.wall_s()

    def stop(self) -> str | None:
        """Why no further model process may start."""
        if self.room() <= 0:
            return (f"token cap: {self.tokens} spent and {RESERVE} held back for one request leave nothing of "
                    f"{self.max_tokens}")
        if self.seconds_left() <= 0:
            return f"time cap: {self.wall_s() / 60:.0f} >= {self.max_minutes} min"
        return None

    def begin(self) -> None:
        with self._lock:
            self._open = 0
            self._save()

    def progress(self, tokens: int) -> None:
        with self._lock:
            if tokens != self._open:
                self._open = tokens
                self._save()

    def end(self, tokens: int) -> None:
        with self._lock:
            self.tokens += tokens
            self._open = None
            self._save()

    def close(self) -> None:
        self._done.set()
        self._beat.join()
        self._save(running=False)
        self._file.close()
