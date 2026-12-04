"""Shared task-boundary recovery from a positively identified emulator HOME."""
import time

MAX_APP_RESTARTS = 3
DESKTOP_WAIT_SECONDS = 20.0


def execute_with_crash_recovery(entry, *, run_task, start_game, reconnect,
                                foreground, launcher, on_restarted=lambda: None,
                                cancelled=lambda: False, sleep=time.sleep,
                                monotonic=time.monotonic, log=print):
    """Keep task checkpoints/options; never replay the interrupted input.

    Recovery runs after native callbacks finish, outside the failed Pipeline.
    Unknown foreground, an unrelated app, and business failures inside the game
    cannot authorize a relaunch. Startup owns loading/login/HOME verification.
    """
    def desktop_confirmed():
        deadline = monotonic() + DESKTOP_WAIT_SECONDS
        home = None
        observations = 0
        while monotonic() < deadline and not cancelled():
            home = home or launcher()
            if not home:
                sleep(.5)
                continue
            package = foreground()
            if package == home:
                observations += 1
                if observations >= 2:
                    return True
            elif package is not None:
                return False
            else:
                observations = 0
            sleep(.5)
        return False

    if cancelled():
        return 130
    result = run_task()
    for attempt in range(1, MAX_APP_RESTARTS + 1):
        if cancelled() or result == 130:
            return 130
        if result == 0:
            return 0
        if not desktop_confirmed():
            return 130 if cancelled() else result
        log(f"[AppCrashRecovery] emulator desktop confirmed; restart {attempt}/{MAX_APP_RESTARTS}; task={entry}")
        if cancelled():
            return 130
        if not reconnect():
            return 130 if cancelled() else result
        if cancelled():
            return 130
        result = start_game()
        if result != 0:
            continue
        if cancelled():
            return 130
        on_restarted()
        log(f"[AppCrashRecovery] HOME restored; resuming unfinished task with retained progress: {entry}")
        result = run_task()
    if result != 0:
        log(f"[AppCrashRecovery] restart limit reached; task={entry}")
    return 130 if cancelled() else result
