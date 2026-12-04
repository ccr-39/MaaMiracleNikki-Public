"""Startup theme recovery and the exact profile/settings return path."""
from pathlib import Path
import json
import sys
from types import SimpleNamespace

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'agent')]
from qjnn_alliance_commission import OcrItem, Rect
import qjnn_home_theme as theme


def row(text, x, y):
    return OcrItem(text, Rect(round(x*720), round(y*1280), 55, 20), .99)


def rows(kind):
    if kind == 'home':
        return [row('236/142', .26, .01)] + [row(t, x, .94)
            for t, x in [('衣柜', .22), ('成就', .35), ('任务', .5), ('好友', .65)]]
    if kind == 'profile':
        return [row('我的最爱套装', .1, .38), row('我的技能', .1, .6), row('设置', .85, .11)]
    if kind == 'settings':
        return rows('profile') + [row('更换界面主题', .56, .1),
                                 row('游戏修复', .21, .18), row('兑换码', .58, .18)]
    if kind == 'themes':
        return rows('profile') + [row('选择界面主题', .4, .17),
                                 row(theme.THEME, .2, .36), row('确定', .67, .8)]
    return []


class Session:
    def __init__(self, supported=False, selection=True):
        self.kind = 'home'
        self.clock = 0
        self.clicks = []
        self.supported = supported
        self.selection = selection
        self.selected = False
        self.p2_returns = 0

    def capture_frame(self):
        frame = np.full((1280, 720, 3), 200, np.uint8)
        if self.selected and self.selection:
            cv2.rectangle(frame, (94, 295), (260, 485), (80, 60, 255), 4)
        return frame

    def recognize_text(self, frame):
        return rows(self.kind)

    def supported_home(self, frame):
        return self.supported

    def monotonic(self):
        return self.clock

    def home_p2(self):
        self.p2_returns += 1
        return True

    def sleep(self, seconds):
        self.clock += seconds

    def click(self, x, y):
        self.clicks.append((self.kind, x, y))
        if self.kind == 'home':
            assert x < 110 and y < 120
            self.kind = 'profile'
        elif self.kind == 'profile':
            self.kind = 'settings' if x > 500 else 'home'
        elif self.kind == 'settings':
            self.kind = 'profile' if x < 50 else 'themes'
        elif self.kind == 'themes':
            if y < 600:
                self.selected = True
            else:
                assert self.selected
                self.kind = 'settings'
                self.supported = True
        return True


def test_switch_theme_then_close_settings_and_return_home():
    s = Session()
    assert theme.run_theme_recovery(s)
    assert s.kind == 'home' and s.supported
    assert [k for k, _, _ in s.clicks] == [
        'home', 'profile', 'settings', 'themes', 'themes', 'settings', 'profile']
    assert s.clicks[-2][1] < 50  # Outside settings, never logout.
    assert s.clicks[-1][1] < 110 and s.clicks[-1][2] < 120
    assert s.p2_returns == 1


def test_resume_after_confirmation_closes_settings_then_returns_p2():
    s = Session(supported=True)
    s.kind = 'settings'
    assert theme.run_theme_recovery(s)
    assert [k for k, _, _ in s.clicks] == ['settings', 'profile']
    assert s.p2_returns == 1


def test_resume_profile_only_uses_back_then_returns_p2():
    s = Session(supported=True)
    s.kind = 'profile'
    assert theme.run_theme_recovery(s)
    assert [k for k, _, _ in s.clicks] == ['profile']
    assert s.p2_returns == 1


def test_supported_home_does_not_open_avatar():
    s = Session(supported=True)
    assert theme.run_theme_recovery(s)
    assert s.clicks == []


def test_slow_loading_supported_controls_do_not_change_theme():
    s = Session()
    s.supported_home = lambda frame: s.clock >= 2
    assert theme.run_theme_recovery(s)
    assert s.clicks == []


def test_unknown_game_page_and_reward_never_open_avatar():
    s = Session()
    s.kind = 'unknown'
    assert not theme.run_theme_recovery(s)
    s.kind = 'home'
    s.recognize_text = lambda frame: rows('home') + [row('恭喜获得', .4, .25)]
    assert not theme.run_theme_recovery(s)
    assert s.clicks == []


def test_selection_must_be_confirmed_before_pressing_confirm():
    s = Session(selection=False)
    assert not theme.run_theme_recovery(s)
    assert len(s.clicks) == 4
    assert s.kind == 'themes'


def test_modal_disappearing_before_input_does_not_click_underlying_page():
    s = Session()
    original = s.recognize_text
    def recognize(frame):
        result = original(frame)
        if s.kind == 'settings':
            s.kind = 'unknown'
        return result
    s.recognize_text = recognize
    assert not theme.run_theme_recovery(s)
    assert [k for k, _, _ in s.clicks] == ['home', 'profile']


