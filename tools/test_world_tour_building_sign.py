"""The cropped building sign must not interrupt an already-running tour."""
import json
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


def scene(width=720, label='NIIK', box=(606, 296, 108, 58), score=.643584, photo=True):
    frame = np.zeros((round(width * 1600 / 900), width, 3), np.uint8)
    def item(text, box, confidence=.999):
        return OcrItem(text, tour.scaled_rect(tuple(v * 900 / 720 for v in box), frame), confidence)
    items = [item('偶遇事件', (203, 146, 86, 28)),
             item('游览剩余时间：05:59:42', (356, 142, 210, 23)),
             item('加速游览', (578, 141, 65, 24)), item(label, box, score)]
    if photo:
        items += [item('留', (63, 1117, 27, 24)), item('影', (90, 1118, 27, 22))]
    return frame, items


@pytest.mark.parametrize('width', [720, 900])
@pytest.mark.parametrize('label', ['NIK', 'NIIK'])
def test_observed_cropped_building_label_is_scenery(width, label):
    frame, items = scene(width, label)
    state = tour.detect_world_tour_state(items, frame)
    assert state is not None and state.state is tour.WorldTourState.SPOT_ACTIVE


@pytest.mark.parametrize('kwargs', [
    {'label': '点击继续'}, {'label': '消耗钻石'}, {'label': 'OTHER'},
    {'box': (300, 500, 108, 58)}, {'score': .99}, {'photo': False},
])
def test_unknown_instruction_or_unconfirmed_sign_still_blocks(monkeypatch, kwargs):
    monkeypatch.setattr(tour, 'detect_home_page', lambda _: NS(page='Unknown'))
    frame, items = scene(**kwargs)
    assert tour.detect_world_tour_state(items, frame) is None


def test_real_failure_trace_exits_spot_then_city_and_returns_home(monkeypatch):
    debug = ROOT / 'dist/MaaMiracleNikki/userdata/images/debug'
    path = debug / 'gui/runtime-20261115-231744-76c05f02.log'
    sample = debug / 'pipeline/world_tour/QJNN_WorldTour_target_unstable_before_click_001.png'
    if not path.exists() or not sample.exists():
        pytest.skip('Private local failure trace or screenshot absent')
    frame = cv2.imdecode(np.fromfile(sample, np.uint8), cv2.IMREAD_COLOR)
    observations = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if line[:8] not in {'23:39:14', '23:39:15', '23:39:17', '23:39:18', '23:39:19'} or '{' not in line:
            continue
        event = json.loads(line[line.index('{'):])
        details = event.get('details', {})
        if event.get('message') == 'Node.Recognition.Succeeded' and details.get('name') == 'QJNN_AgentOcrBase':
            observations.append([OcrItem(i['text'], Rect(*i['box']), i['score'])
                                 for i in details['reco_details']['detail']['all']])
    assert len(observations) == 5
    assert any(i.text == 'NIIK' and i.score >= .6 for items in observations for i in items)
    for items in observations:
        state = tour.detect_world_tour_state(items, frame)
        assert state is not None and state.state is tour.WorldTourState.SPOT_ACTIVE

    city = np.ones_like(frame)
    home = np.full_like(frame, 2)
    city_items = [OcrItem(text, tour.scaled_rect(box, city), .99) for text, box in [
        ('城市导览', (300, 400, 200, 50)), ('当前位置', (350, 1120, 120, 40)),
        ('游览剩余时间05:59:40', (350, 1180, 350, 40)),
        ('正在景点天使之翼游览中', (350, 1240, 450, 40)),
    ]]
    class Session:
        now = 0.
        stage = 0
        reads = 0
        def __init__(self): self.clicks = []
        def capture_frame(self):
            if self.stage == 0: self.reads += 1
            return [frame, city, home][self.stage]
        def recognize_text(self, image):
            return (observations[min(self.reads - 1, len(observations) - 1)] if self.stage == 0
                    else city_items if self.stage == 1 else [])
        def monotonic(self): return self.now
        def sleep(self, seconds): self.now += seconds
        def click(self, *point):
            self.clicks.append(point)
            self.stage += 1
            return True
    monkeypatch.setattr(tour, 'detect_home_page', lambda image: NS(page='P1' if image is home else 'Unknown'))
    session = Session()
    result = tour.run_world_tour(session, capture=lambda *a: None, loading_classifier=lambda *a: False)
    assert result.success and result.reason == 'completed'
    assert session.clicks == [tour.scaled_rect(tour.BACK_SAFE_RECT, frame).center] * 2
