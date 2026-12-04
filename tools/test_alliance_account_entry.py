"""Alliance caption hitboxes and extra existing attempts vary by account."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
from qjnn_alliance_commission import (
    OcrItem, Rect, alliance_commission_icon_target, find_alliance_home,
    parse_remaining_count,
    find_complete_box, detail_popup_visible,
    find_bulk_complete_button,
)
from qjnn_common_popup import CommonPopupGuard, CommonPopupKind, detect_common_safe_popup
from qjnn_common_popup_capture import CommonPopupCaptureManager


@pytest.mark.parametrize('scale', [1., 1.25])
def test_commission_target_is_inside_icon_above_caption_and_battle(scale):
    frame = np.zeros((round(1280*scale), round(720*scale), 3), np.uint8)
    def item(text, box):
        return OcrItem(text, Rect(*(round(v*scale) for v in box)), .99)
    items = [item('搭配师联盟', (248, 30, 221, 47)),
             item('委托', (321, 840, 73, 29)),
             item('搭配战', (317, 1109, 84, 33))]
    target, _ = alliance_commission_icon_target(items, frame)
    assert round(340*scale) <= target.center[0] <= round(380*scale)
    assert round(730*scale) <= target.center[1] <= round(775*scale)
    assert target.bottom < items[1].box.y
    assert target.bottom < items[2].box.y


def test_announcement_mentioning_commission_is_not_an_entry():
    frame = np.zeros((1280, 720, 3), np.uint8)
    items = [OcrItem('搭配师联盟', Rect(248, 30, 221, 47), .99),
             OcrItem('请完成委托', Rect(320, 840, 130, 29), .99)]
    assert find_alliance_home(items, frame) is None


@pytest.mark.parametrize('count', [0, 1, 5, 10])
def test_existing_extra_attempts_are_recognized(count):
    frame = np.zeros((1600, 900, 3), np.uint8)
    items = [OcrItem(f'今日剩余次数：{count}/5', Rect(600, 1500, 290, 35), .99)]
    assert parse_remaining_count(items, frame) == count


@pytest.mark.parametrize('label', ['今日剩余次数：10/', '今日剩余次数：10/10'])
def test_plus_button_can_cover_the_attempt_denominator(label):
    frame = np.zeros((1280, 720, 3), np.uint8)
    assert parse_remaining_count([OcrItem(label, Rect(485, 1200, 200, 35), .99)], frame) == 10


def test_ten_attempt_account_has_a_complete_ten_button():
    frame = np.zeros((1600, 900, 3), np.uint8)
    item = OcrItem('完成10次', Rect(305, 1140, 140, 40), .99)
    assert find_complete_box([item], frame, 10) == item.box
    assert detail_popup_visible([item])


@pytest.mark.parametrize('count', [2, 5, 10, 15])
def test_selects_second_button_by_visible_label(count):
    frame = np.zeros((1600, 900, 3), np.uint8)
    first = OcrItem('完成1次', Rect(130, 1140, 140, 40), .99)
    second = OcrItem(f'完成{count}次', Rect(305, 1140, 140, 40), .99)
    # Neither OCR order nor the remaining-count label selects the button.
    items = [second, OcrItem('今日剩余次数：3/10', Rect(600, 1500, 290, 35), .99), first]
    assert find_bulk_complete_button(items, frame) == (second.box, count)


def test_last_single_completion_button_and_disabled_visual():
    frame = np.zeros((1600, 900, 3), np.uint8)
    first = OcrItem('完成1次', Rect(130, 1140, 140, 40), .99)
    remaining = OcrItem('今日剩余次数：1/10', Rect(600, 1500, 290, 35), .99)
    assert find_bulk_complete_button([first, remaining], frame) == (first.box, 1)


def test_rejects_completion_text_outside_button_row():
    frame = np.zeros((1600, 900, 3), np.uint8)
    items = [OcrItem('完成1次', Rect(130, 1140, 140, 40), .99),
             OcrItem('完成10次', Rect(305, 900, 140, 40), .99)]
    assert find_bulk_complete_button(items, frame) is None


def test_first_account_confirm_uses_visible_button_and_registered_capture(tmp_path):
    frame = np.zeros((1280, 720, 3), np.uint8)
    items = [OcrItem('联盟新功能说明', Rect(140, 350, 300, 30), .99),
             OcrItem('确 定', Rect(310, 760, 100, 35), .99)]
    found = detect_common_safe_popup(frame, items)
    assert found.kind is CommonPopupKind.NOTICE_CONFIRM
    clicks = []
    guard = CommonPopupGuard(capture=CommonPopupCaptureManager(tmp_path).capture_once)
    assert guard.inspect_and_handle(frame, items, lambda *p: clicks.append(p))
    assert clicks == [(360, 777)]
    assert len(list(tmp_path.glob('*.png'))) == 2


def test_bulk_completion_repeats_until_all_attempts_are_used(monkeypatch):
    import qjnn_alliance_commission as commission
    class Session:
        remaining = 12
        phase = 'map'
        clicks = []
        def capture_frame(self):
            return np.zeros((1600, 900, 3), np.uint8)
        def recognize_text(self, frame):
            values = [OcrItem(f'今日剩余次数：{self.remaining}/20', Rect(600, 1500, 290, 35), .99)]
            if self.phase == 'map':
                return values + [OcrItem('切换章节', Rect(10, 1380, 150, 35), .99),
                                 OcrItem('进行中', Rect(400, 600, 100, 30), .99)]
            return values + [OcrItem('完成1次', Rect(130, 1140, 140, 40), .99),
                             OcrItem('完成2次', Rect(305, 1140, 140, 40), .99)]
        def click(self, x, y):
            if self.phase == 'detail':
                self.clicks.append((x, y))
            else:
                self.phase = 'detail'
        def sleep(self, seconds): pass
    session = Session()
    def poll(session, selector, **kwargs):
        frame = session.capture_frame()
        items = session.recognize_text(frame)
        result = selector(items, frame)
        return (frame, items, result) if result is not None else None
    def settlement(session, **kwargs):
        assert kwargs['available_count'] == 2
        session.remaining -= 2
        session.phase = 'map'
        return 'map'
    monkeypatch.setattr(commission, '_poll_snapshot', poll)
    monkeypatch.setattr(commission, 'search_active_commission', lambda session, state, *a, **kw: (state, 'found'))
    monkeypatch.setattr(commission, 'run_alliance_commission_settlement_flow', settlement)
    monkeypatch.setattr(commission, 'exit_commission_map', lambda *a, **kw: True)
    result = commission.run_alliance_commission_map(session, log=lambda _: None)
    assert result.success and result.remaining_count == 0
    assert len(session.clicks) == 6
    assert set(session.clicks) == {(375, 1160)}
