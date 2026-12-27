"""These start and kill real processes."""
import subprocess
import sys

import psutil
import pytest

from runtime_fence import (
    BatchKill, HardKill, KillResult, is_process_alive, kill_process
)

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")

SLEEP = "import time; print('ready', flush=True); time.sleep(60)"
STUBBORN = "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); " + SLEEP
# Starts a child, prints its PID, then waits
PARENT = (
    "import subprocess, sys, time; "
    f"c = subprocess.Popen([sys.executable, '-c', {SLEEP!r}], stdout=subprocess.DEVNULL); "
    "print(c.pid, flush=True); time.sleep(60)"
)


@pytest.fixture
def start():
    """Start a Python program and wait for its first line."""
    started = []

    def run(code, *args, **kwargs):
        proc = subprocess.Popen(
            [sys.executable, "-c", code, *map(str, args)],
            stdout=subprocess.PIPE, text=True, **kwargs
        )
        started.append(proc)
        proc.first_line = proc.stdout.readline().strip()
        return proc

    yield run
    for proc in started:
        try:
            family = psutil.Process(proc.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            family = []
        for p in (*family, proc):
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
        proc.wait(10)
        proc.stdout.close()


def gone(pid):
    """True once the process has ended, allowing it a moment."""
    try:
        psutil.Process(pid).wait(5)
    except psutil.NoSuchProcess:
        pass
    except psutil.TimeoutExpired:
        return False
    return True


def test_ends_a_console_program(start):
    proc = start(SLEEP)
    report = kill_process(proc.pid)
    assert report.result in (KillResult.SOFT_KILL_SUCCESS, KillResult.HARD_KILL_SUCCESS)
    assert report.error is None
    assert not is_process_alive(proc.pid)
    proc.wait(5)


def test_leaves_the_caller_and_its_neighbours_running(start):
    """All three share a process group. Only the target may die."""
    neighbour_and_target = (
        "import subprocess, sys\n"
        "from runtime_fence import kill_process\n"
        f"run = lambda: subprocess.Popen([sys.executable, '-c', {SLEEP!r}], stdout=subprocess.PIPE)\n"
        "target, neighbour = run(), run()\n"
        "target.stdout.readline(), neighbour.stdout.readline()\n"
        "kill_process(target.pid)\n"
        "target.wait(5)\n"
        "alive = neighbour.poll() is None\n"
        "neighbour.kill()\n"
        "print('neighbour alive', alive, flush=True)\n"
    )
    caller = start(neighbour_and_target, start_new_session=True)
    assert caller.first_line == "neighbour alive True"
    assert caller.wait(10) == 0


@posix_only
def test_a_group_leader_takes_its_group_with_it(start):
    proc = start(PARENT, start_new_session=True)
    kill_process(proc.pid)
    assert gone(int(proc.first_line))


@posix_only
def test_forces_a_program_that_ignores_sigterm(start):
    proc = start(STUBBORN)
    report = HardKill(soft_timeout_seconds=0.3).kill(proc.pid)
    assert report.result is KillResult.HARD_KILL_SUCCESS
    assert report.soft_signal_sent and report.hard_signal_sent
    proc.wait(5)


def test_no_escalation_leaves_a_stubborn_program_running(start):
    # Windows can't ask a console program to stop, so any of them is stubborn
    proc = start(STUBBORN)
    report = HardKill(soft_timeout_seconds=0.3).kill(proc.pid, escalate=False)
    assert report.result is KillResult.FAILED
    assert report.error
    assert proc.poll() is None


def test_kills_the_whole_tree(start):
    proc = start(PARENT)
    child = int(proc.first_line)
    reports = BatchKill().kill_tree(proc.pid)
    assert reports[-1].pid == proc.pid
    assert child in [r.pid for r in reports]
    assert gone(child) and gone(proc.pid)


def test_a_tree_kill_from_inside_the_tree_reaches_the_root(start):
    """The caller is one of the root's children. It has to live to finish."""
    caller = (
        "import os\n"
        "from runtime_fence import kill_process_tree\n"
        "root = int(os.environ['ROOT'])\n"
        "print([r.pid for r in kill_process_tree(root)][-1] == root, flush=True)\n"
    )
    root = start(
        "import os, subprocess, sys, time\n"
        "os.environ['ROOT'] = str(os.getpid())\n"
        "print('ready', flush=True)\n"
        f"subprocess.Popen([sys.executable, '-c', {caller!r}])\n"
        "time.sleep(60)\n"
    )
    assert root.stdout.readline().strip() == "True"
    root.wait(5)


def test_a_finished_program_is_already_dead(start):
    proc = start("print('done')")
    proc.wait(5)
    assert not is_process_alive(proc.pid)
    assert kill_process(proc.pid).result is KillResult.ALREADY_DEAD


@pytest.mark.parametrize("pid", [0, -1])
def test_refuses_pids_that_mean_a_group(pid, monkeypatch):
    def never(*args):
        raise AssertionError("sent a signal")
    monkeypatch.setattr("os.kill", never)
    assert kill_process(pid).result is KillResult.FAILED


def test_reports_a_kill_the_system_refuses(start, monkeypatch):
    proc = start(SLEEP)

    def denied(self):
        raise psutil.AccessDenied(self.pid)

    def denied_signal(pid, sig):
        raise PermissionError
    with monkeypatch.context() as m:
        m.setattr(psutil.Process, "kill", denied)
        m.setattr("os.kill", denied_signal)
        result = kill_process(proc.pid).result
    assert result is KillResult.PERMISSION_DENIED
    assert proc.poll() is None
