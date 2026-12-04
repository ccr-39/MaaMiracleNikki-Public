"""An active inn tour must survive the small numeric roof-sign OCR."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'agent')]
import qjnn_world_tour as tour
from qjnn_alliance_commission import OcrItem, Rect


def scene(width=720, label='27', box=(92, 324, 19, 21), photo=True):
    frame = np.zeros((round(width*1600/900), width, 3), np.uint8)
    def item(text, region):
        return OcrItem(text, tour.scaled_rect(tuple(v*900/720 for v in region), frame), .99)
    items = [item('偶遇事件', (203, 148, 86, 28)),
             item('游览剩余时间：00:59:49', (357, 145, 209, 19)),
             item('加速游览', (578, 141, 65, 24)), item(label, box)]
    if photo:
        items += [item('留', (64, 1117, 26, 24)), item('影', (90, 1118, 26, 22))]
    return frame, items


@pytest.mark.parametrize('width', [720, 900])
@pytest.mark.parametrize('label', ['7', '27', '217'])
def test_small_numeric_roof_sign_allows_confirmed_active_tour(width, label):
    frame, items = scene(width, label)
    assert tour.detect_world_tour_state(items, frame).state is tour.WorldTourState.SPOT_ACTIVE


@pytest.mark.parametrize('kwargs', [
    {'label': '点击继续'}, {'label': '消耗27钻石'}, {'label': '2700'},
    {'box': (300, 500, 19, 21)}, {'box': (92, 300, 70, 60)}, {'photo': False},
])
def test_unrelated_prompt_or_unconfirmed_numeric_sign_still_stops(monkeypatch, kwargs):
    monkeypatch.setattr(tour, 'detect_home_page', lambda _: NS(page='Unknown'))
    frame, items = scene(**kwargs)
    assert tour.detect_world_tour_state(items, frame) is None


def test_real_failure_frame_recognizes_inn_as_active_tour():
    from maa.library import Library
    from maa.pipeline import JOCR, JRecognitionType
    from maa.resource import Resource
    from maa.tasker import Tasker

    path = ROOT / 'dist/MaaMiracleNikki/userdata/images/debug/pipeline/world_tour/QJNN_WorldTour_state_unconfirmed_001.png'
    if not path.is_file():
        pytest.skip('Local failure screenshot absent')
    frame = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    resource = Resource()
    assert resource.post_ocr_model(ROOT / 'assets/resource/model/ocr').wait().succeeded
    tasker = Tasker()
    assert Library.framework().MaaTaskerBindResource(tasker._handle, resource._handle)
    result = tasker.post_recognition(JRecognitionType.OCR, JOCR(threshold=.3), frame).get(wait=True)
    items = [OcrItem(i.text, Rect(*list(i.box)), i.score) for i in result.nodes[0].recognition.all_results]
    assert any(i.text == '27' for i in items)
    assert tour.detect_world_tour_state(items, frame).state is tour.WorldTourState.SPOT_ACTIVE


def test_inn_returns_through_city_to_home(monkeypatch):
    frame, items = scene(900)
    city, home = np.ones_like(frame), np.full_like(frame, 2)
    city_items = [OcrItem(text, Rect(*box), .99) for text, box in [
        ('城市导览', (300, 400, 200, 50)), ('当前位置', (350, 1120, 120, 40)),
        ('游览剩余时间00:59:49', (350, 1180, 350, 40)),
        ('正在景点耶利旅舍游览中', (350, 1240, 450, 40)),
    ]]
    class Session:
        now = 0.
        stage = 0
        def __init__(self): self.clicks = []
        def capture_frame(self): return [frame, city, home][self.stage]
        def recognize_text(self, image): return [items, city_items, []][self.stage]
        def monotonic(self): return self.now
        def sleep(self, seconds): self.now += seconds
        def click(self, *point):
            self.clicks.append(point)
            self.stage += 1
            return True
    monkeypatch.setattr(tour, 'detect_home_page', lambda image: NS(page='P1' if image is home else 'Unknown'))
    monkeypatch.setattr(tour, 'detect_common_safe_popup', lambda *a: NS(kind=tour.CommonPopupKind.NONE, matched=False))
    session = Session()
    result = tour.run_world_tour(session, loading_classifier=lambda *a: False)
    assert result.success and result.reason == 'completed'
    assert session.clicks == [tour.scaled_rect(tour.BACK_SAFE_RECT, frame).center]*2
