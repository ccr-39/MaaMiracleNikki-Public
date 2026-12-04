"""Event signin must return to the ordinary calendar, including on resume."""
import pytest

from tools.run_task import build_task_options_override


@pytest.mark.parametrize('entry', ['QJNN_Signin', 'QJNN_StartAndSignin'])
@pytest.mark.parametrize('makeup', [False, True])
def test_event_runs_before_calendar_and_returns_to_normal_signin(entry, makeup):
    override = build_task_options_override(entry, {
        'limited_event': True, 'makeup_once': makeup})
    assert override['QJNN_SigninHomeToP2']['next'] == ['QJNN_LimitedSignin']
    assert override['QJNN_LimitedSignin']['next'] == ['QJNN_SigninOpenCalendar']
    assert override['QJNN_LimitedSigninResume']['next'] == ['QJNN_Signin']
    for node in ('QJNN_Signin', 'QJNN_SigninRewardFlow'):
        assert override[node]['next'][0] == 'QJNN_LimitedSigninResume'
    assert 'QJNN_SigninSkip' not in override
    assert 'QJNN_SigninCompletedBadgeAbsent' not in override
    assert 'next' not in override.get('QJNN_MakeupOnce', {})


def test_event_is_disabled_without_explicit_opt_in():
    assert build_task_options_override('QJNN_Signin', {}) == {}
    assert build_task_options_override('QJNN_Signin', {'limited_event': False}) == {}
