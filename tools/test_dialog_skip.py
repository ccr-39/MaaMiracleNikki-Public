"""Dialogue auto-play is clicked once and observed without toggling it off."""
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
from qjnn_alliance_commission import OcrItem, Rect
import qjnn_common_popup as popup
from qjnn_common_popup_capture import CommonPopupCaptureManager


@pytest.mark.parametrize('width,height', [(720, 1280), (900, 1600)])
def test_auto_play_clicked_once_and_original_flow_resumes(width, height, tmp_path):
    frame = np.zeros((height, width, 3), np.uint8)
    box = Rect(width - 110, 55, 80, 35)
    items = [OcrItem('自动播放', box, .99)]
    frames = [0]
    clicks = []
    clock = [0.]
    def recognize(_):
        frames[0] += 1
        return items if frames[0] < 8 else []
    session = SimpleNamespace(
        capture_frame=lambda: frame.copy(),
        recognize_text=recognize,
        click=lambda *p: clicks.append(p), monotonic=lambda: clock[0],
        sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    guard = popup.CommonPopupGuard(
        capture=CommonPopupCaptureManager(tmp_path).capture_once, log=lambda _: None)
    handled, _ = guard.dismiss_and_wait(session, frame, items)
    assert handled
    assert clicks == [box.center]
    assert len(list(tmp_path.glob('*.png'))) == 2


@pytest.mark.parametrize('text,score', [('跳过', .99), ('自动播放', .5), ('确定', .99)])
def test_skip_and_uncertain_labels_are_not_clicked(text, score):
    frame = np.zeros((1280, 720, 3), np.uint8)
    found = popup.detect_common_safe_popup(frame, [OcrItem(text, Rect(600, 55, 80, 35), score)])
    assert found.kind is not popup.CommonPopupKind.DIALOG_AUTO_PLAY


def test_already_active_auto_play_is_not_toggled_off():
    frame = np.zeros((1280, 720, 3), np.uint8)
    items = [OcrItem('自动播放Ⅱ', Rect(600, 55, 80, 35), .99)]
    clicks = []
    guard = popup.CommonPopupGuard(log=lambda _: None)
    assert guard.inspect_and_handle(frame, items, lambda *p: clicks.append(p))
    assert clicks == []


def test_stalled_dialogue_never_repeatedly_toggles_auto_play():
    frame = np.zeros((1280, 720, 3), np.uint8)
    items = [OcrItem('自动播放', Rect(600, 55, 80, 35), .99)]
    clicks, clock = [], [0.]
    session = SimpleNamespace(
        capture_frame=lambda: frame.copy(), recognize_text=lambda _: items,
        click=lambda *p: clicks.append(p), monotonic=lambda: clock[0],
        sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    guard = popup.CommonPopupGuard(log=lambda _: None)
    with pytest.raises(popup.CommonPopupDisappearTimeout):
        guard.dismiss_and_wait(session, frame, items)
    assert len(clicks) == 1
