"""The pavilion plaque is scenery only with matching tour controls/title."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_world_tour as tour
from qjnn_alliance_commission import OcrItem, Rect


def scene(width=720):
    frame = np.zeros((round(width * 1600 / 900), width, 3), np.uint8)
    # Recorded on the emulator after dismissing the event reward.
    values = [('留', (64, 1117, 24, 24)), ('影', (93, 1120, 22, 18)),
              ('偶遇事件', (206, 149, 82, 24)),
              ('情笺碑', (297, 556, 72, 37)),
              ('游览剩余时间：08:37:45', (357, 145, 209, 19)),
              ('情笺碑', (382, 96, 70, 28)),
              ('加速游览', (579, 144, 62, 20))]
    items = [OcrItem(text, tour.scaled_rect(tuple(v * 900 / 720 for v in box), frame), .99)
             for text, box in values]
    return frame, items


@pytest.mark.parametrize('width', [720, 900])
def test_pavilion_plaque_allows_active_tour(width):
    frame, items = scene(width)
    assert tour.detect_world_tour_state(items, frame).state is tour.WorldTourState.SPOT_ACTIVE


@pytest.mark.parametrize('change', ['no_photo', 'no_title', 'wrong_title', 'wrong_plaque', 'moved_plaque', 'prompt'])
def test_pavilion_plaque_requires_observed_context(monkeypatch, change):
    monkeypatch.setattr(tour, 'detect_home_page', lambda _: NS(page='Unknown'))
    frame, items = scene()
    if change == 'no_photo':
        items = items[2:]
    elif change == 'no_title':
        items.pop(5)
    elif change in {'wrong_title', 'wrong_plaque'}:
        index = 5 if change == 'wrong_title' else 3
        items[index] = OcrItem('其他景点', items[index].box, .99)
    elif change == 'moved_plaque':
        items[3] = OcrItem('情笺碑', Rect(210, 700, 90, 40), .99)
    else:
        items.append(OcrItem('是否花费钻石', Rect(250, 700, 200, 35), .99))
    assert tour.detect_world_tour_state(items, frame) is None
