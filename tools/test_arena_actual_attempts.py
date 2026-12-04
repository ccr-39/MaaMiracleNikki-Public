"""Arena runs use the visible remaining count, independent of account quota."""
from pathlib import Path
from types import SimpleNamespace
import sys

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'agent')]
import qjnn_arena as arena
from qjnn_alliance_commission import OcrItem, Rect


@pytest.mark.parametrize('remaining,total', [(0, 5), (5, 5), (10, 10), (0, 10), (7, 10), (12, 20)])
def test_reads_actual_remaining_count(remaining, total):
    frame = np.zeros((1280, 720, 3), np.uint8)
    items = [OcrItem(f'今日剩余次数：{remaining}/{total}', Rect(420, 1213, 251, 28), .99)]
    assert arena.parse_arena_remaining(items, frame) == remaining


@pytest.mark.parametrize('quota', [0, 5, 10, 12])
def test_challenges_until_zero_without_five_battle_cap(monkeypatch, quota):
    frame = np.zeros((1280, 720, 3), np.uint8)
    remaining = [quota]
    clicks = []
    def home():
        return arena.ArenaHomeState(Rect(220, 22, 270, 56), Rect(267, 1041, 180, 52), remaining[0])
    session = SimpleNamespace(click=lambda *p: clicks.append(p), sleep=lambda _: None)
    recovery = SimpleNamespace(state=arena.ArenaEntryState(arena.ArenaEntryKind.ARENA_HOME, home()), frame=frame)
    monkeypatch.setattr(arena, 'detect_entry_state', lambda *a, **kw: recovery)
    monkeypatch.setattr(arena, '_poll_snapshot', lambda *a, **kw: (frame, [], Rect(500, 1000, 100, 50)))
    def rewards(*a, **kw):
        remaining[0] -= 1
        return frame, home(), 1
    monkeypatch.setattr(arena, 'process_arena_rewards', rewards)
    def exit_home(session, frame, final_home, **kw):
        assert final_home.remaining == 0
        return arena.ArenaResult(True, 0, kw['battles'], 'completed')
    monkeypatch.setattr(arena, '_exit_arena_from_confirmed_home', exit_home)
    result = arena.run_arena_daily(session, log=lambda _: None)
    assert result.success and result.remaining == 0 and result.battles == quota
    assert len(clicks) == quota * 2


def test_unchanged_count_does_not_allow_another_challenge(monkeypatch):
    frame = np.zeros((1280, 720, 3), np.uint8)
    home = arena.ArenaHomeState(Rect(220, 22, 270, 56), Rect(267, 1041, 180, 52), 10)
    monkeypatch.setattr(arena, '_poll_snapshot', lambda *a, **kw: None)
    assert arena.wait_for_decreased_remaining(SimpleNamespace(), 10, frame, home, log=lambda _: None) is None
