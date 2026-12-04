"""Mailbox decorations must not interrupt friend-tab navigation."""
from pathlib import Path
from types import SimpleNamespace as NS
import json
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'agent')]
import qjnn_friend_mail as mail
from qjnn_alliance_commission import OcrItem, Rect
from test_mail_home_dispatch import recognition, capture


def item(text, x, y, w, h):
    return OcrItem(text, Rect(x, y, w, h), .999)


@pytest.mark.parametrize('title', ['邮箱', '一邮箱', '三邮箱'])
def test_title_variants_only_match_inside_title_roi(title):
    frame = np.zeros((1280, 720, 3), np.uint8)
    assert mail.find([item(title, 275, 204, 133, 37)], frame, '邮箱')
    assert mail.find([item(title, 275, 500, 133, 37)], frame, '邮箱') is None


@pytest.mark.parametrize('title', ['我的邮箱', '邮箱奖励', '二邮箱', '一邮箱三'])
def test_arbitrary_mail_mentions_do_not_match_title(title):
    assert mail.find([item(title, 275, 204, 133, 37)],
                     np.zeros((1280, 720, 3), np.uint8), '邮箱') is None


def test_home_entry_is_distinct_from_modal_title():
    frame = np.zeros((1280, 720, 3), np.uint8)
    entry = item('邮箱', 29, 476, 55, 32)
    title = item('邮箱', 275, 204, 133, 37)
    assert mail.find_home_mail_entry([entry], frame).center == entry.box.center
    assert mail.find([entry], frame, '邮箱') is None
    assert mail.find_home_mail_entry([title], frame) is None
    assert mail.find_home_mail_entry([entry, entry], frame) is None


def test_decorated_title_confidence_does_not_weaken_action_control_threshold():
    frame = np.zeros((1280, 720, 3), np.uint8)
    title = OcrItem('一邮箱', Rect(276, 204, 132, 37), .838990)
    tab = OcrItem('好友邮件', Rect(471, 265, 98, 28), .838990)
    assert mail.find([title], frame, '邮箱') is not None
    assert mail.find([tab], frame, '好友邮件') is None


def test_home_entry_claim_flow_reaches_mailbox_and_closes_empty_friend_mail(monkeypatch):
    monkeypatch.setattr(mail, 'detect_common_safe_popup', lambda *a:
                        NS(kind=mail.CommonPopupKind.NONE))
    class Session:
        state = 'home'
        frame = np.zeros((1280, 720, 3), np.uint8)
        def __init__(self): self.clicks = []
        def capture_frame(self): return self.frame
        def recognize_text(self, frame):
            if self.state == 'home': return [item('邮箱', 29, 476, 55, 32)]
            return [item('邮箱', 275, 204, 133, 37),
                    item('系统邮件', 311, 265, 95, 29),
                    item('好友邮件', 471, 265, 96, 28),
                    item('暂无未领取邮件', 240, 500, 180, 32)]
        def home(self, frame): return self.state == 'home'
        def home_p2(self): return self.home(self.frame)
        def ready(self, frame): return self.state == 'friend'
        def sleep(self, seconds): pass
        def click(self, x, y):
            self.clicks.append((x, y))
            if len(self.clicks) == 1:
                assert 29 <= x <= 84 and 476 <= y <= 508
                self.state = 'system'
            elif len(self.clicks) == 2: self.state = 'friend'
            else: self.state = 'home'
            return True
    session = Session()
    assert mail.run_friend_mail(session)
    assert len(session.clicks) == 3


def test_real_failed_mailbox_panel_is_recognized(recognition):
    frame = capture('mail_failure_001.png')
    assert recognition('QJNN_MailPageTitle', frame)
    assert not recognition('QJNN_MailHomeScreen', frame)


def test_real_failed_friend_tab_preclick_trace_recovers(monkeypatch):
    path = ROOT / 'dist/MaaMiracleNikki/userdata/images/debug/gui/runtime-20261117-192425-ea90df34.log'
    if not path.exists():
        pytest.skip('Private local runtime trace absent')
    snapshots = []
    active = False
    for line in path.read_text(encoding='utf-8').splitlines():
        if '{' not in line:
            continue
        event = json.loads(line[line.index('{'):])
        d = event.get('details', {})
        if event.get('message') == 'Node.Action.Starting' and d.get('name') == 'QJNN_FriendMail':
            active = True
        if active and event.get('message') == 'Node.Action.Failed' and d.get('name') == 'QJNN_FriendMail':
            break
        if active and event.get('message') == 'Node.Recognition.Succeeded' and d.get('name') == 'QJNN_AgentOcrBase':
            snapshots.append([OcrItem(i['text'], Rect(*i['box']), i['score'])
                              for i in d['reco_details']['detail']['all']])
    assert len(snapshots) == 5
    monkeypatch.setattr(mail, 'detect_common_safe_popup', lambda *a:
                        NS(kind=mail.CommonPopupKind.NONE))
    class Session:
        frame = np.zeros((1280, 720, 3), np.uint8)
        state = 'system'
        reads = 0
        clicks = []
        def capture_frame(self): return self.frame
        def recognize_text(self, frame):
            if self.state == 'system':
                values = snapshots[min(self.reads, len(snapshots)-1)]
                self.reads += 1
                return values
            if self.state == 'friend':
                return [item('一邮箱', 276, 204, 132, 37),
                        item('系统邮件', 311, 265, 95, 29),
                        item('好友邮件', 471, 265, 96, 28),
                        item('暂无未领取邮件', 240, 500, 180, 32)]
            return []
        def ready(self, frame): return self.state == 'friend'
        def home(self, frame): return self.state == 'home'
        def home_p2(self): return self.state == 'home'
        def sleep(self, seconds): pass
        def click(self, x, y):
            self.clicks.append((x, y))
            if self.state == 'system':
                assert 471 <= x <= 567 and 265 <= y <= 293
                self.state = 'friend'
            else:
                assert self.state == 'friend' and 120 <= y <= 168
                self.state = 'home'
            return True
    session = Session()
    assert mail.run_friend_mail(session)
    # Empty friend mail needs only tab navigation and closing the panel.
    assert len(session.clicks) == 2
