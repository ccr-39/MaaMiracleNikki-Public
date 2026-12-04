"""Startup event calendar: OCR owns the page, a tiny badge owns each click."""
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from app_paths import RESOURCE_ROOT
from qjnn_alliance_click import alliance_business_click
from qjnn_alliance_commission import Rect
from qjnn_signin import SIGNIN_REWARD_TITLES

MAX_CLAIMS = 31
MAX_POLLS = 12
TIMEOUT = 240


def text(item):
    return ''.join(item.text.split())


def calendar_kind(items, frame):
    h, w = frame.shape[:2]
    labels = [text(i) for i in items if i.score >= .7
              and .05*w < i.box.center[0] < .95*w
              and .12*h < i.box.center[1] < .85*h]
    # The explanatory copy is stable; event dates and decorative flags are not.
    joined = ''.join(labels)
    if ('每日登录都能收到一份惊喜礼物' in joined
            and ('生日庆典' in joined or '美好祝福' in joined)):
        return 'grid'
    def anchor(label, score, left, top, right, bottom):
        return any(label in text(i) and i.score >= score
                   and left*w < i.box.center[0] < right*w
                   and top*h < i.box.center[1] < bottom*h for i in items)

    # Decorative flag lettering is unstable (e.g. 魔法 -> 魔江). The three
    # independent labels inside the modal remain readable on the failed frame.
    if (anchor('香甜奇', .7, .2, .27, .8, .48)
            and anchor('美妙心约', .9, .25, .55, .75, .75)
            and anchor('Happy', .9, .3, .43, .65, .58)):
        return 'cover'
    return None


@lru_cache(maxsize=2)
def badge_template(kind='cover'):
    filename = 'event_calendar_pending_badge.png' if kind == 'grid' else 'event_pending_badge.png'
    path = RESOURCE_ROOT / 'assets/resource/image/daily' / filename
    template = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if template is None:
        raise RuntimeError('活动感叹号小图缺失')
    return template


