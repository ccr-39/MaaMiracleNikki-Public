"""Missed loading frames must not lose a real room hop or invent one."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_home_random_visit as visit
from qjnn_common_popup import GlobalTransientResult
from qjnn_touch import deliberate_tap


def _observe_rooms(monkeypatch, snapshots, source_items=(), loading=False):
    frame = np.full((1280, 720, 3), 240, np.uint8)
    clock = [0.0]
    reads = [0]
    current = [None]
    def capture():
        current[0] = snapshots[min(reads[0], len(snapshots)-1)]
        reads[0] += 1
        return frame
    session = NS(capture_frame=capture, recognize_text=lambda _: current[0],
                 monotonic=lambda: clock[0], sleep=lambda t: clock.__setitem__(0, clock[0]+t))
    monkeypatch.setattr(visit, 'detect_random_visit_state', lambda items, frame, **kw:
        visit.RandomVisitSnapshot(visit.RandomVisitState.VISITING_ROOM, frame, items))
    monkeypatch.setattr(visit, 'home_random_visit_loading_probe', lambda _: visit.LoadingProbe(0, None))
    monkeypatch.setattr(visit, 'handle_transient_if_present', lambda session, frame, items, **kw:
        (GlobalTransientResult.NOT_TRANSIENT, frame, items))
    result, reason = visit._wait_for_effective_visit(session,
        source_state=visit.RandomVisitState.VISITING_ROOM, source_frame=frame,
        source_items=source_items, loading_classifier=lambda items, frame: loading and reads[0] == 1,
        capture=None, log=lambda _: None, detector_kwargs={})
    return result, reason, reads[0]


def _name(text):
    return [visit.OcrItem(text, visit.Rect(299, 50, 107, 24), .999)]


def test_similar_empty_rooms_need_stable_changed_name(monkeypatch):
    result, reason, reads = _observe_rooms(monkeypatch, [_name('新房间')], _name('旧房间'))
    assert result is not None and reason == 'completed'
    assert reads >= 6


def test_unchanged_name_and_interior_cannot_confirm_visit(monkeypatch):
    result, reason, _ = _observe_rooms(monkeypatch, [_name('原房间')], _name('原房间'))
    assert result is None and reason == 'click_no_transition'


def test_one_frame_name_change_cannot_confirm_visit(monkeypatch):
    result, reason, _ = _observe_rooms(monkeypatch,
        [_name('误识别'), _name('原房间')], _name('原房间'))
    assert result is None and reason == 'click_no_transition'


def test_nov17_late_room_name_change_restarts_settling(monkeypatch):
    import json
    path = Path(__file__).resolve().parents[1] / 'dist/MaaMiracleNikki/userdata/images/debug/gui/runtime-20261117-182028-145f625f.log'
    if not path.exists():
        pytest.skip('Private local runtime trace absent')
    snapshots = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if '[HomeRandomVisit] effective visit confirmed: 4/5' in line:
            break
        if '{' not in line:
            continue
        event = json.loads(line[line.index('{'):])
        d = event.get('details', {})
        if event.get('message') == 'Node.Recognition.Succeeded' and d.get('name') == 'QJNN_AgentOcrBase':
            snapshots.append([visit.OcrItem(i['text'], visit.Rect(*i['box']), i['score'])
                              for i in d['reco_details']['detail']['all']])
    frame = np.zeros((1280, 720, 3), np.uint8)
    assert visit._visited_room_name(snapshots[-1], frame) != visit._visited_room_name(snapshots[-2], frame)
    result, reason, reads = _observe_rooms(monkeypatch,
        [snapshots[-3], snapshots[-3], snapshots[-2], snapshots[-1]], loading=True)
    assert reason == 'completed'
    assert reads >= 7
    assert result.items == snapshots[-1]


@pytest.mark.parametrize('changed, expected', [(True, 'completed'), (False, 'click_no_transition')])
def test_fast_hop_requires_changed_room_and_settling(monkeypatch, changed, expected):
    source = np.full((1280, 720, 3), 40, np.uint8)
    destination = source.copy()
    if changed:
        destination[320:1088, 130:590] = 180
    clock = [0.0]
    frames = [source, destination]
    def capture():
        return frames.pop(0) if frames else destination
    session = NS(capture_frame=capture, recognize_text=lambda _: [],
                 monotonic=lambda: clock[0], sleep=lambda t: clock.__setitem__(0, clock[0]+t))
    monkeypatch.setattr(visit, 'detect_random_visit_state', lambda items, frame, **kw:
        visit.RandomVisitSnapshot(visit.RandomVisitState.VISITING_ROOM, frame, items))
    monkeypatch.setattr(visit, 'home_random_visit_loading_probe', lambda _: visit.LoadingProbe(0, None))
    monkeypatch.setattr(visit, 'handle_transient_if_present', lambda session, frame, items, **kw:
        (GlobalTransientResult.NOT_TRANSIENT, frame, items))
    result, reason = visit._wait_for_effective_visit(session,
        source_state=visit.RandomVisitState.VISITING_ROOM, source_frame=source,
        loading_classifier=None, capture=None, log=lambda _: None, detector_kwargs={})
    assert reason == expected
    assert (result is not None) == changed
    if changed:
        assert clock[0] >= 3


def test_footer_animation_cannot_confirm_room_change():
    before = np.zeros((1280, 720, 3), np.uint8)
    after = before.copy()
    after[:300] = 255
    after[1100:] = 255
    assert not visit._room_view_changed(visit._room_view(before), visit._room_view(after))


@pytest.mark.parametrize('succeeded', [False, True])
def test_tap_is_one_atomic_contact_without_replay(succeeded):
    calls = []
    class Controller:
        def post_swipe(self, *args):
            calls.append(args)
            return NS(wait=lambda: None, succeeded=succeeded)
    if not succeeded:
        with pytest.raises(RuntimeError, match='Touch input failed'):
            deliberate_tap(Controller(), 20, 30)
    else:
        deliberate_tap(Controller(), 20, 30)
    assert calls == [(20, 30, 20, 30, 100)]
