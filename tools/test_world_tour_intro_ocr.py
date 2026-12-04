"""Dim welcome overlays may lose the last glyph of the acceleration label."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_world_tour as tour
from qjnn_alliance_commission import OcrItem, Rect


def welcome(width=720, label='加速游'):
    frame = np.zeros((round(width * 1600 / 900), width, 3), np.uint8)
    # Exact OCR text, scores and boxes from the 2026-11-28 failure.
    values = [('欢迎来到情笺碑', (113, 642, 217, 28), .998876),
              ('偶遇事件', (206, 149, 81, 24), .999902),
              (label, (585, 146, 37, 14), .981326)]
    items = [OcrItem(text, tour.scaled_rect(tuple(v * 900 / 720 for v in box), frame), score)
             for text, box, score in values]
    return frame, items


@pytest.mark.parametrize('width', [720, 900])
@pytest.mark.parametrize('label', ['加速游', '加速游览'])
def test_dim_welcome_recognized(width, label):
    frame, items = welcome(width, label)
    assert tour.detect_world_tour_state(items, frame).state is tour.WorldTourState.INTRO_PROMPT


@pytest.mark.parametrize('change', ['no_welcome', 'no_event', 'wrong_position', 'low_score', 'unknown_label'])
def test_partial_label_requires_welcome_context(monkeypatch, change):
    monkeypatch.setattr(tour, 'detect_home_page', lambda _: NS(page='Unknown'))
    frame, items = welcome()
    if change == 'no_welcome':
        items = items[1:]
    elif change == 'no_event':
        items.pop(1)
    else:
        last = items[-1]
        items[-1] = OcrItem('加速' if change == 'unknown_label' else last.text,
                            Rect(200, 600, 40, 20) if change == 'wrong_position' else last.box,
                            .59 if change == 'low_score' else last.score)
    assert tour.detect_world_tour_state(items, frame) is None


def test_partial_label_does_not_authorize_active_tour(monkeypatch):
    monkeypatch.setattr(tour, 'detect_home_page', lambda _: NS(page='Unknown'))
    frame, items = welcome()
    items = items[1:] + [OcrItem('游览剩余时间00:59:45', Rect(356, 142, 213, 23), .99)]
    assert tour.detect_world_tour_state(items, frame) is None


def test_welcome_advances_to_active_tour_and_returns_home(monkeypatch):
    intro, intro_items = welcome()
    spot, city, home = [np.full_like(intro, i) for i in range(1, 4)]
    spot_items = intro_items[1:2] + [
        OcrItem('加速游览', Rect(577, 141, 66, 24), .99),
        OcrItem('游览剩余时间00:59:45', Rect(356, 142, 213, 23), .99)]
    city_items = [OcrItem(text, tour.scaled_rect(box, city), .99) for text, box in [
        ('城市导览', (300, 410, 200, 50)), ('当前位置', (450, 1140, 160, 40)),
        ('正在景点情笺碑游览中', (460, 1190, 350, 40)),
        ('游览剩余时间00:59:45', (460, 1270, 350, 30))]]

    class Session:
        index = 0
        now = 0.
        def __init__(self): self.clicks = []
        def capture_frame(self): return [intro, spot, city, home][self.index]
        def recognize_text(self, frame): return [intro_items, spot_items, city_items, []][self.index]
        def monotonic(self): return self.now
        def sleep(self, seconds): self.now += seconds
        def click(self, *point):
            self.clicks.append(point)
            self.index += 1
            return True

    monkeypatch.setattr(tour, 'detect_home_page', lambda image:
                        NS(page='P1' if image is home else 'Unknown'))
    monkeypatch.setattr(tour, 'detect_common_safe_popup', lambda *a:
                        NS(kind=tour.CommonPopupKind.NONE, matched=False))
    session = Session()
    result = tour.run_world_tour(session, capture=lambda *a: None, log=lambda _: None,
                                 loading_classifier=lambda *a: False)
    assert result.success and result.reason == 'completed'
    assert session.clicks == [tour.scaled_rect(tour.OVERLAY_OUTSIDE_SAFE_RECT, intro).center,
                              tour.scaled_rect(tour.BACK_SAFE_RECT, spot).center,
                              tour.scaled_rect(tour.BACK_SAFE_RECT, city).center]
