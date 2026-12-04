"""Replay transient HOME label loss and a corrected free exploration count."""
import json
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'agent')]
from qjnn_alliance_commission import OcrItem, Rect
import qjnn_dreamweaver_commission as dream


class Session:
    def __init__(self, rows):
        self.frames = iter(rows)
        self.items = []
        self.frame = np.zeros((1280, 720, 3), np.uint8)
        self.clicks = []
        self.clock = 0

    def capture_frame(self):
        self.items = next(self.frames, [])
        return self.frame

    def recognize_text(self, frame):
        return self.items

    def click(self, x, y):
        self.clicks.append((x, y))
        return True

    def sleep(self, seconds):
        self.clock += seconds

    def monotonic(self):
        return self.clock


def home_rows(partial=False):
    items = [OcrItem('织梦人', Rect(276, 693, 109, 43), .99)]
    if not partial:
        items.append(OcrItem('学会', Rect(349, 728, 66, 38), .99))
    return items


def entry_click(session):
    return dream._business_click(session, 345, 729, confirm=dream.find_p3_entry,
                                 position_tolerance=8, retry_missing=dream._partial_p3_entry)


def test_missing_second_line_recaptures_complete_entry(monkeypatch):
    monkeypatch.setattr(dream, '_home_page', lambda _: 'P3')
    session = Session([home_rows(), home_rows(True), home_rows()])
    assert entry_click(session)
    assert session.clicks == [(345, 729)]


@pytest.mark.parametrize('page', ['P3', 'Unknown'])
def test_persistent_missing_label_or_wrong_page_never_clicks(monkeypatch, page):
    monkeypatch.setattr(dream, '_home_page', lambda _: page)
    session = Session([home_rows(), *[home_rows(True)]*3, home_rows()])
    assert not entry_click(session)
    assert session.clicks == []


def float_rows(count):
    return [OcrItem('浮梦岛', Rect(226, 72, 270, 61), .99),
            OcrItem('探索一次', Rect(132, 1162, 141, 42), .99),
            OcrItem(f'免费领取{count}/2', Rect(123, 1232, 125, 32), .99)]


def test_corrected_free_count_is_confirmed_then_decrements_normally(monkeypatch):
    reward = [OcrItem('恭喜获得', Rect(250, 270, 200, 40), .99)]
    session = Session([float_rows(2), float_rows(2), reward, reward,
                       float_rows(1), float_rows(1), reward, reward])
    frame = session.frame
    state = lambda n: dream.detect_float_island(float_rows(n), frame)
    transitions = iter([(frame, reward, 'reward'), (frame, float_rows(1), ('page', state(1))),
                        (frame, reward, 'reward'), (frame, float_rows(0), ('page', state(0)))])
    monkeypatch.setattr(dream, '_wait_float_island_reward_transition', lambda *a, **kw: next(transitions))
    monkeypatch.setattr(dream, 'is_float_island_reward', lambda items, frame: items == reward)
    monkeypatch.setattr(dream, '_leave_float_island', lambda *a, **kw:
                        dream.FloatIslandResult(True, kw['free_claimed'], 'completed'))
    result = dream.continue_float_island(session, current=(frame, float_rows(1), state(1)))
    assert result.success and result.free_claimed
    assert session.clicks.count((202, 1183)) == 2
    assert len(session.clicks) == 4


@pytest.mark.parametrize('counts', [(2, 0), (2, 1), (0, 0)])
def test_free_count_must_be_positive_and_stable_before_input(counts):
    session = Session([float_rows(n) for n in counts])
    initial = dream.detect_float_island(float_rows(2), session.frame)
    result = dream.continue_float_island(session, current=(session.frame, float_rows(2), initial))
    assert result.reason == 'float_island_free_button_unstable'
    assert session.clicks == []


def test_real_dec4_entry_trace_recovers(monkeypatch):
    path = ROOT/'dist/MaaMiracleNikki/userdata/images/debug/gui/runtime-20261204-133500-86c10a69.log'
    if not path.exists():
        pytest.skip('Private local failure trace absent')
    snapshots = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.startswith(('13:40:06', '13:40:07', '13:40:08')) or '{' not in line:
            continue
        event = json.loads(line[line.index('{'):])
        details = event.get('details', {})
        if event.get('message') == 'Node.Recognition.Succeeded' and details.get('name') == 'QJNN_AgentOcrBase':
            snapshots.append([OcrItem(i['text'], Rect(*i['box']), i['score'])
                              for i in details['reco_details']['detail']['all']])
    assert len(snapshots) == 3
    monkeypatch.setattr(dream, '_home_page', lambda _: 'P3')
    session = Session(snapshots)
    assert entry_click(session)
    assert session.clicks == [(345, 729)]
