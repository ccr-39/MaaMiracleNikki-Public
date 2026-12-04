"""Reward OCR reuse must not survive a fresh capture or suppress fallback."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
from qjnn_alliance_commission import OcrItem, Rect
from qjnn_reward import attach_reward_recognition


def make_session(rows):
    frame = np.zeros((1280, 720, 3), np.uint8)
    calls = []
    def recognize(name, image):
        calls.append(name)
        return NS(hit=True, best_result=NS(box=[300, 1000, 80, 30]))
    session = NS(capture_frame=lambda: frame, recognize_text=lambda _: list(rows))
    attach_reward_recognition(NS(run_recognition=recognize), session)
    return session, calls


def test_visible_control_reuses_full_ocr_without_running_node_again():
    box = Rect(300, 1000, 80, 30)
    session, calls = make_session([OcrItem('确定', box, .99)])
    frame = session.capture_frame()
    session.recognize_text(frame)
    assert session.recognize_node('QJNN_MailRewardConfirm', frame) == box
    assert calls == []


def test_missing_control_retains_fallback_and_reuses_it_within_frame():
    session, calls = make_session([])
    frame = session.capture_frame()
    session.recognize_text(frame)
    for _ in range(2):
        assert session.recognize_node('QJNN_MailRewardConfirm', frame) == Rect(300, 1000, 80, 30)
    assert calls == ['QJNN_MailRewardConfirm']


def test_reused_controller_array_never_reuses_previous_frame_control():
    rows = [OcrItem('确定', Rect(300, 1000, 80, 30), .99)]
    session, calls = make_session(rows)
    frame = session.capture_frame()
    session.recognize_text(frame)
    assert session.recognize_node('QJNN_MailRewardConfirm', frame) is not None
    rows.clear()
    assert session.capture_frame() is frame
    # Even before new full-screen OCR, this capture must use a fresh node pass.
    session.recognize_node('QJNN_MailRewardConfirm', frame)
    assert calls == ['QJNN_MailRewardConfirm']


def test_ambiguous_full_ocr_never_authorizes_a_control():
    session, calls = make_session([OcrItem('确定', Rect(x, 1000, 80, 30), .99) for x in (100, 300)])
    frame = session.capture_frame()
    session.recognize_text(frame)
    assert session.recognize_node('QJNN_MailRewardConfirm', frame) is None
    assert calls == []
