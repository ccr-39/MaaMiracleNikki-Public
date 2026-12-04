"""Recovery from visited rooms and acknowledged-but-ineffective draw inputs."""
from pathlib import Path
from types import SimpleNamespace as NS
from datetime import date
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_home_random_visit as visit
import qjnn_mystery_house as mystery
from qjnn_alliance_commission import OcrItem, Rect


def test_life_bits_restart_returns_from_visiting_room_without_random_input(monkeypatch):
    frame = np.zeros((1280, 720, 3), np.uint8)
    # The exact controls seen in the November 7 unknown-start failure.
    rows = [OcrItem(text, Rect(*box), .99) for text, box in [
        ('房间选择', (0, 165, 80, 31)), ('点击收回', (2, 256, 78, 28)),
        ('搭配师信息', (545, 165, 137, 27)), ('发起委托', (577, 244, 117, 28)),
        ('随便逛逛', (592, 1228, 104, 28))]]
    current = visit.detect_random_visit_state(rows, frame)
    assert current.state is visit.RandomVisitState.VISITING_ROOM
    exited = [False]
    calls = []
    def click(x, y):
        calls.append((x, y))
        exited[0] = True
    session = NS(capture_frame=lambda: frame, recognize_text=lambda _: rows,
                 click=click, sleep=lambda _: None)
    detector = visit.detect_random_visit_state
    monkeypatch.setattr(visit, 'detect_random_visit_state', lambda *a, **kw:
        visit.RandomVisitSnapshot(visit.RandomVisitState.HOME_P2, frame, []) if exited[0]
        else detector(*a, **kw))
    assert visit.prepare_own_room(session, log=lambda _: None)
    assert calls == [current.back_target.center]


def test_restart_stops_if_return_cannot_be_recognized(monkeypatch):
    frame = np.zeros((1280, 720, 3), np.uint8)
    clicks = []
    session = NS(capture_frame=lambda: frame, recognize_text=lambda _: [],
                 sleep=lambda _: None, click=lambda *p: clicks.append(p))
    state = visit.RandomVisitSnapshot(visit.RandomVisitState.VISITING_ROOM, frame, [],
                                     back_target=Rect(28, 22, 56, 56))
    monkeypatch.setattr(visit, 'detect_random_visit_state', lambda *a, **kw: state)
    monkeypatch.setattr(visit, '_observe_state', lambda *a, **kw: None)
    assert not visit.prepare_own_room(session, log=lambda _: None)
    assert len(clicks) == 1


def test_mystery_runtime_uses_atomic_timed_input(monkeypatch):
    calls = []
    class Controller:
        def post_swipe(self, *args):
            calls.append(args)
            return NS(wait=lambda: None, succeeded=True)
    monkeypatch.setattr(mystery, 'guard_runtime_session', lambda context, session: session)
    session = mystery._make_runtime_session(NS(tasker=NS(controller=Controller())))
    session.click(142, 1141)
    assert calls == [(142, 1141, 142, 1141, 100)]


def test_ambiguous_paid_result_retains_fence_and_never_repeats_input(monkeypatch, tmp_path):
    checkpoint = mystery.PaidCheckpoint('2026-11-07', 1, False, None)
    current = NS(remaining_count=999997)
    submitted = []
    path = tmp_path / 'paid.json'
    monkeypatch.setattr(mystery, '_wait_paid_buy_ready', lambda *a, **kw: current)
    def click(*a, **kw):
        kw['before_click']()
        submitted.append(kw['required_remaining_count'])
        return None, current
    monkeypatch.setattr(mystery, 'click_left_buy_one_safe', click)
    monkeypatch.setattr(mystery, '_wait_draw_surface', lambda *a, **kw: None)
    assert mystery._perform_paid_draw(NS(), checkpoint, current, path,
        today=date(2026, 11, 7), log=lambda _: None) is None
    pending = mystery.load_mystery_paid_checkpoint(path, today=date(2026, 11, 7)).checkpoint
    assert pending.paid_in_flight
    assert pending.paid_done == 1
    assert pending.remaining_before == 999997
    assert submitted == [999997]
