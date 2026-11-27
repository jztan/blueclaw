import logging

import httpx

from blueclaw import kampung
from blueclaw.kampung import KampungOff, MailState, SessionGone, Watcher, is_new_mail


def test_is_new_mail_current_and_old_server():
    assert is_new_mail({"wakeable": 1, "newest": "m2"}, "m1")
    assert not is_new_mail({"wakeable": 1, "newest": "m1"}, "m1")
    assert not is_new_mail({"wakeable": 0, "newest": "m2"}, None)
    assert is_new_mail({"wakeable": 1, "newest": "m2"}, None)
    assert is_new_mail({"wakeable": 2}, 1)
    assert not is_new_mail({"wakeable": 1}, 1)
    assert is_new_mail({"wakeable": 1}, None)
    assert is_new_mail({"wakeable": 1}, "stale-string")


def test_marker_only_moves_on_mark_handled():
    state = MailState()
    assert state.update({"wakeable": 1, "newest": "a"}) is True
    assert state.wakeable == 1
    assert state.wake_target() == "a"
    assert state.due()
    state.mark_handled("a")
    assert state.update({"wakeable": 1, "newest": "a"}) is False
    assert not state.due()
    assert state.update({"wakeable": 2, "newest": "b"}) is True
    assert state.due()


class FakeLink:
    def __init__(self, script):
        self.script = list(script)
        self.reregistered = 0

    def peek(self):
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def reregister(self):
        self.reregistered += 1


def run_watcher(link, state, on_mail, stop_after, interval=0.0):
    sleeps = []
    holder = {}

    def fake_sleep(s):
        sleeps.append(s)
        if len(sleeps) >= stop_after:
            holder["w"].stop()

    w = Watcher(link, state, on_mail, interval=interval, sleep=fake_sleep)
    holder["w"] = w
    w.run()
    return sleeps


def test_watcher_calls_on_new_mail_once_per_new_message():
    link = FakeLink(
        [
            {"wakeable": 1, "newest": "a"},
            {"wakeable": 1, "newest": "a"},
            {"wakeable": 2, "newest": "b"},
            {"wakeable": 2, "newest": "b"},
        ]
    )
    calls = []
    run_watcher(link, MailState(), lambda: calls.append(1), stop_after=4)
    assert len(calls) == 2


def test_watcher_backs_off_and_logs_once(caplog):
    err = httpx.ConnectError("down")
    link = FakeLink([err] * 3)
    with caplog.at_level(logging.WARNING, logger=kampung.logger.name):
        sleeps = run_watcher(link, MailState(), lambda: None, stop_after=3)
    assert sleeps == [2, 4, 8]
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_watcher_backoff_is_capped():
    link = FakeLink([KampungOff("x")] * 7)
    sleeps = run_watcher(link, MailState(), lambda: None, stop_after=7)
    assert sleeps == [2, 4, 8, 16, 30, 30, 30]


def test_watcher_reregisters_on_session_gone():
    link = FakeLink([SessionGone(), {"wakeable": 1, "newest": "a"}])
    calls = []
    run_watcher(link, MailState(), lambda: calls.append(1), stop_after=2)
    assert link.reregistered == 1
    assert calls == [1]


def test_watcher_survives_failing_reregister_and_callback():
    link = FakeLink([SessionGone(), {"wakeable": 1, "newest": "a"}])

    def boom():
        raise RuntimeError("cb")

    link.reregister = lambda: (_ for _ in ()).throw(KampungOff("nope"))
    sleeps = run_watcher(link, MailState(), boom, stop_after=2)
    assert sleeps[0] == 2 and len(sleeps) == 2
