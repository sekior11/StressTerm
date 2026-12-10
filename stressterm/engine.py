"""Core engine for StressTerm: log parsing, anomaly pinning, watch metrics, filtering, and process runner."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
import os
import queue
import re
import subprocess
import sys
import threading
import time
from typing import Callable, Optional

from stressterm.proc_utils import (
    close_process_handle,
    get_handle_exit_code,
    get_process_creation_time,
    get_process_exit_code,
    is_process_alive,
    open_process_handle,
    resume_process_list,
    suspend_process_tree,
    terminate_process_tree,
)


ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b[()][AB012]")

# Progress parsing regexes (ordered from highest confidence to lowest)
EXPLICIT_PCT_RE = re.compile(
    r"(?:progress|complete(?:d)?|done|进度|完成)\s*[:=]?\s*(\d{1,3}(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
EXPLICIT_FRAC_RE = re.compile(
    r"(?:progress|step|iter(?:ation)?|round|loop|task|进度|轮次)\s*[:=]?\s*(\d+)\s*/\s*(\d+)",
    re.IGNORECASE,
)
BRACKET_FRAC_RE = re.compile(r"[\[\(|]\s*(\d+)\s*/\s*(\d+)\s*(?:[\]\)]|\b)")
OF_FRAC_RE = re.compile(r"\b(\d+)\s+of\s+(\d+)\b", re.IGNORECASE)
TQDM_PCT_RE = re.compile(r"(?<!\w)(\d{1,3}(?:\.\d+)?)\s*%\|")


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences and normalize carriage returns."""
    cleaned = ANSI_ESCAPE_RE.sub("", text)
    if "\r" in cleaned:
        # Handle inline \r updates by keeping the last non-empty segment
        parts = [p for p in cleaned.split("\r") if p]
        cleaned = parts[-1] if parts else ""
    return cleaned


def parse_progress(line: str) -> Optional[tuple[Optional[int], Optional[int], float]]:
    """
    Extract execution progress from a log line.

    Returns:
        (current, total, percentage) if progress is detected, else None.
        percentage is clamped to [0.0, 100.0].
    """
    m = EXPLICIT_FRAC_RE.search(line)
    if m:
        cur, total = int(m.group(1)), int(m.group(2))
        if total > 0 and 0 <= cur <= total:
            return cur, total, min(100.0, (cur / total) * 100.0)

    m = BRACKET_FRAC_RE.search(line)
    if m:
        cur, total = int(m.group(1)), int(m.group(2))
        if total > 0 and 0 <= cur <= total:
            return cur, total, min(100.0, (cur / total) * 100.0)

    m = OF_FRAC_RE.search(line)
    if m:
        cur, total = int(m.group(1)), int(m.group(2))
        if total > 0 and 0 <= cur <= total:
            return cur, total, min(100.0, (cur / total) * 100.0)

    m = EXPLICIT_PCT_RE.search(line)
    if m:
        pct = float(m.group(1))
        if 0.0 <= pct <= 100.0:
            return None, None, pct

    m = TQDM_PCT_RE.search(line)
    if m:
        pct = float(m.group(1))
        if 0.0 <= pct <= 100.0:
            return None, None, pct

    return None


@dataclass
class LogEntry:
    """Represents a single captured terminal line."""

    line_no: int
    timestamp: str
    stream: str  # "stdout", "stderr", "system"
    text: str
    is_anomaly: bool = False
    anomaly_rule: str = ""
    matched_watches: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "line_no": self.line_no,
            "timestamp": self.timestamp,
            "stream": self.stream,
            "text": self.text,
            "is_anomaly": self.is_anomaly,
            "anomaly_rule": self.anomaly_rule,
            "matched_watches": list(self.matched_watches),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "LogEntry":
        return cls(
            line_no=int(data.get("line_no", 0)),
            timestamp=str(data.get("timestamp", "")),
            stream=str(data.get("stream", "stdout")),
            text=str(data.get("text", "")),
            is_anomaly=bool(data.get("is_anomaly", False)),
            anomaly_rule=str(data.get("anomaly_rule", "")),
            matched_watches=list(data.get("matched_watches", [])),
        )


