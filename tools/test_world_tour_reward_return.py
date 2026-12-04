"""Event results may return directly to the active city's overview."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import numpy as np
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'agent')]
import qjnn_world_tour as tour
from qjnn_alliance_commission import OcrItem,Rect


def rows(values):
    return [OcrItem(label,Rect(*box),.99) for label,box in values]


@pytest.mark.parametrize('result',['reward','event','intro','story'])
@pytest.mark.parametrize('active',[True,False])
def test_result_returns_to_city_with_fresh_active_confirmation(monkeypatch,result,active):
    frames=[np.full((1600,900,3),i,np.uint8) for i in range(3)]
    overlays=rows([('恭喜获得',(300,350,200,50))] if result=='reward' else
                  [('新事件!',(320,560,120,40)),('收藏',(500,650,140,50))])
    original_detect = tour.detect_world_tour_state
    if result in {'intro', 'story'}:
        monkeypatch.setattr(tour, 'detect_world_tour_state', lambda items, frame:
            tour.WorldTourSnapshot(tour.WorldTourState.INTRO_PROMPT if result == 'intro'
                                   else tour.WorldTourState.STORY)
            if frame is frames[0] else original_detect(items, frame))
    city=rows([('城市导览',(300,410,200,50)),('当前位置',(450,1140,160,40)),
               ('正在景点某桥游览中',(460,1190,350,40)),
               ('游览剩余时间：',(460,1270,200,30)),('05:59:43',(460,1310,160,30))])
    if not active:city=[i for i in city if '正在景点' not in i.text]
    class Session:
        index=0
        now=0.
        def __init__(self):self.clicks=[];self.city_observations=0
        def capture_frame(self):return frames[self.index]
        def recognize_text(self,frame):
            if self.index==1:self.city_observations+=1
            return [overlays,city,[]][self.index]
        def click(self,*point):
            self.clicks.append(point);self.index+=1;return True
        def sleep(self,seconds):self.now+=seconds
        def monotonic(self):return self.now
    monkeypatch.setattr(tour,'detect_home_page',lambda image:NS(page='P1' if image is frames[2] else 'Unknown'))
    monkeypatch.setattr(tour,'detect_common_safe_popup',lambda *a:NS(kind=tour.CommonPopupKind.NONE,matched=False))
    session=Session()
    outcome=tour.run_world_tour(session,capture=lambda *a:None,log=lambda _:None,
                                loading_classifier=lambda *a:False)
    assert outcome.success is active
    expected=[tour.scaled_rect(tour.OVERLAY_OUTSIDE_SAFE_RECT,frames[0]).center]
    if active:expected.append(tour.scaled_rect(tour.BACK_SAFE_RECT,frames[1]).center)
    assert session.clicks==expected
    if active:assert session.city_observations>=4
