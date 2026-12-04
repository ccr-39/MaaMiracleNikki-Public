"""Achievement dismissal uses the outside area, including on scaled screens."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
from qjnn_alliance_commission import OcrItem, Rect
import qjnn_common_popup as popup


@pytest.mark.parametrize('width,height', [(720, 1280), (900, 1600), (1080, 1920)])
def test_achievement_click_is_outside_card_and_share(width, height):
    frame = np.full((height, width, 3), 240, np.uint8)
    scale = width / 720
    title = Rect(*(round(v * scale) for v in (176, 392, 235, 46)))
    share = Rect(*(round(v * scale) for v in (530, 660, 100, 35)))
    items = [OcrItem('新成就达成', title, .99), OcrItem('分享', share, .99)]
    found = popup.detect_common_safe_popup(frame, items)
    assert found.kind is popup.CommonPopupKind.ACHIEVEMENT
    assert popup.validate_common_popup_geometry(found)
    clicks = []
    guard = popup.CommonPopupGuard(capture=lambda *a: True, log=lambda _: None)
    assert guard.inspect_and_handle(frame, items, lambda *p: clicks.append(p))
    x, y = clicks[0]
    assert (x, y) == (round(360 * scale), round(780 * scale))
    assert not popup.rects_intersect((x, y, 1, 1), found.popup_rect)
    assert not popup.rects_intersect((x, y, 1, 1), found.share_forbidden_rect)
    assert not popup.rects_intersect((x, y, 1, 1), popup._box_tuple(share))
    assert y < round(900 * scale)  # Above stage clear/story actions.


def test_old_card_body_target_is_rejected():
    from dataclasses import replace
    frame = np.full((1280, 720, 3), 240, np.uint8)
    found = popup.detect_common_safe_popup(frame, [
        OcrItem('新成就达成', Rect(176, 392, 235, 46), .99)])
    assert not popup.validate_common_popup_geometry(
        replace(found, safe_rect=(120, 570, 200, 45)))
