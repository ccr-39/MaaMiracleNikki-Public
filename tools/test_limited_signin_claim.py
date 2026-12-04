"""Event claim regression with OCR boxes from the failed 2026-11-06 run."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_limited_signin as limited
from qjnn_alliance_commission import OcrItem, Rect


def row(text, box, score=.999):
    return OcrItem(text, Rect(*box), score)


def event_rows(label='击领取', score=.997952):
    return [row('活动*', (304, 262, 135, 39), .976396),
            row('活动剩余时间:7天1时', (48, 317, 186, 23)),
            row('已领取', (389, 502, 86, 51)),
            row('已领取', (518, 504, 80, 45)),
            row(label, (408, 644, 63, 24), score)]


@pytest.fixture
def frame(monkeypatch):
    for name in ('detect_reward_clothes_card', 'detect_reward_suit_showcase'):
        monkeypatch.setattr(limited, name, lambda _: NS(matched=False))
    return np.zeros((1280, 720, 3), dtype=np.uint8)


@pytest.mark.parametrize('label', ['点击领取', '击领取'])
def test_real_layout_claim_beats_claimed_stamps(frame, label):
    rows = event_rows(label)
    session = NS(capture_frame=lambda: frame, recognize_text=lambda _: rows, is_home=lambda _: True)
    surface, _ = limited._observe(session, entered=False)
    assert surface.kind == 'page'
    assert surface.target is not None
    assert 408 < surface.target.center[0] < 471
    assert 644 < surface.target.center[1] < 668


@pytest.mark.parametrize('change', ['low_score', 'outside', 'paid', 'missing_header', 'missing_countdown'])
def test_ambiguous_claim_cannot_be_closed_as_complete(frame, change):
    rows = event_rows()
    if change == 'low_score':
        rows[-1] = row('击领取', (408, 644, 63, 24), .89)
    elif change == 'outside':
        rows[-1] = row('击领取', (408, 110, 63, 24))
    elif change == 'paid':
        rows.append(row('消耗50钻石购买', (300, 700, 150, 24)))
    elif change == 'missing_header':
        rows.pop(0)
    elif change == 'missing_countdown':
        rows.pop(1)
    session = NS(capture_frame=lambda: frame, recognize_text=lambda _: rows, is_home=lambda _: False)
    surface, _ = limited._observe(session, entered=True)
    assert surface.kind == 'unknown'
    assert surface.target is None


@pytest.mark.parametrize('delayed_reward', [False, True])
@pytest.mark.parametrize('makeup_visible', [False, True])
def test_full_event_claim_drains_reward_before_closing(frame, delayed_reward, makeup_visible):
    class Session:
        state = 'page'
        reads = 0
        clicks = []
        clock = 0

        def capture_frame(self):
            return frame

        def recognize_text(self, image):
            if self.state == 'reward':
                return [row('获得奖励', (220, 300, 200, 40))]
            if self.state == 'settled':
                self.reads += 1
                if delayed_reward and self.reads == 2:
                    self.state = 'reward'
                    return self.recognize_text(image)
            settled = event_rows()[:-1]
            if makeup_visible:
                settled.append(row('立即补签', (518, 644, 73, 24)))
            return event_rows() if self.state == 'page' else settled if self.state == 'settled' else []

        def is_home(self, image):
            return self.state == 'home'

        def monotonic(self):
            return self.clock

        def sleep(self, seconds):
            self.clock += seconds

        def find_close(self, image):
            return limited.find_event_close_target(self.recognize_text(image), image)

        def click(self, x, y):
            self.clicks.append((x, y))
            if self.state == 'page':
                self.state = 'settled' if delayed_reward else 'reward'
            else:
                assert self.state == 'settled'
                self.state = 'home'
            return True

        def handle_signin_rewards(self):
            assert self.state == 'reward'
            self.state = 'settled'
            self.reads = 10
            return True

    session = Session()
    messages = []
    assert limited.run_limited_signin(session, log=messages.append)
    assert session.state == 'home'
    assert len(session.clicks) == 2
    assert any('本次领取 1 次' in m for m in messages)


@pytest.mark.parametrize('entered', [False, True])
@pytest.mark.parametrize('has_free_claim', [False, True])
def test_static_makeup_offer_never_blocks_free_claim_or_close(frame, entered, has_free_claim):
    rows = event_rows() if has_free_claim else event_rows()[:-1]
    rows.append(row('立即补签', (518, 644, 73, 24)))
    session = NS(capture_frame=lambda: frame, recognize_text=lambda _: rows, is_home=lambda _: False)
    surface, _ = limited._observe(session, entered=entered)
    assert surface.kind == 'page'
    assert (surface.target is not None) == has_free_claim
    if surface.target:
        assert surface.target.center[0] < 471  # Free button, never makeup.
    else:
        assert limited.find_event_close_target(rows, frame) is not None


@pytest.mark.parametrize('copy', ['取消', '确认补签', '消耗50钻石', '购买', '获得奖励后支付'])
def test_payment_dialog_over_makeup_offer_is_still_blocked(frame, copy):
    rows = event_rows()[:-1] + [row('立即补签', (518, 644, 73, 24)),
                               row(copy, (260, 740, 200, 30))]
    session = NS(capture_frame=lambda: frame, recognize_text=lambda _: rows, is_home=lambda _: False)
    surface, _ = limited._observe(session, entered=True)
    assert surface.kind == 'unknown'
    assert surface.target is None


@pytest.mark.parametrize('mode', ['settles', 'payment', 'keeps_moving'])
def test_claim_waits_for_opening_animation_and_uses_fresh_target(frame, mode):
    class Session:
        clock = 0
        reads = 0
        clicks = []
        done = False

        def capture_frame(self):
            return frame

        def recognize_text(self, image):
            self.reads += 1
            if self.done:
                return []
            rows = event_rows()[:-1]
            # Actual failed run: the opening modal moved from (504,757,74,27)
            # to (516,768,83,29) before the first claim was submitted.
            box = ((504, 757, 74, 27) if self.reads == 1
                   else (516, 768, 83, 29))
            if mode == 'keeps_moving':
                box = (504 + self.reads * 4, 757, 74, 27)
            rows.append(row('点击领取', box))
            if mode == 'payment' and self.reads > 1:
                rows.append(row('消耗50钻石', (300, 700, 150, 24)))
            return rows

        def is_home(self, image):
            return self.done

        def monotonic(self):
            return self.clock

        def sleep(self, seconds):
            self.clock += seconds

        def click(self, x, y):
            assert mode == 'settles'
            assert (x, y) == (557, 782)
            assert self.reads >= 3
            self.clicks.append((x, y))
            self.done = True
            return True

    session = Session()
    assert limited.run_limited_signin(session) == (mode == 'settles')
    assert len(session.clicks) == (1 if mode == 'settles' else 0)
    assert session.clock < limited.TIMEOUT