def test_startup_recovery_precedes_permissive_game_page_and_is_bounded():
    pipeline = json.loads((ROOT/'assets/resource/pipeline/10_startup.json').read_text(encoding='utf-8'))
    for name in ['QJNN_StartAndEnterHome', 'QJNN_WaitForGameState', 'QJNN_UpdateWait']:
        targets = pipeline[name]['next']
        assert targets.index('QJNN_HomeThemeRecovery') < targets.index('QJNN_InGamePage')
    node = pipeline['QJNN_HomeThemeRecovery']
    assert node['max_hit'] == 1 and node['on_error'] == ['QJNN_SafeStop']
    assert 'QJNN_QjnnForeground' in node['all_of']


def test_formal_preflight_runs_theme_check_after_popup_handling(monkeypatch):
    import qjnn_common_popup as common
    calls = []
    monkeypatch.setattr(common, '_make_runtime_session', lambda _: object())
    monkeypatch.setattr(common, 'run_common_popup_preflight',
                        lambda *a, **kw: calls.append('popups') or True)
    monkeypatch.setattr(theme, 'ensure_home_theme', lambda _: calls.append('theme') or True)
    action = common.CommonPopupPreflightAction(SimpleNamespace(capture_once=lambda *a: None))
    assert action.run(object(), None)
    assert calls == ['popups', 'theme']


def test_theme_check_failure_blocks_original_task(monkeypatch):
    import qjnn_common_popup as common
    monkeypatch.setattr(common, '_make_runtime_session', lambda _: object())
    monkeypatch.setattr(common, 'run_common_popup_preflight', lambda *a, **kw: True)
    monkeypatch.setattr(theme, 'ensure_home_theme', lambda _: False)
    action = common.CommonPopupPreflightAction(SimpleNamespace(capture_once=lambda *a: None))
    assert not action.run(object(), None)


def test_runtime_fallback_recovers_theme_before_resuming_business(monkeypatch):
    import qjnn_common_popup as common
    s = Session()
    calls = []
    monkeypatch.setattr(theme, 'runtime_session', lambda _: s)
    monkeypatch.setattr(theme, 'run_theme_recovery', lambda session: calls.append(session) or True)
    assert common.CommonPopupRuntimeAction().run(object(), None)
    assert calls == [s]
    pipeline = json.loads((ROOT/'assets/resource/pipeline/88_common_popup.json').read_text(encoding='utf-8'))
    assert {'recognition': 'Custom', 'custom_recognition': 'qjnn_home_theme_needed'} in pipeline[
        'QJNN_CommonPopupRuntime']['any_of']


def test_business_subpage_is_not_treated_as_unfamiliar_home(monkeypatch):
    s = Session()
    s.kind = 'unknown'
    monkeypatch.setattr(theme, 'runtime_session', lambda _: s)
    monkeypatch.setattr(theme, 'run_theme_recovery', lambda _: (_ for _ in ()).throw(
        AssertionError('Business subpage must retain ownership')))
    assert theme.ensure_home_theme(object())
    assert s.clicks == []


def test_event_cover_keeps_ownership_of_visible_home_background():
    s = Session()
    items = rows('home') + [
        OcrItem('香甜奇遇', Rect(290, 460, 160, 25), .99),
        OcrItem('美妙心约', Rect(280, 820, 160, 25), .99),
        OcrItem('Happy', Rect(300, 630, 160, 25), .99)]
    assert theme.theme_surface(items, s.capture_frame()) == 'unknown'


def test_dec4_unfamiliar_theme_with_unreadable_footer_is_home():
    path = ROOT/'dist/MaaMiracleNikki/userdata/images/debug/gui/runtime-20261204-171116-78dcdd10.log'
    if not path.exists():
        import pytest
        pytest.skip('Private local failure trace absent')
    items = None
    for line in path.read_text(encoding='utf-8').splitlines():
        if '{' not in line:
            continue
        event = json.loads(line[line.index('{'):])
        details = event.get('details', {})
        if event.get('message') == 'Node.Recognition.Succeeded' and details.get('name') == 'QJNN_AgentOcrBase':
            items = [OcrItem(i['text'], Rect(*i['box']), i['score'])
                     for i in details['reco_details']['detail']['all']]
            break
    s = Session()
    frame = s.capture_frame()
    assert items and theme.home_toolbar_anchor_count(items, frame) == 0
    assert theme.theme_surface(items, frame) == 'home'
    assert theme.needs_theme_recovery(s, items, frame)
