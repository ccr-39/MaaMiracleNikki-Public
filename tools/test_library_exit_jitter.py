from pathlib import Path
import sys
from types import SimpleNamespace as NS
import numpy as np
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'agent')]
import qjnn_library_three as lib
from qjnn_alliance_commission import OcrItem,Rect

@pytest.mark.parametrize('blocked', ['none','modal','reward','arrow','unknown'])
def test_completed_library_exit_ignores_purchase_ocr_but_checks_surface(monkeypatch,tmp_path,blocked):
    frame=np.zeros((1280,720,3),np.uint8)
    rows=[OcrItem('图书馆',Rect(280,90,140,30),.99),
          OcrItem('我的藏书',Rect(310,595,100,30),.99)]
    if blocked=='modal':rows.append(OcrItem('确定',Rect(400,600,80,40),.99))
    monkeypatch.setattr(lib,'find_library_page',lambda *a: None if blocked=='unknown' else Rect(280,90,140,30))
    monkeypatch.setattr(lib,'find_reward_popup',lambda *a: Rect(1,1,2,2) if blocked=='reward' else None)
    monkeypatch.setattr(lib,'detect_common_safe_popup',lambda *a:NS(kind=lib.CommonPopupKind.NONE))
    final=lib.State(None,8800,126382,Rect(148,428,120,32),True)
    monkeypatch.setattr(lib,'settled',lambda session:final)
    # Price OCR jitters to unknown after completion. No payment state should
    # be needed for a Back input, and no journal should be opened.
    monkeypatch.setattr(lib,'state',lambda *a:None)
    monkeypatch.setattr(lib,'_retry_snapshot',lambda *a:True)
    clicks=[]
    session=NS(capture_frame=lambda:frame,recognize_text=lambda f:rows,
               sleep=lambda s:None,back_arrow_score=lambda f:0 if blocked=='arrow' else .99,
               click=lambda *p:clicks.append(p))
    result=lib.run_library_three(session,record_path=tmp_path/'unused.json',log=lambda _:None)
    assert result.success == (blocked=='none')
    assert clicks == ([(56,52)] if blocked=='none' else [])
    assert not (tmp_path/'unused.json').exists()
