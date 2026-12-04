"""First-use notices must hand control back to registration and reward flows."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
from qjnn_alliance_commission import OcrItem, Rect
import qjnn_common_popup as popup
import qjnn_competition_enter as registration
import qjnn_dreamweaver_commission as dreamweaver


class Session:
    def __init__(self, before, after):
        self.items, self.after = before, after
        self.now = 0.
        self.clicks = []
        self._qjnn_common_popup_guard = popup.CommonPopupGuard(capture=lambda *a: True, log=lambda _: None)
    def capture_frame(self):
        return np.full((1280, 720, 3), 240, np.uint8)
    def recognize_text(self, frame): return self.items
    def sleep(self, seconds): self.now += seconds
    def monotonic(self): return self.now
    def click(self, *point):
        self.clicks.append(point)
        self.items = self.after


def item(text, box): return OcrItem(text, Rect(*box), .99)


def test_registration_confirms_first_use_notice_then_recognizes_dressing(monkeypatch):
    monkeypatch.setattr(registration, 'competition_time_restricted', lambda: False)
    controls = [item('换好了', (50, 1180, 120, 50)), item('套装', (430, 760, 80, 40))]
    notice = controls + [item('【搜索】功能优化', (170, 520, 380, 40)),
                         item('确定', (311, 744, 95, 45))]
    session = Session(notice, controls)
    result = registration.wait(session, lambda items, frame: True if registration.dressing(items, frame) else None)
    assert result is not None
    assert session.clicks == [(358, 766)]


def test_notice_hands_reward_card_back_to_dreamweaver():
    notice = [item('确定', (432, 694, 97, 44))]
    reward = [item('恭喜获得', (260, 256, 200, 55)),
              item('奖励', (125, 350, 220, 35)), item('提交成功', (300, 625, 120, 35))]
    session = Session(notice, reward)
    result, frame, items = popup.handle_transient_if_present(session, session.capture_frame(), notice, log=lambda _: None)
    assert result is popup.GlobalTransientResult.HANDLED_POPUP
    assert dreamweaver.is_reward(items)
    assert popup.detect_common_safe_popup(frame, items).kind is popup.CommonPopupKind.NONE
    assert session.clicks == [(480, 716)]


def test_submission_confirmation_remains_with_its_slot_handler():
    frame = np.full((1280, 720, 3), 240, np.uint8)
    items = [item('确定要提交这些物品吗', (200, 500, 300, 40)),
             item('确定', (432, 694, 97, 44)), item('取消', (180, 694, 97, 44))]
    assert popup.detect_common_safe_popup(frame, items).kind is not popup.CommonPopupKind.NOTICE_CONFIRM
    assert dreamweaver._submit_confirmation(items, frame) is not None


@pytest.mark.parametrize('remaining,expected', [(2, 'free'), (1, 'free'), (0, 'paid')])
def test_float_island_accepts_account_specific_free_quota(remaining, expected):
    frame = np.zeros((1600, 900, 3), np.uint8)
    items = [item('浮梦岛', (330, 80, 220, 60)),
             item('探索一次', (150, 1430, 200, 60)),
             item(f'免费领取 {remaining}/2', (155, 1530, 190, 40))]
    state = dreamweaver.detect_float_island(items, frame)
    assert state.state.value == expected
    assert state.free_remaining == remaining


def test_float_island_uses_both_free_attempts_then_leaves(monkeypatch):
    frame = np.zeros((1600, 900, 3), np.uint8)
    box = Rect(150, 1430, 200, 60)
    state = lambda n: dreamweaver.FloatIslandSnapshot(
        dreamweaver.FloatIslandState.FREE if n else dreamweaver.FloatIslandState.PAID, box, n)
    transitions = iter([(frame, [], 'reward'), (frame, [], ('page', state(1))),
                        (frame, [], 'reward'), (frame, [], ('page', state(0)))])
    session = Session([], [])
    calls = []
    monkeypatch.setattr(dreamweaver, '_business_click', lambda session, x, y, **kw: calls.append((x, y)) or True)
    monkeypatch.setattr(dreamweaver, '_wait_float_island_reward_transition', lambda *a, **kw: next(transitions))
    monkeypatch.setattr(dreamweaver, '_leave_float_island', lambda *a, **kw:
                        dreamweaver.FloatIslandResult(True, kw['free_claimed'], 'completed'))
    result = dreamweaver.continue_float_island(session, current=(frame, [], state(2)), log=lambda _: None)
    assert result.success and result.free_claimed
    assert calls.count(box.center) == 2
    assert len(calls) == 4
