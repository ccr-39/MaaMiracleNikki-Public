"""Calendar replay: many pending gifts, claimed cells, startup toggle and overlays."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'agent')]
import qjnn_event_calendar as event
from qjnn_alliance_commission import OcrItem, Rect


def row(label, x, y, width=160, height=25):
    return OcrItem(label, Rect(x, y, width, height), .99)


def rows(kind):
    if kind == 'cover':
        return [row('绚梦魔江', 40, 250), row('香甜奇遇', 290, 460),
                row('美妙心约', 280, 820), row('Happy', 300, 630)]
    if kind == 'reward':
        return [row('恭喜获得', 240, 270), row('恭喜获得50钻石奖励', 170, 870)]
    if kind == 'grid':
        return [row('每日登录都能收到一份惊喜礼物，在', 95, 409, 540),
                row('这场欢乐的生日庆典中，感受满满的美好祝福吧。', 95, 440, 540)]
    return []


def put_badge(frame, x, y, scale=1):
    badge = cv2.resize(event.badge_template(), None, fx=scale, fy=scale)
    h, w = badge.shape[:2]
    frame[y-h//2:y-h//2+h, x-w//2:x-w//2+w] = badge


@pytest.mark.parametrize('scale', [.75, .9, 1.0, 1.05])
def test_small_badge_search_ignores_home_and_claimed_red_stamp(scale):
    frame = np.full((1280, 720, 3), 245, np.uint8)
    put_badge(frame, 630, 80)  # HOME activity icon.
    put_badge(frame, 120, 1150)  # HOME bottom bar.
    put_badge(frame, 405, 495, scale)
    cv2.circle(frame, (340, 710), 22, (80, 90, 220), 2)  # Claimed stamp.
    hits = event.pending_badges(frame, 'grid')
    assert len(hits) == 1
    assert abs(hits[0][0]-405) <= 3 and abs(hits[0][1]-495) <= 3


class Session:
    def __init__(self, count=12, stuck=False, claimed=False):
        self.state = 'cover'
        self.remaining = count
        self.clock = 0
        self.clicks = []
        self.stuck = stuck
        self.claimed = claimed

    def capture_frame(self):
        frame = np.full((1280, 720, 3), 245, np.uint8)
        if self.state == 'cover':
            put_badge(frame, 630, 677)
        elif self.state == 'grid' and self.remaining:
            index = 12-self.remaining
            put_badge(frame, 190+(index % 5)*100, 495+(index//5)*95)
        return frame

    def recognize_text(self, frame):
        labels = rows(self.state)
        if self.state == 'grid' and self.claimed:
            labels.append(row('已领取', 110, 515, 40))
        return labels

    def is_home(self, frame):
        # HOME remains visible behind the modal, but must not win recognition.
        return True

    def monotonic(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += seconds

    def click(self, x, y):
        self.clicks.append((self.state, x, y))
        if self.stuck:
            return True
        if y < 150:
            self.state = 'home'
        elif self.state == 'cover':
            self.state = 'grid'
        elif self.state == 'grid':
            self.remaining -= 1
            self.state = 'reward'
        elif self.state == 'reward':
            self.state = 'grid'
        else:
            raise AssertionError('Unexpected click on HOME')
        return True


def test_enabled_claims_all_pending_gifts_before_outside_close():
    session = Session()
    assert event.run_event_calendar(session, enabled=True)
    assert session.remaining == 0 and session.state == 'home'
    assert [s for s, _, _ in session.clicks] == ['cover'] + ['grid', 'reward']*12 + ['grid']
    assert session.clicks[-1][2] < 150


@pytest.mark.parametrize('state', ['cover', 'grid'])
def test_disabled_only_closes_outside(state):
    session = Session()
    session.state = state
    assert event.run_event_calendar(session, enabled=False)
    assert len(session.clicks) == 1 and session.clicks[0][2] < 150
    assert session.remaining == 12


def test_claimed_cell_is_ignored_even_with_stale_badge():
    session = Session(claimed=True)
    session.state = 'grid'
    assert event.run_event_calendar(session, enabled=True)
    assert len(session.clicks) == 1 and session.clicks[0][2] < 150


def test_unchanged_cover_is_never_repeatedly_clicked():
    session = Session(stuck=True)
    assert not event.run_event_calendar(session, enabled=True)
    assert len(session.clicks) == 1


def test_consecutive_diamond_and_coin_reward_cards_are_both_dismissed():
    class MultiRewardSession(Session):
        def recognize_text(self, frame):
            if self.state == 'coins':
                return [row('恭喜获得', 240, 270), row('20000金币', 250, 825)]
            return super().recognize_text(frame)

        def click(self, x, y):
            if self.state in {'reward', 'coins'}:
                previous = self.state
                self.clicks.append((previous, x, y))
                self.state = 'coins' if previous == 'reward' else 'grid'
                return True
            return super().click(x, y)

    session = MultiRewardSession(count=1)
    assert event.run_event_calendar(session, enabled=True)
    assert [s for s, _, _ in session.clicks] == ['cover', 'grid', 'reward', 'coins', 'grid']


def test_many_gifts_with_slow_ocr_can_exceed_four_minutes():
    class SlowSession(Session):
        def capture_frame(self):
            self.clock += 1.5
            frame = np.full((1280, 720, 3), 245, np.uint8)
            if self.state == 'cover':
                put_badge(frame, 630, 677)
            elif self.state == 'grid' and self.remaining:
                index = (31-self.remaining) % 20
                put_badge(frame, 190+(index % 5)*100, 495+(index//5)*95)
            return frame

    session = SlowSession(count=31)
    assert event.run_event_calendar(session, enabled=True)
    assert session.clock > event.TIMEOUT
    assert session.remaining == 0 and session.state == 'home'


def test_reward_dismissal_does_not_depend_on_item_ocr():
    class AnimatedRewardSession(Session):
        def recognize_text(self, frame):
            if self.state == 'reward':
                # Even changing/unknown item text cannot invalidate the click.
                return [row('恭喜获得', 240, 270),
                        row(f'未知奖励{self.clock}', 200, 825)]
            return super().recognize_text(frame)

    session = AnimatedRewardSession(count=1)
    assert event.run_event_calendar(session, enabled=True)
    assert [s for s, _, _ in session.clicks] == ['cover', 'grid', 'reward', 'grid']


def test_identical_reward_layers_are_all_dismissed():
    class RepeatedRewardSession(Session):
        layers = 3

        def click(self, x, y):
            if self.state == 'reward' and self.layers > 1:
                self.clicks.append((self.state, x, y))
                self.layers -= 1
                return True
            return super().click(x, y)

    session = RepeatedRewardSession(count=1)
    assert event.run_event_calendar(session, enabled=True)
    assert [s for s, _, _ in session.clicks] == ['cover', 'grid'] + ['reward']*3 + ['grid']


def test_stuck_reward_dismissal_is_bounded():
    session = Session(stuck=True)
    session.state = 'reward'
    assert not event.run_event_calendar(session, enabled=True, log=lambda _: None)
    assert 1 <= len(session.clicks) <= event.MAX_CLAIMS*3


def test_finished_grid_closes_to_cover_then_closes_to_home():
    class LayeredSession(Session):
        def __init__(self):
            super().__init__(count=0)
            self.state = 'grid'

        def click(self, x, y):
            assert y < 150
            self.clicks.append((self.state, x, y))
            self.state = 'cover' if self.state == 'grid' else 'home'
            return True

        def capture_frame(self):
            return np.full((1280, 720, 3), 245, np.uint8)

    session = LayeredSession()
    assert event.run_event_calendar(session, enabled=True)
    assert [s for s, _, _ in session.clicks] == ['grid', 'cover']


def test_payment_overlay_blocks_reward_click():
    session = Session()
    session.recognize_text = lambda frame: rows('reward') + [row('消耗50钻石确认购买', 180, 660)]
    assert not event.run_event_calendar(session, enabled=True)
    assert session.clicks == []


@pytest.mark.parametrize('relative', [
    'build/repair-signin-alliance-20261118/birthday-promotion-failure.png',
    'dist/MaaMiracleNikki/userdata/images/debug/pipeline/signin_failure_005.png',
    'dist/MaaMiracleNikki/userdata/images/debug/pipeline/signin_failure_006.png',
])
def test_real_cover_ocr_and_badge(relative):
    path = ROOT / relative
    if not path.is_file():
        pytest.skip('Local cover screenshot absent')
    from maa.library import Library
    from maa.pipeline import JOCR, JRecognitionType
    from maa.resource import Resource
    from maa.tasker import Tasker
    frame = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    resource = Resource()
    assert resource.post_ocr_model(ROOT / 'assets/resource/model/ocr').wait().succeeded
    tasker = Tasker()
    assert Library.framework().MaaTaskerBindResource(tasker._handle, resource._handle)
    result = tasker.post_recognition(JRecognitionType.OCR, JOCR(threshold=.3), frame).get(wait=True)
    detail = result.nodes[0].recognition
    labels = [OcrItem(i.text, Rect(*list(i.box)), i.score) for i in detail.all_results]
    assert event.calendar_kind(labels, frame) == 'cover'
    hits = event.pending_badges(frame, 'cover')
    assert len(hits) == 1 and abs(hits[0][0]-633) <= 3


def test_startup_option_and_missing_option():
    from tools.run_task import build_task_options_override
    assert build_task_options_override('QJNN_StartAndEnterHome', {}) == {}
    assert build_task_options_override('QJNN_StartAndEnterHome', {'limited_event': True}) == {
        'QJNN_StartupActivityDismiss': {'custom_action_param': {'enabled': True, 'startup_popup': True}}}


def test_real_grid_finds_all_nine_pending_badges():
    path = ROOT / 'build/event-calendar-repair-20261121/grid-pending.png'
    if not path.is_file():
        pytest.skip('Local live calendar screenshot absent')
    frame = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    assert len(event.pending_badges(frame, 'grid')) == 9


def test_badge_reads_from_resource_root_without_developer_capture(tmp_path, monkeypatch):
    import shutil
    target = tmp_path / 'assets/resource/image/daily/event_pending_badge.png'
    target.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / 'assets/resource/image/daily/event_pending_badge.png', target)
    monkeypatch.setattr(event, 'RESOURCE_ROOT', tmp_path)
    event.badge_template.cache_clear()
    try:
        assert event.badge_template().shape == (42, 34, 3)
    finally:
        event.badge_template.cache_clear()
