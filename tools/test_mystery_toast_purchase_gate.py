"""A clothing-progress toast exposes controls but must never authorize a draw."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_mystery_house as mystery
from qjnn_alliance_commission import OcrItem, Rect


def rows(toast):
    values = [
        ('谜之屋·谜之阁', (239, 64, 237, 37)),
        ('买一个', (83, 1124, 114, 44)),
        ('花费 3000', (62, 1200, 120, 28)),
    ]
    if toast:
        # Exact geometry from the failed 2026-11-10 final paid input.
        values += [('数：999997', (506, 1061, 131, 25)),
                   ('虔诚之花', (312, 1077, 95, 29)), ('2/7', (248, 1121, 40, 27))]
    else:
        values += [('今日剩余购买次数：999997', (328, 1060, 309, 26))]
    return [OcrItem(text, Rect(*box), .99) for text, box in values]


class Session:
    def __init__(self, toast=lambda t: False):
        self.frame = np.zeros((1280, 720, 3), np.uint8)
        self.now = 0.
        self.toast = toast
        self.clicks = []
    def capture_frame(self): return self.frame.copy()
    def recognize_text(self, frame): return rows(self.toast(self.now))
    def sleep(self, seconds): self.now += seconds
    def monotonic(self): return self.now
    def click(self, *point): self.clicks.append(point)


@pytest.fixture(autouse=True)
def no_other_overlays(monkeypatch):
    monkeypatch.setattr(mystery, 'detect_reward_surface', lambda *a: False)
    monkeypatch.setattr(mystery, 'home_random_visit_loading_classifier', lambda *a: False)
    monkeypatch.setattr(mystery, 'handle_transient_if_present',
                        lambda s, f, i, **kw: (mystery.GlobalTransientResult.NOT_TRANSIENT, f, i))
    monkeypatch.setattr(mystery, 'log_mystery_failure', lambda *a, **kw: None)


def test_partial_counter_can_reconcile_but_cannot_authorize_payment():
    session = Session()
    assert mystery.detect_mystery_remaining_purchase_count(rows(True), session.frame)[0] == 999997
    assert mystery.detect_mystery_remaining_purchase_count(
        rows(True), session.frame, allow_suffix=False) is None


def test_paid_ready_waits_for_toast_to_clear_then_settles_full_counter():
    session = Session(lambda t: t < 4)
    current = mystery.detect_mystery_pavilion_state(rows(True), session.frame)
    assert current is not None  # Old geometry-only gate treated this as ready.
    page = mystery._wait_paid_buy_ready(session, current, log=lambda _: None)
    assert page is not None
    assert session.now >= 4 + mystery.PAID_PAGE_SETTLE_SECONDS
    assert session.clicks == []


def test_reappearing_toast_resets_settle_window():
    session = Session(lambda t: 1 <= t < 3)
    current = mystery.detect_mystery_pavilion_state(rows(False), session.frame)
    assert mystery._wait_paid_buy_ready(session, current, log=lambda _: None) is not None
    assert session.now >= 3 + mystery.PAID_PAGE_SETTLE_SECONDS


def test_toast_at_final_gate_never_arms_or_submits_purchase():
    session = Session(lambda t: True)
    armed = []
    assert mystery.click_left_buy_one_safe(
        session, pavilion='mystery', allowed_states={mystery.MysteryState.PAID_3000},
        required_remaining_count=999997, before_click=lambda: armed.append(True),
        log=lambda _: None) is None
    assert armed == session.clicks == []


def test_clear_final_gate_arms_and_submits_exactly_one_draw():
    session = Session()
    armed = []
    assert mystery.click_left_buy_one_safe(
        session, pavilion='mystery', allowed_states={mystery.MysteryState.PAID_3000},
        required_remaining_count=999997, before_click=lambda: armed.append(True),
        log=lambda _: None) is not None
    assert armed == [True]
    assert session.clicks == [(142, 1141)]


def test_persistent_toast_gets_one_neutral_dismiss_then_stops_without_purchase():
    session = Session(lambda t: True)
    current = mystery.detect_mystery_pavilion_state(rows(True), session.frame)
    assert mystery._wait_paid_buy_ready(session, current, log=lambda _: None) is None
    assert session.now == mystery.PAGE_TIMEOUT_SECONDS
    assert session.clicks == [(360, 520)]


def test_hint_dismiss_restores_full_counter_before_paid_readiness():
    session = Session()
    session.toast = lambda t: not session.clicks
    current = mystery.detect_mystery_pavilion_state(rows(True), session.frame)
    assert mystery._wait_paid_buy_ready(session, current, log=lambda _: None) is not None
    assert session.clicks == [(360, 520)]
    assert session.now >= 5 + mystery.PAID_PAGE_SETTLE_SECONDS


def test_suffix_without_named_hint_never_authorizes_neutral_tap():
    session = Session(lambda t: True)
    session.recognize_text = lambda frame: [i for i in rows(True) if i.text != '虔诚之花']
    current = mystery.detect_mystery_pavilion_state(rows(True), session.frame)
    assert mystery._wait_paid_buy_ready(session, current, log=lambda _: None) is None
    assert session.clicks == []