def pending_badges(frame, kind):
    """Search only inside the owned modal, excluding all HOME badges."""
    h, w = frame.shape[:2]
    normalized = cv2.resize(frame, (720, 1280))
    x1, y1, x2, y2 = ((500, 600, 665, 770) if kind == 'cover'
                       else (90, 465, 650, 1050))
    crop = normalized[y1:y2, x1:x2]
    candidates = []
    for template in ([badge_template('grid'), badge_template()] if kind == 'grid' else [badge_template()]):
        for scale in (.72, .82, .92, 1.0, 1.08):
            probe = cv2.resize(template, None, fx=scale, fy=scale)
            scores = cv2.matchTemplate(crop, probe, cv2.TM_CCOEFF_NORMED)
            for _ in range(MAX_CLAIMS):
                _, score, _, (x, y) = cv2.minMaxLoc(scores)
                if score < .82:
                    break
                ph, pw = probe.shape[:2]
                candidates.append((score, x1+x+pw//2, y1+y+ph//2))
                scores[max(0, y-ph//2):y+ph//2+1, max(0, x-pw//2):x+pw//2+1] = -1
    centers = []
    for _, x, y in sorted(candidates, reverse=True):
        if not any(abs(x-a) < 20 and abs(y-b) < 24 for a, b in centers):
            centers.append((x, y))
    return [(round(x*w/720), round(y*h/1280)) for x, y in sorted(centers, key=lambda p: (p[1], p[0]))]


@dataclass(frozen=True)
class CalendarSurface:
    kind: str
    target: Rect | None = None
    content_key: str = ''


def observe_calendar(session, *, enabled):
    frame = session.capture_frame()
    items = session.recognize_text(frame)
    h, w = frame.shape[:2]
    content = [i for i in items if i.score >= .8
               and .1*w < i.box.center[0] < .93*w and .18*h < i.box.center[1] < .87*h]
    if any(any(t in text(i) for t in ('购买', '充值', '支付', '消耗', '花费', '确认', '取消'))
           for i in content):
        return CalendarSurface('unknown'), frame
    if any(any(t in text(i) for t in SIGNIN_REWARD_TITLES) for i in content):
        # The heading owns dismissal. Item names and descriptions can change
        # during animation and must never be required to click a reward away.
        return CalendarSurface('reward', Rect(round(.43*w), round(.43*h),
                                              round(.14*w), round(.1*h))), frame
    kind = calendar_kind(items, frame)
    if kind is not None:
        if enabled:
            for x, y in pending_badges(frame, kind):
                # Click the corresponding gift cell, below/left of its badge.
                cell = Rect(round(x-.135*w), round(y+.008*h),
                            round(.12*w), round(.06*h))
                if kind == 'grid' and any('已领取' in text(i)
                        and cell.x <= i.box.center[0] <= cell.right
                        and cell.y <= i.box.center[1] <= cell.bottom for i in content):
                    continue
                return CalendarSurface(kind, cell), frame
        return CalendarSurface('close', Rect(round(.42*w), round(.087*h),
                                             round(.16*w), round(.025*h)), kind), frame
    return CalendarSurface('home' if session.is_home(frame) else 'unknown'), frame


def run_event_calendar(session, *, enabled, capture=None, log=print):
    deadline = session.monotonic() + TIMEOUT
    last_frame = None
    claims = rewards = 0
    closing = False

    def observe():
        nonlocal last_frame
        if session.monotonic() >= deadline:
            raise TimeoutError('限时活动日历长时间无进展')
        surface, last_frame = observe_calendar(session, enabled=enabled)
        if surface.kind == 'home' and not closing:
            return CalendarSurface('unknown')
        return surface

    def stable(a, b):
        return (a.kind == b.kind and a.content_key == b.content_key
                and a.target is not None and b.target is not None
                and all(abs(x-y) <= 3 for x, y in zip(
                    (a.target.x, a.target.y, a.target.width, a.target.height),
                    (b.target.x, b.target.y, b.target.width, b.target.height))))

    try:
        surface = observe()
        for _ in range(4*MAX_CLAIMS+MAX_POLLS):
            if surface.kind == 'home':
                session.sleep(.5)
                surface = observe()
                if surface.kind != 'home':
                    continue
                log(f'[EventCalendar] 已返回主页，领取 {claims} 个活动奖励。')
                return True
            if surface.kind == 'unknown':
                for _ in range(MAX_POLLS):
                    session.sleep(.5)
                    surface = observe()
                    if surface.kind != 'unknown':
                        break
                else:
                    raise RuntimeError('限时活动页面未确认')
                continue
            if surface.kind == 'grid' and claims >= MAX_CLAIMS:
                raise RuntimeError('活动领取次数达到上限')
            if surface.kind == 'reward' and rewards >= MAX_CLAIMS*3:
                raise RuntimeError('活动奖励弹窗次数达到上限')

            def confirm():
                first = observe()
                session.sleep(.5)
                second = observe()
                return second.target if stable(surface, first) and stable(first, second) else None

            if not alliance_business_click(session, *surface.target.center, confirm=confirm):
                surface = observe()
                continue
            if surface.kind == 'grid':
                claims += 1
                log(f'[EventCalendar] 领取第 {claims} 个带感叹号的格子。')
            elif surface.kind == 'reward':
                rewards += 1
            elif surface.kind == 'close':
                closing = True
            previous = surface
            session.sleep(.8)
            # Reward layers may have identical contents. Once the next frame
            # still shows a reward, dismiss it again within the bounded limit.
            # Gifts and covers must visibly change before another click.
            for _ in range(MAX_POLLS):
                surface = observe()
                if surface.kind != 'unknown' and (not stable(previous, surface)
                        or previous.kind == surface.kind == 'reward'):
                    # This is an inactivity timeout, not a total claim budget:
                    # dozens of gifts plus fresh OCR can exceed four minutes.
                    if not stable(previous, surface):
                        deadline = session.monotonic() + TIMEOUT
                    break
                session.sleep(.5)
            else:
                raise RuntimeError('活动点击后页面未变化')
        raise RuntimeError('限时活动处理步骤达到上限')
    except Exception as exc:
        log(f'[EventCalendar] SafeStop: {exc}')
        if capture is not None:
            capture('QJNN_EventCalendarFailure', last_frame)
        return False
