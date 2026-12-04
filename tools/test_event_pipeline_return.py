"""Exercise native event-to-calendar scheduling without a device or input."""
import json

import cv2
import numpy as np


def test_event_subtask_returns_to_ordinary_calendar_once(tmp_path):
    from maa.controller import CustomController
    from maa.custom_action import CustomAction
    from maa.resource import Resource
    from maa.tasker import Tasker

    calls = []

    class OfflineController(CustomController):
        def connect(self):
            return True

        def request_uuid(self):
            return 'event-calendar-offline'

        def screencap(self):
            return np.zeros((1280, 720, 3), np.uint8)

        def forbidden_input(self, *args):
            raise AssertionError('This test cannot submit input')

        start_app = stop_app = click = swipe = forbidden_input
        touch_down = touch_move = touch_up = forbidden_input
        click_key = input_text = key_down = key_up = forbidden_input

    class Record(CustomAction):
        def run(self, context, argv):
            calls.append(argv.node_name)
            return len(calls) < 4

    from tools.run_task import build_task_options_override
    override = build_task_options_override('QJNN_Signin', {'limited_event': True})
    pipeline = tmp_path / 'resource/pipeline'
    pipeline.mkdir(parents=True)
    (pipeline / 'test.json').write_text(json.dumps({
        'QJNN_SigninHomeToP2': {'next': override['QJNN_SigninHomeToP2']['next']},
        'QJNN_LimitedSignin': {'action': 'Custom', 'custom_action': 'record',
                              'next': override['QJNN_LimitedSignin']['next']},
        'QJNN_SigninOpenCalendar': {'action': 'Custom', 'custom_action': 'record'},
    }), encoding='utf-8')
    resource = Resource()
    assert resource.register_custom_action('record', Record())
    assert resource.post_bundle(pipeline.parent).wait().succeeded
    controller = OfflineController()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    result = tasker.post_task('QJNN_SigninHomeToP2').get(wait=True)
    assert result.status.succeeded
    assert calls == ['QJNN_LimitedSignin', 'QJNN_SigninOpenCalendar']
