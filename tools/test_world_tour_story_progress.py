"""Long stories keep progressing; idle/unknown stories remain bounded."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_world_tour as tour
from qjnn_alliance_commission import OcrItem, Rect


def story_items(text='dialogue', *, active=True):
    return [OcrItem('自动播放Ⅱ' if active else '自动播放', Rect(550, 1510, 200, 30), .99),
            OcrItem('回顾', Rect(10, 1510, 100, 30), .99),
            OcrItem(text, Rect(150, 960, 500, 40), .99)]


class Session:
    def __init__(self, words=lambda t: 'dialogue'):
        self.now = 0.
        self.frame = np.zeros((1600, 900, 3), np.uint8)
        self.words = words
        self.clicks = []
    def monotonic(self): return self.now
    def sleep(self, seconds): self.now += seconds
    def capture_frame(self): return self.frame
    def recognize_text(self, frame): return story_items(self.words(self.now))
    def click(self, *point): self.clicks.append(point)


def setup_wait(monkeypatch, session, state):
    monkeypatch.setattr(tour, 'detect_common_safe_popup', lambda *a: NS(kind=tour.CommonPopupKind.NONE))
    monkeypatch.setattr(tour, 'detect_world_tour_state', lambda *a:
        tour.WorldTourSnapshot(state(session.now)))


@pytest.mark.parametrize('ending', [tour.WorldTourState.EVENT_COLLECTED,
                                   tour.WorldTourState.REWARD,
                                   tour.WorldTourState.INTRO_PROMPT,
                                   tour.WorldTourState.STORY,
                                   tour.WorldTourState.SPOT_ACTIVE,
                                   tour.WorldTourState.CITY_ACTIVE])
def test_story_longer_than_one_minute_hands_off_to_existing_overlay_logic(monkeypatch, ending):
    session = Session(lambda t: f'line{int(t/10)}')
    setup_wait(monkeypatch, session, lambda t:
        ending if t >= 125 else tour.WorldTourState.STORY_AUTO_PLAY)
    result, reason, _ = tour._wait_story_auto_play(session, loading_classifier=lambda *a: False)
    assert reason is None
    assert result[2].state is ending
    assert session.now >= 125
    assert session.clicks == []
    if ending is tour.WorldTourState.SPOT_ACTIVE:
        assert session.now >= 125.5


def test_unchanged_dialogue_times_out_even_if_background_or_footer_animates(monkeypatch):
    session = Session()
    setup_wait(monkeypatch, session, lambda t: tour.WorldTourState.STORY_AUTO_PLAY)
    result, reason, _ = tour._wait_story_auto_play(session, loading_classifier=lambda *a: False)
    assert result is None and reason == 'story_auto_play_stalled'
    assert 60 <= session.now <= 61
    assert session.clicks == []


def test_single_frame_ocr_noise_does_not_renew_progress(monkeypatch):
    session = Session(lambda t: f'noise{t}' if int(t*2) % 4 == 2 else 'dialogue')
    setup_wait(monkeypatch, session, lambda t: tour.WorldTourState.STORY_AUTO_PLAY)
    result, reason, _ = tour._wait_story_auto_play(session, loading_classifier=lambda *a: False)
    assert result is None and reason == 'story_auto_play_stalled'
    assert session.now <= 61


def test_unknown_or_loading_frames_cannot_renew_dialogue_clock(monkeypatch):
    session = Session(lambda t: f'line{int(t/2)}')
    setup_wait(monkeypatch, session, lambda t: tour.WorldTourState.STORY_AUTO_PLAY)
    result, reason, _ = tour._wait_story_auto_play(session, loading_classifier=lambda *a: True)
    assert result is None and reason == 'story_auto_play_stalled'
    assert session.now == 60


def test_continually_changing_dialogue_still_has_total_time_limit(monkeypatch):
    monkeypatch.setattr(tour, 'STORY_AUTO_PLAY_MAX_SECONDS', 80.)
    session = Session(lambda t: f'line{int(t/5)}')
    setup_wait(monkeypatch, session, lambda t: tour.WorldTourState.STORY_AUTO_PLAY)
    result, reason, _ = tour._wait_story_auto_play(session, loading_classifier=lambda *a: False)
    assert result is None and reason == 'story_auto_play_timeout'
    assert session.now == 80


@pytest.mark.parametrize('active', [True, False])
def test_pause_icon_is_recognized_as_playing_without_dialogue_content_dependency(active):
    session = Session()
    found = tour.detect_world_tour_state(story_items('arbitrary line', active=active), session.frame)
    assert found.state is tour.WorldTourState.STORY_AUTO_PLAY
    assert found.auto_play_active is active


@pytest.mark.parametrize('active, clicks', [(True, 0), (False, 1)])
def test_resume_never_toggles_already_active_playback_and_keeps_recovery_protected(monkeypatch, active, clicks):
    session = Session()
    flags = []
    monkeypatch.setattr(tour, 'detect_home_page', lambda _: NS(page='Unknown'))
    monkeypatch.setattr(tour, 'detect_common_safe_popup', lambda *a: NS(kind=tour.CommonPopupKind.NONE))
    monkeypatch.setattr(tour, 'detect_world_tour_state', lambda *a:
        tour.WorldTourSnapshot(tour.WorldTourState.STORY_AUTO_PLAY, Rect(550, 1510, 200, 30), active))
    monkeypatch.setattr(tour, '_wait_story_auto_play', lambda *a, **kw:
        (None, 'story_auto_play_stalled', session.frame))
    result = tour.run_world_tour(session, loading_classifier=lambda *a: False,
        capture=lambda *a: None, log=lambda _: None, story_auto_play_guard=flags.append)
    assert result.reason == 'story_auto_play_stalled'
    assert len(session.clicks) == clicks
    assert flags == [True]
