"""Run the real pipeline scheduler against an in-memory controller, never ADB."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from maa.controller import CustomController
from maa.custom_recognition import CustomRecognition
from maa.resource import Resource
from maa.tasker import Tasker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'agent'))
from qjnn_signin import SigninState, SigninStateRecognition, detect_signin_state
from qjnn_alliance_commission import OcrItem, Rect


@pytest.mark.parametrize('labels,expected', [
    ([], SigninState.NOT_SIGNIN),
    (['已领取'] * 10, SigninState.NOT_SIGNIN),
    (['点击领取'], SigninState.CLAIMABLE),
    (['立即补签'], SigninState.CLAIMED),
    (['点击领取', '立即补签'], SigninState.CLAIMABLE),
    (['5000金币', '50钻石', '20体力'], SigninState.CLAIMED),
    (['获得奖励', '点击领取'], SigninState.NOT_SIGNIN),
])
def test_calendar_buttons_not_claimed_stamps_determine_state(labels, expected):
    rows = [OcrItem('暖暖月签到', Rect(273, 293, 163, 28), .99)]
    rows += [OcrItem(text, Rect(210+index*20, 600, 78, 28), .99)
             for index, text in enumerate(labels)]
    assert detect_signin_state(rows).state == expected


def test_partial_calendar_stays_pending_until_free_button_renders(monkeypatch):
    from types import SimpleNamespace as NS
    import qjnn_reward as reward
    for name in ['detect_reward_clothes_card', 'detect_reward_suit_showcase']:
        monkeypatch.setattr(reward, name, lambda _: NS(matched=False))

    class Context:
        ready = False

        def run_recognition(self, node, image):
            rows = [NS(text='暖暖月签到', box=[273, 293, 163, 28], score=.99)]
            if node == 'QJNN_AgentOcrBase':
                if self.ready:
                    rows.append(NS(text='点击领取', box=[614, 649, 78, 28], score=.99))
                return NS(all_results=rows, best_result=rows[0], hit=True)
            return NS(all_results=[], best_result=None, hit=False)

    context = Context()
    recognizer = SigninStateRecognition()
    image = np.zeros((1280, 720, 3), dtype=np.uint8)
    argv = NS(image=image, custom_recognition_param='{"state":"CLAIMED"}')
    assert recognizer.analyze(context, argv).detail['matched'] is False
    context.ready = True
    argv.custom_recognition_param = '{"state":"CLAIMABLE"}'
    assert recognizer.analyze(context, argv).detail['matched'] is True


@pytest.mark.parametrize('reward,same_cell,expected', [
    (False, False, False), (True, True, False), (True, False, True),
])
def test_makeup_progress_requires_reward_and_action_advance(reward, same_cell, expected):
    from qjnn_signin_makeup import Surface, _grid_progress
    before = Surface('page', diamonds=50, target=Rect(614, 649, 78, 28), grid=True)
    after = Surface('page', diamonds=50,
                    target=before.target if same_cell else Rect(214, 779, 78, 28), grid=True)
    assert _grid_progress(before, after, 50, reward) is expected


@pytest.mark.parametrize('after_first,after_retry,click_count,terminal', [
    ('CLAIMABLE', 'CLAIMED', 2, 'QJNN_SigninScreenAfterClaim'),
    ('CLAIMABLE', 'CLAIMABLE', 2, 'QJNN_SigninFailure'),
    ('CLAIMABLE', 'UNKNOWN', 2, 'QJNN_SigninFailure'),
    ('CLAIMED', 'CLAIMED', 1, 'QJNN_SigninScreenAfterClaim'),
    ('UNKNOWN', 'UNKNOWN', 1, 'QJNN_SigninFailure'),
    ('REWARD', 'REWARD', 1, 'QJNN_SigninRewardPopup'),
])
def test_missed_claim_retries_once_in_button_interior(
    tmp_path, after_first, after_retry, click_count, terminal,
):
    class MemoryController(CustomController):
        def __init__(self):
            self.clicks = []
            self.state = 'CLAIMABLE'
            super().__init__()

        def connect(self):
            return True

        def request_uuid(self):
            return 'offline-signin-regression'

        def get_features(self):
            return 0

        def screencap(self):
            return np.zeros((1280, 720, 3), dtype=np.uint8)

        def click(self, x, y):
            self.clicks.append((x, y))
            if len(self.clicks) == 1:
                self.state = after_first
            elif len(self.clicks) == 2:
                self.state = after_retry
            assert 638 <= x < 668 and 655 <= y < 671
            return True

    def forbidden(*args, **kwargs):
        raise AssertionError('No app, device, keyboard or swipe operation is allowed')

    for name, method in vars(CustomController).items():
        if getattr(method, '__isabstractmethod__', False) and name not in vars(MemoryController):
            setattr(MemoryController, name, forbidden)
    controller = MemoryController()

    class StateProbe(CustomRecognition):
        def analyze(self, context, argv):
            expected = json.loads(argv.custom_recognition_param)['state']
            return self.AnalyzeResult(
                box=[614, 649, 78, 28] if controller.state == expected else None,
                detail={'state': controller.state},
            )

    source = json.loads((ROOT/'assets/resource/pipeline/30_signin.json').read_text(encoding='utf-8'))
    names = ['QJNN_SigninClaim', 'QJNN_SigninRewardFlow', 'QJNN_SigninClaimRetry']
    pipeline = {n: source[n].copy() for n in names}
    # Script only the screen recognitions and terminal states. The real native
    # engine executes the production successor order, offsets and hit limits.
    claim = pipeline['QJNN_SigninClaim']
    claim.pop('any_of')
    claim.update(recognition='Custom', custom_recognition='qjnn_signin_state',
                 custom_recognition_param={'state': 'CLAIMABLE'})
    for name in source['QJNN_SigninRewardFlow']['next']:
        if name in pipeline:
            continue
        expected = ('CLAIMED' if name == 'QJNN_SigninScreenAfterClaim'
                    else 'REWARD' if name == 'QJNN_SigninRewardPopup' else 'NEVER')
        pipeline[name] = dict(recognition='Custom', custom_recognition='qjnn_signin_state',
                              custom_recognition_param={'state': expected},
                              action='DoNothing', next=[])
    pipeline['QJNN_SigninFailure'] = dict(recognition='DirectHit', action='DoNothing')
    for node in pipeline.values():
        node.update(pre_delay=0, post_delay=0, timeout=150, rate_limit=0)
    (tmp_path/'pipeline').mkdir()
    (tmp_path/'pipeline/test.json').write_text(json.dumps(pipeline), encoding='utf-8')
    resource = Resource()
    assert resource.post_bundle(tmp_path).wait().succeeded
    assert resource.register_custom_recognition('qjnn_signin_state', StateProbe())
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    result = tasker.post_task('QJNN_SigninClaim').get(wait=True)
    assert len(controller.clicks) == click_count
    completed = [n.name for n in result.nodes]
    assert terminal in completed
    if terminal != 'QJNN_SigninFailure':
        assert 'QJNN_SigninFailure' not in completed
