"""Recover an unsupported HOME theme through the player's theme settings."""
import re

from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from qjnn_alliance_commission import Rect
from qjnn_common_popup import _make_runtime_session
from qjnn_home_room_entry import home_toolbar_anchor_count


THEME = '浅空悠歌主题'


def label(items, frame, expected, roi=(0, 0, 1, 1)):
    h, w = frame.shape[:2]
    left, top, right, bottom = roi
    hits = [i.box for i in items if i.score >= .7
            and ''.join(i.text.split()) == expected
            and left*w <= i.box.center[0] <= right*w
            and top*h <= i.box.center[1] <= bottom*h]
    return hits[0] if len(hits) == 1 else None


def region(frame, x, y, width, height):
    h, w = frame.shape[:2]
    return Rect(round(x*w), round(y*h), round(width*w), round(height*h))


def theme_surface(items, frame):
    if (label(items, frame, '选择界面主题', (.2, .1, .8, .25))
            and label(items, frame, THEME, (.1, .25, .4, .4))):
        return 'themes'
    if (label(items, frame, '更换界面主题', (.5, .05, .9, .2))
            and label(items, frame, '游戏修复', (.1, .12, .5, .3))
            and label(items, frame, '兑换码', (.5, .12, .9, .3))):
        return 'settings'
    # Modal contents take priority over profile text visible underneath.
    if (any('我的最爱套装' in ''.join(i.text.split()) for i in items if i.score >= .7)
            and any('我的技能' in ''.join(i.text.split()) for i in items if i.score >= .7)
            and label(items, frame, '设置', (.8, .05, 1, .18))):
        return 'profile'
    from qjnn_event_calendar import calendar_kind
    if calendar_kind(items, frame) is not None:
        return 'unknown'
    h, w = frame.shape[:2]
    stamina = any(i.score >= .8 and re.fullmatch(r'\d+/\d+', ''.join(i.text.split()))
                  and .1*w < i.box.center[0] < .6*w and i.box.center[1] < .08*h for i in items)
    # A loaded HOME has multiple footer entries and the top resource bar.
    # Reward, event and other modal headings must never authorize avatar input.
    overlays = ('恭喜获得', '获得奖励', '每日登录', '确定', '确认', '取消', '选择界面主题')
    home_entries = {'签到', '搭配师联盟', '搭配竞技场', '搭配评选赛', '谜之屋', '心愿之门', '邮箱', '织梦人学会'}
    visible_entries = {''.join(i.text.split()) for i in items if i.score >= .8
                       and .1*h < i.box.center[1] < .88*h}
    journey = (label(items, frame, '开始', (.7, .8, 1, 1))
               and label(items, frame, '旅程', (.7, .8, 1, 1)))
    home_layout = (home_toolbar_anchor_count(items, frame) >= 3
                   or journey and len(home_entries & visible_entries) >= 3)
    if (stamina and home_layout
            and not any(any(t in ''.join(i.text.split()) for t in overlays)
                        for i in items if i.score >= .6)):
        return 'home'
    return 'unknown'


def first_theme_selected(frame):
    """The red selection outline must enclose the first theme, not its badge."""
    import cv2
    import numpy as np
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    red = ((hsv[:, :, 0] < 12) | (hsv[:, :, 0] > 170)) & (hsv[:, :, 1] > 90) & (hsv[:, :, 2] > 130)
    crop = red[round(.22*h):round(.39*h), round(.12*w):round(.38*w)]
    # The acquired badge is much shorter than either vertical outline edge.
    return bool(crop.size and np.max(np.sum(crop, axis=0)) >= .095*h)


