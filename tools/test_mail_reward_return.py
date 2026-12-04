"""Exercise the real mail-reward action through dismissal and list handoff."""
from pathlib import Path
from types import SimpleNamespace as NS
import json
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_common_popup as popup
import qjnn_home_random_visit as visit
import qjnn_reward as reward
from qjnn_alliance_commission import OcrItem, Rect
from qjnn_run_state import RunState

REAL_POPUP_DETECT = popup.detect_common_safe_popup


class MailReplay:
    def __init__(self, has_reward, ready):
        self.frame = np.zeros((1280, 720, 3), np.uint8)
        self.reward = has_reward
        self.ready = ready
        self.now = 0.
        self.clicks = []
        self.list_captures = 0
    def capture_frame(self):
        if not self.reward:
            self.list_captures += 1
        return self.frame  # Controller may reuse its image buffer.
    def recognize_text(self, frame):
        return [OcrItem('恭喜获得', Rect(200, 300, 160, 40), .99)] if self.reward else []
    def recognize_node(self, name, frame):
        hit = name == self.ready and not self.reward
        return NS(hit=hit, best_result=NS(box=[30, 200, 650, 700]) if hit else None)
    def click(self, *point):
        self.clicks.append(point)
        self.reward = False
    def sleep(self, seconds): self.now += seconds
    def monotonic(self): return self.now


@pytest.fixture
def replay(monkeypatch):
    monkeypatch.setattr(reward, 'detect_reward_clothes_card', lambda _: NS(matched=False))
    monkeypatch.setattr(reward, 'detect_reward_suit_showcase', lambda _: NS(matched=False))
    monkeypatch.setattr(visit, 'home_random_visit_loading_classifier', lambda *a: False)
    monkeypatch.setattr(popup, 'detect_common_safe_popup', lambda *a:
        NS(kind=popup.CommonPopupKind.NONE, matched=False))
    def run(session, ready_node, state=None):
        monkeypatch.setattr(popup, '_make_runtime_session', lambda _: session)
        return reward.MailRewardAction(state).run(NS(run_recognition=session.recognize_node),
            NS(custom_action_param=json.dumps({'ready_node': ready_node})))
    return run


@pytest.mark.parametrize('ready_node', ['QJNN_MailSystemDone', 'QJNN_FriendMailReady', 'QJNN_MailEitherTabReady'])
@pytest.mark.parametrize('has_reward', [False, True])
def test_reward_action_returns_to_each_owned_mail_list(replay, ready_node, has_reward):
    session = MailReplay(has_reward, ready_node)
    assert replay(session, ready_node)
    assert len(session.clicks) == int(has_reward)
    assert session.list_captures >= 2


def test_pending_friend_claim_commits_only_after_real_reward_and_list_handoff(replay):
    state = RunState()
    record = state.record('friend_mail_state.json')
    record.write('pending')
    session = MailReplay(True, 'QJNN_MailEitherTabReady')
    assert replay(session, 'QJNN_MailEitherTabReady', state)
    assert record.read() == 'claimed'
    assert len(session.clicks) == 1


def test_unrecognized_list_never_claims_success_or_submits_input(replay):
    session = MailReplay(False, None)
    assert not replay(session, 'QJNN_FriendMailReady')
    assert session.clicks == []


@pytest.mark.parametrize('jitter', [True, False])
def test_visible_skip_uses_shared_interior_despite_ocr_jitter(replay, jitter):
    class AnimatedReward(MailReplay):
        reads = 0
        boxes = []

        def recognize_text(self, frame):
            if not self.reward:
                return []
            self.reads += 1
            box = (Rect(588, 1097, 90, 41) if self.reads % 2 else
                   Rect(590, 1098, 87, 38) if jitter else Rect(400, 1098, 87, 38))
            self.boxes.append(box)
            return [OcrItem('恭喜获得', Rect(256, 266, 195, 52), .99),
                    OcrItem('1000金币', Rect(303, 809, 111, 32), .99),
                    OcrItem('跳过', box, .99)]

    session = AnimatedReward(True, 'QJNN_MailSystemDone')
    assert replay(session, session.ready) is jitter
    if jitter:
        assert len(session.clicks) == 1
        x, y = session.clicks[0]
        assert all(box.x <= x < box.right and box.y <= y < box.bottom for box in session.boxes)
        assert session.list_captures >= 2
    else:
        assert session.clicks == []


def test_reward_content_change_still_blocks_click(replay):
    class ChangingReward(MailReplay):
        reads = 0

        def recognize_text(self, frame):
            self.reads += 1
            return [OcrItem('恭喜获得', Rect(256, 266, 195, 52), .99),
                    OcrItem(f'{self.reads}金币', Rect(303, 809, 111, 32), .99),
                    OcrItem('跳过', Rect(590, 1098, 87, 38), .99)]

    session = ChangingReward(True, 'QJNN_MailSystemDone')
    assert not replay(session, session.ready)
    assert session.clicks == []


@pytest.mark.parametrize('label', ['确定', '确认'])
@pytest.mark.parametrize('notice', [False, True])
@pytest.mark.parametrize('cancel', [False, True])
def test_skip_then_confirmation_is_handled_inside_action_before_list_handoff(
        replay, monkeypatch, label, notice, cancel):
    # Keep the real global popup classifier: mocking it out hid the previous
    # reward/confirmation ownership conflict from the mail replay tests.
    monkeypatch.setattr(popup, 'detect_common_safe_popup', REAL_POPUP_DETECT)

    class LayeredReward(MailReplay):
        stage = 0

        def recognize_text(self, frame):
            if self.stage == 0:
                return [OcrItem('恭喜获得', Rect(256, 266, 195, 52), .99),
                        OcrItem('1000金币', Rect(303, 809, 111, 32), .99),
                        OcrItem('跳过', Rect(590, 1098, 87, 38), .99)]
            if self.stage == 1:
                rows = [OcrItem('未知提示' if notice else '恭喜获得', Rect(251, 182, 210, 59), .99),
                        OcrItem(label, Rect(305, 1002, 106, 51), .99)]
                if cancel:
                    rows.append(OcrItem('取消', Rect(160, 1002, 106, 51), .99))
                return rows
            return []

        def click(self, *point):
            self.clicks.append(point)
            self.stage += 1
            self.reward = self.stage < 2

    session = LayeredReward(True, 'QJNN_MailSystemDone')
    assert replay(session, session.ready)
    assert len(session.clicks) == 2
    assert session.clicks[1] == ((213, 1027) if cancel else (358, 1027))
    assert session.list_captures >= 2
    assert session.now < 35


def test_generic_confirmation_without_reward_does_not_satisfy_required_reward():
    frame = np.zeros((1280, 720, 3), np.uint8)
    now, clicked = [0.], []
    session = NS(capture_frame=lambda: frame.copy(),
        recognize_text=lambda _: [] if clicked else [OcrItem('确定', Rect(305, 1002, 106, 51), .99)],
        click=lambda *p: clicked.append(p), monotonic=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))
    assert not reward.drain_common_rewards(session, lambda *a: True,
        lambda *a: pytest.fail('no reward card'), require_reward=True, log=lambda _: None)
    assert clicked == [(358, 1027)]
