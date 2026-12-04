"""Resort clothing OCR must not hide an otherwise confirmed active tour."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_world_tour as tour
from qjnn_alliance_commission import OcrItem, Rect


def scene(width=720, *, print_text='DEER', print_box=(484, 648, 42, 26), photo=True):
    frame = np.zeros((round(width * 1600 / 900), width, 3), np.uint8)
    def item(text, box, score=.999):
        reference = tuple(v * 900 / 720 for v in box)
        return OcrItem(text, tour.scaled_rect(reference, frame), score)
    items = [item('偶遇事件', (203, 146, 86, 28)),
             item('游览剩余时间：00:59:45', (356, 142, 213, 23)),
             item('加速游览', (577, 141, 66, 24)),
             item(print_text, print_box, .891640)]
    if photo:
        items.append(item('留影', (62, 1114, 58, 30)))
    return frame, items


@pytest.mark.parametrize('width', [720, 900])
def test_resort_shirt_print_allows_active_tour(width):
    frame, items = scene(width)
    assert tour.detect_world_tour_state(items, frame).state is tour.WorldTourState.SPOT_ACTIVE


@pytest.mark.parametrize('kwargs', [
    {'print_text': 'UNKNOWN'}, {'print_text': '点击继续'},
    {'print_box': (300, 400, 42, 26)}, {'photo': False},
])
def test_unrecognized_text_or_missing_photo_still_stops(monkeypatch, kwargs):
    monkeypatch.setattr(tour, 'detect_home_page', lambda _: NS(page='Unknown'))
    frame, items = scene(**kwargs)
    assert tour.detect_world_tour_state(items, frame) is None


def test_other_prompt_still_blocks_even_with_known_shirt_print():
    frame, items = scene(900)
    items.append(OcrItem('是否花费钻石', Rect(300, 650, 200, 40), .99))
    assert tour.detect_world_tour_state(items, frame) is None


def test_resort_returns_through_active_city_to_home(monkeypatch):
    frame, items = scene(900)
    city = np.ones_like(frame)
    home = np.full_like(frame, 2)
    city_items = [OcrItem(text, box, .99) for text, box in [
        ('城市导览', Rect(300, 400, 200, 50)),
        ('当前位置', Rect(350, 1120, 120, 40)),
        ('游览剩余时间00:59:45', Rect(350, 1180, 350, 40)),
        ('正在景点克里托度假村游览中', Rect(350, 1240, 450, 40)),
    ]]
    class Session:
        now = 0.
        index = 0
        clicks = []
        def capture_frame(self): return [frame, city, home][self.index]
        def recognize_text(self, image): return [items, city_items, []][self.index]
        def monotonic(self): return self.now
        def sleep(self, seconds): self.now += seconds
        def click(self, *point):
            self.clicks.append(point)
            self.index += 1
            return True
    session = Session()
    monkeypatch.setattr(tour, 'detect_home_page', lambda image:
        NS(page='P1' if image is home else 'Unknown'))
    monkeypatch.setattr(tour, 'detect_common_safe_popup', lambda *a:
        NS(kind=tour.CommonPopupKind.NONE, matched=False))
    result = tour.run_world_tour(session, capture=lambda *a: None, log=lambda _: None,
                                 loading_classifier=lambda *a: False)
    assert result.success and result.reason == 'completed'
    assert session.clicks == [tour.scaled_rect(tour.BACK_SAFE_RECT, frame).center] * 2
