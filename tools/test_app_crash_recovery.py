"""Shared dispatch recovers desktop crashes without replaying business input."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from threading import Event

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
from qjnn_crash_recovery import execute_with_crash_recovery, MAX_APP_RESTARTS
from qjnn_home_progress import HomeTaskProgress
from qjnn_run_state import RunState


class Clock:
    now = 0.
    def monotonic(self): return self.now
    def sleep(self, seconds): self.now += seconds


def run_case(*, results=(1, 0), foreground=lambda: 'launcher', start_result=0,
             cancelled=lambda: False, reconnect_result=True, on_restarted=lambda: None):
    clock, calls, iterator = Clock(), [], iter(results)
    def task():
        calls.append('task')
        return next(iterator, 1)
    def start():
        calls.append('start')
        return start_result
    def reconnect():
        calls.append('connect')
        return reconnect_result
    result = execute_with_crash_recovery('example', run_task=task,
        start_game=start, reconnect=reconnect, foreground=foreground,
        launcher=lambda: 'launcher', on_restarted=on_restarted, cancelled=cancelled,
        sleep=clock.sleep, monotonic=clock.monotonic, log=lambda _: None)
    return result, calls, clock


@pytest.mark.parametrize('entry', ['QJNN_HomeDaily', 'QJNN_StaminaDaily', 'QJNN_MysteryHouseDaily'])
def test_task_runtime_dispatches_every_entry_with_same_options_and_run_state(monkeypatch, entry):
    import tools.run_task as runner
    runtime = runner.TaskRuntime()
    state = RunState()
    state.record('mystery_house_daily_state.json').write({'paid_in_flight': True})
    runtime._run_state = state
    runtime.tasker = object()
    runtime.resource = NS()
    connections = []
    runtime.controller = NS(post_connection=lambda:
        NS(wait=lambda: connections.append(True) or NS(succeeded=True)), input_uncertain=True)
    monkeypatch.setattr(runtime, '_privacy_ready', lambda stop: True)
    import qjnn_foreground
    monkeypatch.setattr(qjnn_foreground, 'focused_package', lambda _: 'launcher')
    monkeypatch.setattr(qjnn_foreground, 'launcher_package', lambda _: 'launcher')
    calls, outcomes = [], iter([1, 0, 0])
    options = {'max_items': 4}
    def pipeline(tasker, name, **kw):
        calls.append((name, kw['task_options']))
        assert runtime._run_state is state
        return next(outcomes)
    monkeypatch.setattr(runner, '_run_pipeline', pipeline)
    assert runtime.execute(entry, task_options=options) == 0
    assert calls == [(entry, options), ('QJNN_StartAndEnterHome', None), (entry, options)]
    assert connections == [True]
    assert state.record('mystery_house_daily_state.json').read()['paid_in_flight']


def test_desktop_restarts_then_resumes_only_failed_task():
    result, calls, _ = run_case()
    assert result == 0
    assert calls == ['task', 'connect', 'start', 'task']


@pytest.mark.parametrize('package', ['game', 'com.tencent.mm', 'other.app'])
def test_failure_in_game_or_other_app_never_relaunches(package):
    result, calls, _ = run_case(foreground=lambda: package)
    assert result == 1 and calls == ['task']


def test_unknown_foreground_times_out_without_input():
    result, calls, clock = run_case(foreground=lambda: None)
    assert result == 1 and calls == ['task']
    assert clock.now == 20


def test_transient_system_restart_waits_until_desktop_is_stable():
    packages = iter([None, 'launcher', None, 'launcher', 'launcher'])
    result, calls, clock = run_case(foreground=lambda: next(packages))
    assert result == 0 and calls == ['task', 'connect', 'start', 'task']
    assert clock.now == 2


def test_repeated_crashes_have_finite_restart_budget():
    result, calls, _ = run_case(results=[1] * 20)
    assert result == 1
    assert calls.count('start') == MAX_APP_RESTARTS
    assert calls.count('task') == MAX_APP_RESTARTS + 1


def test_failed_startup_does_not_resubmit_business_task():
    result, calls, _ = run_case(start_result=1)
    assert result == 1 and calls.count('task') == 1
    assert calls.count('start') == MAX_APP_RESTARTS


def test_success_and_user_stop_do_not_restart():
    assert run_case(results=[0])[:2] == (0, ['task'])
    assert run_case(results=[130])[:2] == (130, ['task'])
    assert run_case(cancelled=lambda: True)[:2] == (130, [])


def test_failed_connection_does_not_launch_or_replay():
    assert run_case(reconnect_result=False)[:2] == (1, ['task', 'connect'])


def test_home_restart_preserves_confirmed_visits_and_life_bits():
    state = RunState()
    progress = HomeTaskProgress(state.record('home_daily_state.json'))
    progress.mark_life_bits('started_8h')
    progress.begin_visit()
    progress.confirm_visit()
    progress.begin_visit()
    result, _, _ = run_case(on_restarted=progress.after_app_restart)
    assert result == 0
    resumed = HomeTaskProgress(state.record('home_daily_state.json'))
    assert resumed.successful_visits == 1 and not resumed.visit_pending
    assert resumed.life_bits_reason == 'started_8h'


def test_cancellation_during_desktop_wait_never_connects():
    clock, stop, calls = Clock(), Event(), []
    def sleep(seconds):
        clock.sleep(seconds)
        stop.set()
    assert execute_with_crash_recovery('example', run_task=lambda: 1,
        reconnect=lambda: calls.append('connect'), start_game=lambda: calls.append('start'),
        foreground=lambda: 'launcher', launcher=lambda: 'launcher', cancelled=stop.is_set,
        sleep=sleep, monotonic=clock.monotonic, log=lambda _: None) == 130
    assert calls == []
