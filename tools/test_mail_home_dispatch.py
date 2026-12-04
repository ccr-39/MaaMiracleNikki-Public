"""Replay real mailbox entry failures through Maa recognition, without input."""
from pathlib import Path
import os
import sys

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'agent')]
from offline_test_support import require_file


@pytest.fixture(scope='module')
def recognition():
    from maa.library import Library
    from maa.pipeline import JAnd, JRecognitionType
    from maa.resource import Resource
    from maa.tasker import Tasker
    from tools.run_task import register_local_extensions
    models = ROOT / 'assets/resource/model/ocr'
    for name in ('det.onnx', 'rec.onnx', 'keys.txt'):
        require_file(models / name)
    resource = Resource()
    assert resource.post_bundle(ROOT / 'assets/resource').wait().succeeded
    assert register_local_extensions(resource)
    tasker = Tasker()
    tasker._resource_holder = resource
    assert Library.framework().MaaTaskerBindResource(tasker._handle, resource._handle)
    def recognize(name, frame):
        result = tasker.post_recognition(JRecognitionType.And, JAnd(all_of=[name]), frame).get(wait=True)
        assert result is not None and result.nodes
        return result.nodes[0].recognition.hit
    return recognize


def capture(name):
    path = ROOT / 'dist/MaaMiracleNikki/userdata/images/debug/pipeline' / name
    if os.environ.get('MMN_TEST_WITHOUT_PRIVATE') == '1' or not path.is_file():
        pytest.skip('Optional private mailbox replay screenshot unavailable')
    require_file(path)
    frame = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert frame is not None
    return frame


def test_home_mail_entry_never_resumes_clothes_reward(recognition):
    frame = capture('mail_failure_002.png')
    assert not recognition('QJNN_MailPageTitle', frame)
    assert not recognition('QJNN_MailClothesRewardResume', frame)
    assert not recognition('QJNN_MailRewardResume', frame)
    assert recognition('QJNN_MailHomeScreen', frame)


@pytest.mark.parametrize('filename,ready_node', [
    ('mail_failure_001.png', 'QJNN_MailSystemDone'),
    ('mail_failure_003.png', 'QJNN_FriendMailReady'),
])
def test_real_mail_capture_routes_list_or_reward(recognition, filename, ready_node):
    frame = capture(filename)
    assert recognition('QJNN_MailPageTitle', frame)
    # These optional diagnostic files are replaced on each user failure. A
    # reward over the mailbox must resume dismissal, never count as a ready list.
    if (recognition('QJNN_MailRewardResume', frame)
            or recognition('QJNN_MailClothesRewardResume', frame)):
        assert not recognition(ready_node, frame)
        assert not recognition('QJNN_MailHomeScreen', frame)
        return
    assert recognition(ready_node, frame)
    assert not recognition('QJNN_MailHomeScreen', frame)