@dataclass
class AnomalyRule:
    """Rule defining what counts as an exception/anomaly line."""

    name: str
    pattern: str
    is_regex: bool = True
    ignore_case: bool = True
    enabled: bool = True
    _compiled: Optional[re.Pattern[str]] = field(default=None, init=False, repr=False)

    def compile(self) -> Optional[re.Pattern[str]]:
        if not self.pattern:
            self._compiled = None
            return None
        flags = re.IGNORECASE if self.ignore_case else 0
        raw = self.pattern if self.is_regex else re.escape(self.pattern)
        self._compiled = re.compile(raw, flags)
        return self._compiled

    def matches(self, text: str) -> bool:
        if not self.enabled or not self.pattern:
            return False
        if self._compiled is None:
            self.compile()
        return bool(self._compiled and self._compiled.search(text))

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "pattern": self.pattern,
            "is_regex": self.is_regex,
            "ignore_case": self.ignore_case,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AnomalyRule":
        return cls(
            name=str(data.get("name", "Custom")),
            pattern=str(data.get("pattern", "")),
            is_regex=bool(data.get("is_regex", True)),
            ignore_case=bool(data.get("ignore_case", True)),
            enabled=bool(data.get("enabled", True)),
        )


def default_anomaly_rules() -> list[AnomalyRule]:
    """Return sensible default rules for stress-testing scripts."""
    return [
        AnomalyRule("ERROR", r"\b(ERROR|CRITICAL|FATAL|PANIC|FAIL(?:ED)?)\b", True, True, True),
        AnomalyRule("EXCEPTION", r"\b(Exception|Traceback \(most recent call last\)|AssertionError|TimeoutError)\b", True, True, True),
        AnomalyRule("TIMEOUT", r"\b(TIMEOUT|TIMED?\s*OUT|ERR_[A-Z0-9_]+)\b", True, True, True),
        AnomalyRule("CRASH", r"\b(Segmentation fault|core dumped|killed|abort(?:ed)?)\b", True, True, True),
        AnomalyRule("致命/异常", r"\[(?:致命|跳过)\]|(?<!无)(?:致命|异常)", True, True, True),
    ]


class AnomalyDetector:
    """Detects anomaly lines and tracks multi-line Python tracebacks."""

    def __init__(self, rules: Optional[list[AnomalyRule]] = None) -> None:
        self.rules: list[AnomalyRule] = rules if rules is not None else default_anomaly_rules()
        for r in self.rules:
            r.compile()
        self._in_traceback = False
        self._traceback_lines_seen = 0

    def reset_state(self) -> None:
        self._in_traceback = False
        self._traceback_lines_seen = 0

    def set_rules(self, rules: list[AnomalyRule]) -> None:
        self.rules = rules
        for r in self.rules:
            r.compile()

    def check(self, text: str, stream: str = "stdout") -> tuple[bool, str]:
        """
        Check whether a line is an anomaly.

        Returns:
            (is_anomaly, matched_rule_name)
        """
        if "Traceback (most recent call last):" in text:
            self._in_traceback = True
            self._traceback_lines_seen = 0
            return True, "TRACEBACK"

        if self._in_traceback:
            self._traceback_lines_seen += 1
            if self._traceback_lines_seen <= 40 and (
                text.startswith("  ") or text.startswith("\t") or re.match(r"^[A-Za-z_][\w.]*(Error|Exception):", text)
            ):
                if re.match(r"^[A-Za-z_][\w.]*(Error|Exception):", text):
                    self._in_traceback = False
                return True, "TRACEBACK"
            self._in_traceback = False

        for rule in self.rules:
            if rule.matches(text):
                return True, rule.name

        return False, ""


def evaluate_threshold(value: float, expr: str) -> bool:
    """Evaluate simple numeric threshold expressions like '>100', '<=5', '!=0', or '100'."""
    expr = expr.strip()
    if not expr:
        return False
    m = re.match(r"^(>=|<=|!=|==|>|<)?\s*(-?\d+(?:\.\d+)?)$", expr)
    if not m:
        return False
    op = m.group(1) or ">"
    target = float(m.group(2))
    if op == ">":
        return value > target
    if op == ">=":
        return value >= target
    if op == "<":
        return value < target
    if op == "<=":
        return value <= target
    if op == "==":
        return value == target
    if op == "!=":
        return value != target
    return False


