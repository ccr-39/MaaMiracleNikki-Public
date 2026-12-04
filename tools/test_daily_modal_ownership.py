"""Regression cases from the home/theme/shop failures; no game or device I/O."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
from qjnn_alliance_commission import OcrItem, Rect
import qjnn_common_popup as popup
import qjnn_clothes_shop as shop
import qjnn_stamina_daily as stamina
import qjnn_home_life_bits as home


def item(text, box=(260, 500, 360, 40)):
    return OcrItem(text, Rect(*box), .99)


@pytest.mark.parametrize('label', ['确定', '确认'])
@pytest.mark.parametrize('cancel', [True, False])
def test_unknown_modal_uses_cancel_before_confirm(label, cancel):
    frame = np.zeros((1600, 900, 3), np.uint8)
    items = [item(label, (530, 900, 100, 50)), item('陌生提示')]
    if cancel:
        items.append(item('取消', (180, 900, 100, 50)))
    clicks = []
    guard = popup.CommonPopupGuard(log=lambda _: None)
    assert guard.inspect_and_handle(frame, items, lambda *p: clicks.append(p))
    assert clicks == [items[-1].box.center if cancel else items[0].box.center]


@pytest.mark.parametrize('lines', [
    ['自定义主题', '任意第一行', '任意第二行'],
    ['接下来将花费8小时进行清扫房间', '结束前不能取消，确认选择吗？'],
    ['请确认购买的数量'], ['请确认购实的数量'],
    ['是否要前往该城市开始旅行'], ['确定要提交这些物品吗'],
])
def test_known_business_modals_are_never_preempted(lines):
    frame = np.full((1600, 900, 3), 240, np.uint8)
    items = [item(text) for text in lines]
    items += [item('确定', (530, 900, 100, 50)), item('取消', (180, 900, 100, 50))]
    assert popup.detect_common_safe_popup(frame, items).kind is popup.CommonPopupKind.NONE


@pytest.mark.parametrize('names', [[], ['改名了', '体力之外的任意名称']])
def test_stamina_theme_selects_second_radio_without_names(monkeypatch, names):
    import cv2
    frame = np.zeros((1600, 900, 3), np.uint8)
    items = [item('自定义主题', (300, 380, 220, 40)),
             item('确定', (530, 920, 100, 50)), item('取消', (180, 920, 100, 50))]
    items += [item(name, (270, 490 + index * 100, 300, 40)) for index, name in enumerate(names)]
    # Deliberately unordered detections: row position, not OCR name or input order.
    monkeypatch.setattr(cv2, 'HoughCircles', lambda *a, **k:
                        np.array([[[30, 140, 15], [30, 40, 15]]], dtype=np.float32))
    radio, confirm, selected = stamina.theme_dialog(items, frame)
    assert radio.center == (205, 590)
    assert confirm.center == (580, 945)
    assert not selected
    session = NS(capture_frame=lambda: frame.copy(), recognize_text=lambda _: items,
                 monotonic=lambda: 0., sleep=lambda _: None,
                 click=lambda *p: pytest.fail('theme must stay owned by stamina'))
    assert stamina._poll(session, stamina.theme_dialog)[2][0] == radio


def test_home_eight_hour_confirmation_reaches_business_detector():
    frame = np.zeros((1600, 900, 3), np.uint8)
    items = [item('接下来将花费8小时进行清扫房间'),
             item('结束前不能取消，确认选择吗？', (260, 560, 380, 40)),
             item('取消', (180, 900, 100, 50)), item('确定', (530, 900, 100, 50))]
    found = home.detect_home_life_bits_state(items, frame)
    assert found.state is home.HomeLifeBitsState.LIFE_BITS_CONFIRM


def test_purchase_fading_typo_modal_is_observed_without_second_click():
    frame = np.zeros((1600, 900, 3), np.uint8)
    fading = [item('请确认购实的数量', (270, 770, 300, 40)),
              item('确定', (530, 1060, 100, 50))]
    receipt = [item('购买成功！')]
    now = [0.]
    session = NS(capture_frame=lambda: frame.copy(),
                 recognize_text=lambda _: fading if now[0] < 1 else receipt,
                 monotonic=lambda: now[0],
                 sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
                 click=lambda *p: pytest.fail('purchase must never be submitted twice'))
    assert shop.quantity_dialog_visible(fading, frame)
    assert shop._wait_purchase_committed(session)
    assert now[0] >= 1


def test_return_accepts_store_after_product_selection_changed():
    frame = np.zeros((1600, 900, 3), np.uint8)
    items = [item('服装店', (330, 50, 200, 50)),
             item('潮流前沿', (500, 180, 200, 40)),
             item('立即购买', (600, 680, 180, 50))]
    assert not shop.is_store_page(items, frame)
    assert shop._known_return_page(items, frame)