def run_theme_recovery(session, *, log=print, timeout=90):
    deadline = session.monotonic() + timeout

    def observe():
        frame = session.capture_frame()
        items = session.recognize_text(frame)
        return theme_surface(items, frame), frame, items

    def step(expected, selector):
        # Re-read both page and target immediately before each submitted click.
        for _ in range(20):
            if session.monotonic() >= deadline:
                return False
            kind, frame, items = observe()
            if kind == expected:
                target = selector(items, frame)
                if target is not None:
                    session.sleep(.5)
                    kind2, fresh, rows = observe()
                    target2 = selector(rows, fresh) if kind2 == expected else None
                    if target2 is not None:
                        return session.click(*target2.center) is not False
            session.sleep(.4)
        return False

    kind, frame, _ = observe()
    if kind not in {'home', 'profile', 'settings', 'themes'}:
        return False
    # Loading controls get a chance to settle before changing a preference.
    for _ in range(3 if kind == 'home' else 0):
        if session.supported_home(frame):
            return True
        session.sleep(1)
        kind, frame, _ = observe()
        if kind != 'home':
            return False
    log('[HomeTheme] 主页入口未识别，切换到浅空悠歌主题。')
    steps = [
        ('home', lambda i, f: region(f, .025, .015, .11, .065)),
        ('profile', lambda i, f: label(i, f, '设置', (.8, .05, 1, .18))),
        ('settings', lambda i, f: label(i, f, '更换界面主题', (.5, .05, .9, .2))),
        ('themes', lambda i, f: label(i, f, THEME, (.1, .25, .4, .4))),
        ('themes', lambda i, f: label(i, f, '确定', (.5, .7, .85, .9))
         if first_theme_selected(f) else None),
        # After confirmation the theme dialog returns to settings. The success
        # toast is brief; the returned settings and final HOME are the evidence.
        ('settings', lambda i, f: region(f, .01, .45, .04, .1)),
        ('profile', lambda i, f: region(f, .04, .01, .1, .065)),
    ]
    # Resume a theme change interrupted inside its menu instead of waiting
    # for HOME behind the modal or opening the avatar a second time.
    start = {'home': 0, 'profile': 6, 'settings': 5, 'themes': 3}[kind]
    steps = steps[start:]
    for expected, selector in steps:
        if not step(expected, selector):
            log(f'[HomeTheme] 无法确认主题切换步骤：{expected}')
            return False
        session.sleep(.7)
    stable = 0
    for _ in range(20):
        if session.monotonic() >= deadline:
            return False
        kind, frame, _ = observe()
        stable = stable+1 if kind == 'home' and session.supported_home(frame) else 0
        if stable >= 2:
            log('[HomeTheme] 浅空悠歌主页已确认，继续任务。')
            return session.home_p2() if hasattr(session, 'home_p2') else True
        session.sleep(.4)
    return False


def runtime_session(context):
    session = _make_runtime_session(context)
    def supported(frame):
        result = context.run_recognition('QJNN_HomeScreenTemplateGate', frame)
        return bool(result is not None and result.hit)
    session.supported_home = supported
    def home_p2():
        from types import SimpleNamespace
        from qjnn_home_navigation import HomeNavigateAction
        return HomeNavigateAction().run(context, SimpleNamespace(
            custom_action_param='{"target_page":"P2"}'))
    session.home_p2 = home_p2
    return session


def needs_theme_recovery(session, items, frame):
    kind = theme_surface(items, frame)
    return kind in {'profile', 'settings', 'themes'} or (
        kind == 'home' and not session.supported_home(frame))


def ensure_home_theme(context):
    """Shared by every formal task; business pages continue without clicks."""
    session = runtime_session(context)
    frame = session.capture_frame()
    items = session.recognize_text(frame)
    return (run_theme_recovery(session) if needs_theme_recovery(session, items, frame)
            else True)


class HomeThemeNeededRecognition(CustomRecognition):
    def analyze(self, context, argv):
        session = runtime_session(context)
        items = session.recognize_text(argv.image)
        needed = needs_theme_recovery(session, items, argv.image)
        return CustomRecognition.AnalyzeResult(box=[0, 0, 1, 1] if needed else None,
                                              detail={'theme_recovery_needed': needed})


class HomeThemeRecoveryAction(CustomAction):
    allow_back_to_home_recovery = False

    def run(self, context, argv):
        try:
            return run_theme_recovery(runtime_session(context))
        except Exception as exc:
            print(f'[HomeTheme] 切换失败：{exc}')
            return False