@dataclass
class WatchRule:
    """Custom monitored keyword/metric entry."""

    name: str
    pattern: str
    is_regex: bool = False
    ignore_case: bool = True
    threshold: str = ""  # e.g. ">100" or "<50"
    enabled: bool = True

    # Runtime metrics
    hits: int = 0
    latest_raw: str = "-"
    latest_num: Optional[float] = None
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    sum_val: float = 0.0
    num_count: int = 0
    alert_active: bool = False
    last_line_no: int = 0
    history: deque[float] = field(default_factory=lambda: deque(maxlen=40))

    _compiled: Optional[re.Pattern[str]] = field(default=None, init=False, repr=False)
    _smart_num_re: Optional[re.Pattern[str]] = field(default=None, init=False, repr=False)

    def compile(self) -> None:
        if not self.pattern:
            self._compiled = None
            self._smart_num_re = None
            return
        flags = re.IGNORECASE if self.ignore_case else 0
        if self.is_regex:
            self._compiled = re.compile(self.pattern, flags)
            self._smart_num_re = None
        else:
            escaped = re.escape(self.pattern)
            self._compiled = re.compile(escaped, flags)
            # Extract number right after keyword, e.g., "latency=23.4ms" or "QPS: 1200"
            self._smart_num_re = re.compile(escaped + r"\s*[:=]?\s*(-?\d+(?:\.\d+)?)", flags)

    def reset_stats(self) -> None:
        self.hits = 0
        self.latest_raw = "-"
        self.latest_num = None
        self.min_val = None
        self.max_val = None
        self.sum_val = 0.0
        self.num_count = 0
        self.alert_active = False
        self.last_line_no = 0
        self.history.clear()

    @property
    def avg_val(self) -> Optional[float]:
        if self.num_count == 0:
            return None
        return self.sum_val / self.num_count

    def process_line(self, text: str, line_no: int) -> bool:
        """Match against a line and update runtime metrics. Returns True if matched."""
        if not self.enabled or not self.pattern:
            return False
        if self._compiled is None:
            self.compile()
        if self._compiled is None:
            return False

        m = self._compiled.search(text)
        if not m:
            return False

        self.hits += 1
        self.last_line_no = line_no

        extracted: Optional[str] = None
        if self.is_regex and m.lastindex and m.lastindex >= 1:
            extracted = m.group(1)
        elif not self.is_regex and self._smart_num_re is not None:
            sm = self._smart_num_re.search(text)
            if sm:
                extracted = sm.group(1)

        if extracted is not None:
            self.latest_raw = extracted
            try:
                num = float(extracted)
                self.latest_num = num
                self.min_val = num if self.min_val is None else min(self.min_val, num)
                self.max_val = num if self.max_val is None else max(self.max_val, num)
                self.sum_val += num
                self.num_count += 1
                self.history.append(num)
                self.alert_active = evaluate_threshold(num, self.threshold)
            except ValueError:
                self.latest_num = None
                self.alert_active = False
        else:
            # Count-only match
            self.latest_raw = f"#{self.hits}"
            self.alert_active = evaluate_threshold(float(self.hits), self.threshold)

        return True

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "pattern": self.pattern,
            "is_regex": self.is_regex,
            "ignore_case": self.ignore_case,
            "threshold": self.threshold,
            "enabled": self.enabled,
        }

    def stats_to_dict(self) -> dict:
        return {
            "hits": self.hits,
            "latest_raw": self.latest_raw,
            "latest_num": self.latest_num,
            "min_val": self.min_val,
            "max_val": self.max_val,
            "sum_val": self.sum_val,
            "num_count": self.num_count,
            "alert_active": self.alert_active,
            "last_line_no": self.last_line_no,
            "history": list(self.history),
        }

    def load_stats_from_dict(self, stats: dict) -> None:
        self.hits = int(stats.get("hits", 0))
        self.latest_raw = str(stats.get("latest_raw", "-"))
        self.latest_num = stats.get("latest_num")
        self.min_val = stats.get("min_val")
        self.max_val = stats.get("max_val")
        self.sum_val = float(stats.get("sum_val", 0.0))
        self.num_count = int(stats.get("num_count", 0))
        self.alert_active = bool(stats.get("alert_active", False))
        self.last_line_no = int(stats.get("last_line_no", 0))
        self.history.clear()
        for val in stats.get("history", []):
            try:
                self.history.append(float(val))
            except (TypeError, ValueError):
                pass

    @classmethod
    def from_dict(cls, data: dict) -> "WatchRule":
        return cls(
            name=str(data.get("name", "Metric")),
            pattern=str(data.get("pattern", "")),
            is_regex=bool(data.get("is_regex", False)),
            ignore_case=bool(data.get("ignore_case", True)),
            threshold=str(data.get("threshold", "")),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class FilterConfig:
    """Configuration for terminal log filtering."""

    include_text: str = ""
    exclude_text: str = ""
    is_regex: bool = False
    ignore_case: bool = True
    quick_mode: str = "all"  # "all", "anomaly", "watch"

    _inc_re: Optional[re.Pattern[str]] = field(default=None, init=False, repr=False)
    _exc_re: Optional[re.Pattern[str]] = field(default=None, init=False, repr=False)
    _compile_error: str = field(default="", init=False, repr=False)

    def compile(self) -> str:
        """Compile patterns; returns error string if regex is invalid, else empty string."""
        self._compile_error = ""
        self._inc_re = None
        self._exc_re = None
        flags = re.IGNORECASE if self.ignore_case else 0

        if self.include_text:
            try:
                pat = self.include_text if self.is_regex else re.escape(self.include_text)
                self._inc_re = re.compile(pat, flags)
            except re.error as exc:
                self._compile_error = f"包含正则无效: {exc}"
                return self._compile_error

        if self.exclude_text:
            try:
                pat = self.exclude_text if self.is_regex else re.escape(self.exclude_text)
                self._exc_re = re.compile(pat, flags)
            except re.error as exc:
                self._compile_error = f"排除正则无效: {exc}"
                return self._compile_error

        return ""

    def matches(self, entry: LogEntry) -> bool:
        if self.quick_mode == "anomaly" and not entry.is_anomaly:
            return False
        if self.quick_mode == "watch" and not entry.matched_watches:
            return False
        if self._inc_re is not None and not self._inc_re.search(entry.text):
            return False
        if self._exc_re is not None and self._exc_re.search(entry.text):
            return False
        return True


class ProcessRunner:
    """Runs commands with file-backed streams so child trees can pause across app exits and resume later."""

    def __init__(
        self,
        on_event: Callable[[dict], None],
        session_dir: str = ".stressterm_session",
    ) -> None:
        self.on_event = on_event
        self.session_dir = os.path.abspath(session_dir)
        self._proc: Optional[subprocess.Popen] = None
        self._stop_requested = threading.Event()
        self._pause_requested = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

        self.is_running = False
        self.is_paused = False

        self._active_root_pid: int = 0
        self._active_root_ctime: Optional[int] = None
        self._attached_handle: Optional[int] = None
        pid = os.getpid()
        self._stdout_path: str = os.path.join(self.session_dir, f"stdout_{pid}.log")
        self._stderr_path: str = os.path.join(self.session_dir, f"stderr_{pid}.log")
        self._out_offset: int = 0
        self._err_offset: int = 0
        self._command: str = ""
        self._cwd: Optional[str] = None
        self._repeat_count: int = 1
        self._current_run_idx: int = 1
        self._paused_snapshot: Optional[dict] = None

    def start(self, command: str, repeat_count: int = 1, cwd: Optional[str] = None, start_run_idx: int = 1) -> None:
        if self.is_running:
            return
        os.makedirs(self.session_dir, exist_ok=True)
        self._stop_requested.clear()
        self._pause_requested.clear()
        self._paused_snapshot = None
        self.is_paused = False
        self.is_running = True

        self._command = command
        self._cwd = cwd or None
        self._repeat_count = max(1, repeat_count)
        self._current_run_idx = max(1, start_run_idx)
        self._out_offset = 0
        self._err_offset = 0

        # Truncate stream files for a fresh session start
        for p in (self._stdout_path, self._stderr_path):
            with open(p, "wb"):
                pass

        self._thread = threading.Thread(
            target=self._run_worker,
            args=(self._command, self._repeat_count, self._cwd, self._current_run_idx),
            daemon=True,
        )
        self._thread.start()

    def send_stdin(self, text: str) -> bool:
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return False
        try:
            proc.stdin.write(text.encode("utf-8") + b"\n")
            proc.stdin.flush()
            return True
        except OSError:
            return False

    def pause(self, detach: bool = False) -> Optional[dict]:
        """Suspend the running process tree without killing it, returning a resumable snapshot."""
        if self._paused_snapshot is not None and not self.is_running:
            return self._paused_snapshot
        if not self.is_running:
            return None

        root_pid = self._active_root_pid
        paused_procs = suspend_process_tree(root_pid) if root_pid > 0 else []
        self._pause_requested.set()

        if self._thread is not None and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.5)

        if detach:
            with self._lock:
                proc = self._proc
                self._proc = None
            if proc is not None:
                if proc.stdin is not None:
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass
                # Mark as handled so Popen.__del__ does not warn about intentionally detached suspended child
                if proc.returncode is None:
                    proc.returncode = 0
            close_process_handle(self._attached_handle)
            self._attached_handle = None

        snapshot = {
            "root_pid": root_pid,
            "root_ctime": self._active_root_ctime,
            "paused_procs": paused_procs,
            "stdout_path": self._stdout_path,
            "stderr_path": self._stderr_path,
            "out_offset": self._out_offset,
            "err_offset": self._err_offset,
            "run_idx": self._current_run_idx,
            "repeat_count": self._repeat_count,
            "command": self._command,
            "cwd": self._cwd or "",
        }
        self._paused_snapshot = snapshot
        self.is_running = False
        self.is_paused = True
        self.on_event({"type": "paused", "snapshot": snapshot})
        return snapshot

    def resume(self) -> bool:
        """Resume from the current paused snapshot."""
        if not self._paused_snapshot or self.is_running:
            return False
        return self.resume_from_snapshot(self._paused_snapshot)

    def resume_from_snapshot(self, snapshot: dict) -> bool:
        """Resume a suspended process tree from a saved snapshot and continue tailing its output."""
        if self.is_running:
            return False

        root_pid = int(snapshot.get("root_pid", 0))
        root_ctime = snapshot.get("root_ctime")
        paused_procs = list(snapshot.get("paused_procs", []))

        if not is_process_alive(root_pid, root_ctime):
            # Drain any trailing output written before the process died
            self._stdout_path = str(snapshot.get("stdout_path", self._stdout_path))
            self._stderr_path = str(snapshot.get("stderr_path", self._stderr_path))
            self._out_offset = int(snapshot.get("out_offset", 0))
            self._err_offset = int(snapshot.get("err_offset", 0))
            self._tail_once(flush_eof=True)
            self._paused_snapshot = None
            self.is_paused = False
            return False

        self._stop_requested.clear()
        self._pause_requested.clear()
        self.is_paused = False
        self.is_running = True

        self._active_root_pid = root_pid
        self._active_root_ctime = root_ctime
        # Hold an OS handle BEFORE resuming so exit code stays readable even after immediate exit
        close_process_handle(self._attached_handle)
        self._attached_handle = open_process_handle(root_pid)
        self._stdout_path = str(snapshot.get("stdout_path", self._stdout_path))
        self._stderr_path = str(snapshot.get("stderr_path", self._stderr_path))
        self._out_offset = int(snapshot.get("out_offset", 0))
        self._err_offset = int(snapshot.get("err_offset", 0))
        self._current_run_idx = int(snapshot.get("run_idx", 1))
        self._repeat_count = max(1, int(snapshot.get("repeat_count", 1)))
        self._command = str(snapshot.get("command", ""))
        self._cwd = str(snapshot.get("cwd", "")) or None
        self._paused_snapshot = None

        if paused_procs:
            resume_process_list(paused_procs)
        else:
            resume_process_list([{"pid": root_pid, "ctime": root_ctime}])

        self._thread = threading.Thread(
            target=self._resume_worker,
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_requested.set()
        self._pause_requested.clear()

        if self._paused_snapshot is not None:
            snap = self._paused_snapshot
            self._paused_snapshot = None
            self.is_paused = False
            terminate_process_tree(int(snap.get("root_pid", 0)), snap.get("paused_procs"))
            return

        with self._lock:
            proc = self._proc
        pid = proc.pid if proc is not None else self._active_root_pid
        if pid > 0:
            terminate_process_tree(pid)

    def _read_stream_chunk(self, path: str, offset: int, stream_name: str, flush_eof: bool) -> int:
        if not path or not os.path.exists(path):
            return offset
        try:
            with open(path, "rb") as f:
                f.seek(offset)
                chunk = f.read()
        except OSError:
            return offset

        if not chunk:
            return offset

        if flush_eof:
            consume_len = len(chunk)
        else:
            last_nl = chunk.rfind(b"\n")
            if last_nl < 0:
                return offset
            consume_len = last_nl + 1

        text_block = chunk[:consume_len].decode("utf-8", errors="replace")
        for line in text_block.splitlines():
            self.on_event({
                "type": "line",
                "stream": stream_name,
                "text": line.rstrip("\r"),
            })
        return offset + consume_len

    def _tail_once(self, flush_eof: bool = False) -> None:
        self._out_offset = self._read_stream_chunk(self._stdout_path, self._out_offset, "stdout", flush_eof)
        self._err_offset = self._read_stream_chunk(self._stderr_path, self._err_offset, "stderr", flush_eof)

    def _launch_single_run(self, command: str, cwd: Optional[str]) -> Optional[subprocess.Popen]:
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env.setdefault("PYTHONIOENCODING", "utf-8")

        f_out = open(self._stdout_path, "ab")
        f_err = open(self._stderr_path, "ab")
        popen_kwargs: dict = {
            "shell": True,
            "stdin": subprocess.PIPE,
            "stdout": f_out,
            "stderr": f_err,
            "env": env,
            "cwd": cwd or None,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        else:
            popen_kwargs["start_new_session"] = True

        try:
            proc = subprocess.Popen(command, **popen_kwargs)
        finally:
            f_out.close()
            f_err.close()
        return proc

    def _watch_active_process(self) -> tuple[bool, int]:
        """Watch active process until it exits or pause is requested. Returns (was_paused, returncode)."""
        while not self._pause_requested.is_set():
            self._tail_once(flush_eof=False)

            with self._lock:
                proc = self._proc

            if proc is not None:
                rc = proc.poll()
            elif self._attached_handle is not None:
                rc = get_handle_exit_code(self._attached_handle)
            else:
                rc = get_process_exit_code(self._active_root_pid)

            if rc is not None:
                self._tail_once(flush_eof=True)
                if proc is not None and proc.stdin is not None:
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass
                with self._lock:
                    self._proc = None
                close_process_handle(self._attached_handle)
                self._attached_handle = None
                self._active_root_pid = 0
                self._active_root_ctime = None
                return False, int(rc)

            time.sleep(0.03)

        # Paused: drain complete lines already flushed before suspension
        self._tail_once(flush_eof=False)
        return True, 0

    def _run_loop_from(self, start_idx: int, start_ts: float, attach_existing: bool) -> None:
        last_rc = 0
        was_paused = False
        try:
            for run_idx in range(start_idx, self._repeat_count + 1):
                if self._stop_requested.is_set() or self._pause_requested.is_set():
                    break

                self._current_run_idx = run_idx

                if not (attach_existing and run_idx == start_idx):
                    self.on_event({
                        "type": "run_start",
                        "run_idx": run_idx,
                        "repeat_count": self._repeat_count,
                    })
                    try:
                        proc = self._launch_single_run(self._command, self._cwd)
                    except Exception as exc:
                        self.on_event({
                            "type": "line",
                            "stream": "stderr",
                            "text": f"[StressTerm] 无法启动命令: {exc}",
                        })
                        last_rc = -1
                        break

                    with self._lock:
                        self._proc = proc
                    self._active_root_pid = proc.pid
                    self._active_root_ctime = get_process_creation_time(proc.pid)

                was_paused, last_rc = self._watch_active_process()
                if was_paused:
                    break

                self.on_event({
                    "type": "run_end",
                    "run_idx": run_idx,
                    "repeat_count": self._repeat_count,
                    "returncode": last_rc,
                })

                if self._stop_requested.is_set():
                    break
        finally:
            if not was_paused:
                self.is_running = False
                self._active_root_pid = 0
                self._active_root_ctime = None
                elapsed = time.monotonic() - start_ts
                self.on_event({
                    "type": "finished",
                    "stopped": self._stop_requested.is_set(),
                    "returncode": last_rc,
                    "elapsed": elapsed,
                })

    def _run_worker(self, command: str, repeat_count: int, cwd: Optional[str], start_run_idx: int) -> None:
        self._run_loop_from(start_idx=start_run_idx, start_ts=time.monotonic(), attach_existing=False)

    def _resume_worker(self) -> None:
        self._run_loop_from(start_idx=self._current_run_idx, start_ts=time.monotonic(), attach_existing=True)


def format_duration(seconds: float) -> str:
    """Format elapsed seconds as HH:MM:SS.d."""
    if seconds < 0:
        seconds = 0.0
    total_tenths = int(seconds * 10)
    tenths = total_tenths % 10
    total_sec = total_tenths // 10
    hrs = total_sec // 3600
    mins = (total_sec % 3600) // 60
    secs = total_sec % 60
    return f"{hrs:02d}:{mins:02d}:{secs:02d}.{tenths}"


def now_timestamp() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]
