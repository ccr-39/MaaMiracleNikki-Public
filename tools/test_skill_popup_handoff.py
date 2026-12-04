"""Skill unlock animations must not abort a stamina clear or expose controls."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_common_popup as popup


def detection(kind):
    return popup.CommonPopupDetection(
        kind, kind is not popup.CommonPopupKind.NONE, True, 1.,
        (30, 265, 660, 575), (240, 870, 240, 120), (0, 0, 0, 0),
        title_text='学会新技能', title_box=(250, 330, 230, 50))


class Session:
    def __init__(self, kinds):
        self.kinds = iter(kinds)
        self.now = 0.
        self.clicks = []
        self.captures = 0

    def monotonic(self): return self.now
    def sleep(self, seconds): self.now += seconds
    def capture_frame(self):
        self.captures += 1
        return np.zeros((1280, 720, 3), np.uint8)
    def recognize_text(self, frame):
        return detection(next(self.kinds, popup.CommonPopupKind.NONE))
    def click(self, *point): self.clicks.append(point)


@pytest.fixture(autouse=True)
def recognize(monkeypatch):
    monkeypatch.setattr(popup, 'detect_common_safe_popup',
                        lambda frame, items: items if isinstance(items, popup.CommonPopupDetection)
                        else detection(popup.CommonPopupKind.NONE))


def test_single_ocr_miss_does_not_prove_disappearance():
    session = Session([popup.CommonPopupKind.NONE, popup.CommonPopupKind.SKILL_UNLOCK,
                       popup.CommonPopupKind.SKILL_UNLOCK])
    gone, polls, _, _ = popup.wait_for_popup_disappear(session, log=lambda _: None)
    assert gone and polls >= 5
    assert session.now >= popup.COMMON_POPUP_ANIMATION_SETTLE_SECONDS
    assert session.clicks == []


def test_late_skill_in_handoff_waits_then_retries_only_verified_popup():
    skill, none = popup.CommonPopupKind.SKILL_UNLOCK, popup.CommonPopupKind.NONE
    # First click appears to close the card, then it returns in the handoff.
    session = Session([none] * 4 + [skill] * 16 + [none] * 6)
    guard = popup.CommonPopupGuard(capture=lambda *a: True, log=lambda _: None)
    session._qjnn_common_popup_guard = guard
    result, _, _ = popup.handle_transient_if_present(
        session, session.capture_frame(), detection(skill), log=lambda _: None)
    assert result is popup.GlobalTransientResult.HANDLED_POPUP
    assert len(session.clicks) == 2
    assert session.now >= 5 + popup.COMMON_POPUP_ANIMATION_SETTLE_SECONDS
    assert all(240 <= x < 480 and 870 <= y < 990 for x, y in session.clicks)


def test_persistent_skill_remains_bounded():
    session = Session([popup.CommonPopupKind.SKILL_UNLOCK] * 1000)
    session._qjnn_common_popup_guard = popup.CommonPopupGuard(
        capture=lambda *a: True, log=lambda _: None)
    result, _, _ = popup.handle_transient_if_present(
        session, session.capture_frame(), detection(popup.CommonPopupKind.SKILL_UNLOCK),
        log=lambda _: None)
    assert result is popup.GlobalTransientResult.ERROR
    assert len(session.clicks) == popup.MAX_COMMON_POPUP_DISMISS
    assert session.now < 60


def test_unknown_handoff_never_receives_a_second_click():
    session = Session([popup.CommonPopupKind.NONE] * 4 + [popup.CommonPopupKind.UNKNOWN])
    session._qjnn_common_popup_guard = popup.CommonPopupGuard(
        capture=lambda *a: True, log=lambda _: None)
    result, _, _ = popup.handle_transient_if_present(
        session, session.capture_frame(), detection(popup.CommonPopupKind.SKILL_UNLOCK),
        log=lambda _: None)
    assert result is popup.GlobalTransientResult.ERROR
    assert len(session.clicks) == 1
