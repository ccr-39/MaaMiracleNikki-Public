"""Replay a missing 中 glyph before the alliance map's final click check."""
import json
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'agent')]
import qjnn_alliance_commission as commission
from qjnn_alliance_commission import OcrItem, Rect


def rows(label='进行中', count=5, width=64):
    return [OcrItem('切换章节', Rect(20, 1130, 100, 30), .999),
            OcrItem(f'今日剩余次数：{count}/5', Rect(487, 1208, 194, 26), .999),
            OcrItem(label, Rect(326, 606, width, 26), .999)]


class Session:
    def __init__(self, snapshots):
        self.snapshots = iter(snapshots)
        self.current = []
        self.frame = np.zeros((1280, 720, 3), np.uint8)
        self.clicks = []
        self.clock = 0
        self.reads = 0

    def capture_frame(self):
        self.current = next(self.snapshots, [])
        self.reads += 1
        return self.frame

    def recognize_text(self, frame):
        return self.current

    def monotonic(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += seconds

    def click(self, x, y):
        self.clicks.append((x, y))
        return True


def test_partial_final_label_recaptures_and_uses_restored_box():
    session = Session([rows(), rows(), rows(), rows('进行', width=47), rows(width=61)])
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == [(356, 692)]
    # Stop at the intentionally absent detail page, after the map tap succeeds.
    assert result.reason == 'complete_button_not_found'


@pytest.mark.parametrize('bad', ['partial', 'changed_count', 'detail', 'moved_target', 'unknown'])
def test_ambiguous_or_changed_map_never_submits_click(bad):
    partial = rows('进行', width=47)
    if bad == 'partial':
        tail = [partial] * 5 + [rows()]
    elif bad == 'changed_count':
        tail = [partial, rows(count=4), rows()]
    elif bad == 'detail':
        tail = [partial, rows() + [OcrItem('完成5次', Rect(440, 900, 100, 30), .999)], rows()]
    elif bad == 'moved_target':
        moved = rows()
        moved[-1] = OcrItem('进行中', Rect(400, 606, 64, 26), .999)
        tail = [partial, moved, rows()]
    else:
        tail = [partial, [], rows()]
    session = Session([rows(), rows(), rows(), *tail])
    result = commission.run_alliance_commission_map(session)
    assert not result.success
    assert result.reason == 'active_stage_changed'
    assert session.clicks == []
    assert session.reads <= 6


def test_short_text_is_not_itself_a_valid_target():
    assert commission.find_in_progress_box(rows('进行'), Session([]).frame) is None


def test_animated_label_height_recovers_before_final_click():
    normal = rows()
    animated = rows()
    animated[-1] = OcrItem('进行中', Rect(316, 588, 79, 56), .999)
    session = Session([normal, normal, normal, animated, normal])
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == [(358, 692)]
    assert result.reason == 'complete_button_not_found'


def test_persistently_displaced_label_never_authorizes_click():
    normal = rows()
    animated = rows()
    animated[-1] = OcrItem('进行中', Rect(316, 588, 79, 56), .999)
    session = Session([normal, normal, normal] + [animated]*5 + [normal])
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == []
    assert result.reason == 'active_stage_changed'


def test_count_change_during_animation_retry_stops_without_input():
    normal = rows()
    animated = rows()
    animated[-1] = OcrItem('进行中', Rect(316, 588, 79, 56), .999)
    session = Session([normal, normal, normal, animated, rows(count=4), normal])
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == []
    assert result.reason == 'active_stage_changed'


def test_dec4_failed_trace_recovers_from_expanding_label():
    path = ROOT / 'dist/MaaMiracleNikki/userdata/images/debug/gui/runtime-20261204-115615-818e9151.log'
    if not path.exists():
        pytest.skip('Private local runtime trace absent')
    snapshots = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.startswith(('11:57:17', '11:57:19', '11:57:20', '11:57:21')) or '{' not in line:
            continue
        event = json.loads(line[line.index('{'):])
        details = event.get('details', {})
        if (event.get('message') != 'Node.Recognition.Succeeded'
                or details.get('name') != 'QJNN_AgentOcrBase'):
            continue
        snapshots.append([OcrItem(i['text'], Rect(*i['box']), i['score'])
                          for i in details['reco_details']['detail']['all']])
    assert len(snapshots) == 5
    session = Session(snapshots)
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == [(357, 641)]
    assert result.reason == 'complete_button_not_found'


def test_slow_map_entry_waits_for_count_without_repeating_entry_click():
    session = Session([[]] * 6 + [rows()] * 6)
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == [(358, 692)]
    assert result.reason == 'complete_button_not_found'
    assert session.clock >= 3


def test_map_entry_timeout_stops_without_input():
    session = Session([])
    result = commission.run_alliance_commission_map(session)
    assert result.reason == 'remaining_not_found'
    assert session.clicks == []
    assert 15 <= session.clock <= 16


def test_full_label_width_jitter_keeps_node_click_inside_safety_radius():
    stable = rows(width=62)
    stable[-1] = OcrItem('进行中', Rect(328, 606, 62, 26), .999)
    contracted = rows(width=53)
    session = Session([stable, stable, contracted, rows()])
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == [(358, 692)]
    assert result.reason == 'complete_button_not_found'


@pytest.mark.parametrize('offset', [-9, 9])
def test_node_motion_beyond_jitter_allowance_never_clicks(offset):
    moved = rows()
    moved[-1] = OcrItem('进行中', Rect(326 + offset, 606, 64, 26), .999)
    session = Session([rows(), rows(), moved, rows()])
    result = commission.run_alliance_commission_map(session)
    assert result.reason == 'active_stage_changed'
    assert session.clicks == []


def test_nov17_failed_run_label_contraction_recovers():
    path = ROOT / 'dist/MaaMiracleNikki/userdata/images/debug/gui/runtime-20261117-180902-cfe16df9.log'
    if not path.exists():
        pytest.skip('Private local runtime trace absent')
    snapshots = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.startswith('18:11:0') or '{' not in line:
            continue
        event = json.loads(line[line.index('{'):])
        details = event.get('details', {})
        if (event.get('message') != 'Node.Recognition.Succeeded'
                or details.get('name') != 'QJNN_AgentOcrBase'):
            continue
        items = [OcrItem(i['text'], Rect(*i['box']), i['score'])
                 for i in details['reco_details']['detail']['all']]
        if commission.detect_commission_map(items, Session([]).frame) == 5:
            snapshots.append(items)
            if len(snapshots) == 4:
                break
    assert len(snapshots) == 4
    assert commission.find_in_progress_box(snapshots[2], Session([]).frame).width == 53
    session = Session(snapshots)
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == [(358, 692)]
    assert result.reason == 'complete_button_not_found'


def test_real_failed_run_ocr_trace_recovers_before_first_click():
    path = ROOT / 'dist/MaaMiracleNikki/userdata/images/debug/gui/runtime-20261115-230042-2743f8dd.log'
    if not path.exists():
        pytest.skip('Private local runtime trace absent')
    frame = Session([]).frame
    snapshots = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.startswith('23:02:0') or '{' not in line:
            continue
        event = json.loads(line[line.index('{'):])
        if event.get('message') != 'Node.Recognition.Succeeded':
            continue
        details = event.get('details', {})
        if details.get('name') != 'QJNN_AgentOcrBase':
            continue
        items = [OcrItem(i['text'], Rect(*i['box']), i['score'])
                 for i in details['reco_details']['detail']['all']]
        if commission.detect_commission_map(items, frame) == 5:
            snapshots.append(items)
    assert len(snapshots) == 5
    assert commission.find_in_progress_box(snapshots[3], frame) is None
    session = Session(snapshots)
    result = commission.run_alliance_commission_map(session)
    assert session.clicks == [(356, 692)]
    assert result.reason == 'complete_button_not_found'
