"""One native timed tap; no split contact or input replay."""


def deliberate_tap(controller, x, y):
    # A very short backend click can be acknowledged without the game seeing
    # a full input frame. A stationary native swipe holds for 100ms and releases
    # atomically, including when the outer controller is cancelled. Splitting
    # down/up would run the privacy screenshot gate while the contact is down.
    job = controller.post_swipe(x, y, x, y, 100)
    job.wait()
    if hasattr(job, "succeeded") and not job.succeeded:
        raise RuntimeError(f"Touch input failed: ({x}, {y})")
