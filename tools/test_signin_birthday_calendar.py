"""Read-only recognition replay for the startup birthday calendar."""
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'agent')]


@pytest.mark.parametrize('relative,expected', [
    ('dist/MaaMiracleNikki/userdata/images/debug/pipeline/limited_signin/QJNN_LimitedSigninFailure_001.png', False),
    ('images/screenshots/home/home_001.png', False),
    ('images/screenshots/daily/daily_002.png', False),
])
def test_birthday_calendar_ocr_on_local_frames(relative, expected):
    _replay_ocr(relative, expected, '30_signin.json', 'QJNN_SigninBirthdayCalendarDismiss')


@pytest.mark.parametrize('relative,expected', [
    ('dist/MaaMiracleNikki/userdata/images/debug/pipeline/limited_signin/QJNN_LimitedSigninFailure_001.png', True),
    ('images/screenshots/home/home_001.png', False),
    ('images/screenshots/home/home_002.png', False),
    ('images/screenshots/home/home_003.png', False),
])
def test_startup_activity_ocr_on_local_frames(relative, expected):
    _replay_ocr(relative, expected, '10_startup.json', 'QJNN_ActivityPopupSurface')


@pytest.mark.parametrize('relative,expected', [
    ('build/repair-signin-alliance-20261118/birthday-promotion-failure.png', True),
    ('dist/MaaMiracleNikki/userdata/images/debug/pipeline/signin_failure_006.png', True),
    ('images/screenshots/home/home_001.png', False),
    ('images/screenshots/daily/daily_002.png', False),
])
def test_birthday_promotion_ocr_on_local_frames(relative, expected):
    _replay_ocr(relative, expected, '10_startup.json', 'QJNN_ActivityPopupSurface', branch=1)


def _replay_ocr(relative, expected, filename, node, branch=-1):
    from maa.library import Library
    from maa.pipeline import JOCR, JRecognitionType
    from maa.resource import Resource
    from maa.tasker import Tasker

    path = ROOT / relative
    if not path.is_file():
        pytest.skip('Private local screenshot absent')
    frame = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    frame = cv2.resize(frame, (720, 1280))
    assert Tasker.set_save_on_error(False)
    assert Tasker.set_save_draw(False)
    resource = Resource()
    assert resource.post_ocr_model(ROOT / 'assets/resource/model/ocr').wait().succeeded
    tasker = Tasker()
    assert Library.framework().MaaTaskerBindResource(tasker._handle, resource._handle)
    nodes = json.loads((ROOT / 'assets/resource/pipeline' / filename).read_text(encoding='utf-8'))
    gate = nodes[node]
    if 'any_of' in gate:
        gate = gate['any_of'][branch]
    matches = []
    for rule in gate['all_of']:
        result = tasker.post_recognition(JRecognitionType.OCR, JOCR(
            roi=rule['roi'], expected=rule['expected'], threshold=rule['threshold']), frame).get(wait=True)
        matches.append(bool(result and result.nodes and result.nodes[0].recognition
                            and result.nodes[0].recognition.hit))
    assert all(matches) == expected
