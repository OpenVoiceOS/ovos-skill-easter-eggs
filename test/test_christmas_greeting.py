"""The yearly greeting, with a real scheduler whose clock the test sets."""
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, PropertyMock, patch

import pytest
from ovos_bus_client.message import Message
from ovos_bus_client.util.scheduled_events.service import ScheduledEventService
from ovos_utils.fakebus import FakeBus
from skill_easter_eggs import EasterEggsSkill

SKILL_ID = "skill-easter-eggs.openvoiceos"
# the name that version 1.4.0a1 and older gave to the schedule
OLD_NAME = f"{SKILL_ID}:Christmas Day"


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


class Device:
    """The scheduler and the skill of one device, in Lisbon unless told otherwise.

    A second device with the same store is a restart.
    """

    def __init__(self, store, now, zone="Europe/Lisbon"):
        self.now, self.zone = now, zone
        self.bus = FakeBus()
        self.scheduler = ScheduledEventService(self.bus, store_path=str(store), autostart=False)
        self.scheduler.now = lambda: self.now
        self.skill = None

    def start_skill(self):
        device = self

        class DeviceTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return device.now.astimezone(tz)

        with patch("skill_easter_eggs.datetime", DeviceTime), \
                patch.object(EasterEggsSkill, "location_timezone",
                             PropertyMock(return_value=self.zone)):
            self.skill = EasterEggsSkill(skill_id=SKILL_ID, bus=self.bus)
        self.skill.speak_dialog = Mock()
        return self

    def schedules(self):
        """The first time of each schedule, by its name."""
        return {s.record["id"]: datetime.fromisoformat(s.record["every"]["start"])
                for s in self.scheduler.all_schedules()}

    def run_until(self, now):
        self.now = now
        self.scheduler.tick()

    def spoken(self):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not self.skill.speak_dialog.called:
            time.sleep(0.05)
        return [call.args for call in self.skill.speak_dialog.call_args_list]


@pytest.fixture(autouse=True)
def no_animation():
    with patch("skill_easter_eggs.FallingDots"):
        yield


@pytest.mark.parametrize("now, zone, greeting", [
    (utc(2026, 7, 1), "Europe/Lisbon", utc(2026, 12, 25, 8)),
    (utc(2026, 12, 25, 7, 59), "Europe/Lisbon", utc(2026, 12, 25, 8)),
    (utc(2026, 12, 25, 8, 1), "Europe/Lisbon", utc(2027, 12, 25, 8)),
    (utc(2026, 12, 31, 12), "Europe/Lisbon", utc(2027, 12, 25, 8)),
    # still 2026 in New York
    (utc(2027, 1, 1, 2), "America/New_York", utc(2027, 12, 25, 13)),
    # already 25 December in Auckland, 09:00
    (utc(2026, 12, 24, 20), "Pacific/Auckland", utc(2027, 12, 24, 19)),
], ids=["July", "a minute before", "a minute after", "31 December", "New York", "Auckland"])
def test_the_greeting_is_set_for_the_next_christmas(tmp_path, now, zone, greeting):
    device = Device(tmp_path / "schedule.json", now, zone).start_skill()
    assert list(device.schedules().values()) == [greeting]


def test_the_greeting_is_spoken_at_eight(tmp_path):
    device = Device(tmp_path / "schedule.json", utc(2026, 12, 24, 20)).start_skill()
    device.run_until(utc(2026, 12, 25, 7, 59))
    assert not device.skill.speak_dialog.called
    device.run_until(utc(2026, 12, 25, 8, 0, 1))
    assert device.spoken() == [("santa",)]


def test_a_device_that_was_off_at_eight_starts(tmp_path):
    store = tmp_path / "schedule.json"
    Device(store, utc(2026, 12, 24, 20)).start_skill()
    device = Device(store, utc(2026, 12, 25, 10))
    device.scheduler.replay()
    device.start_skill()
    assert list(device.schedules().values()) == [utc(2027, 12, 25, 8)]


def test_the_schedule_of_an_older_version_is_removed(tmp_path):
    store = tmp_path / "schedule.json"
    old = Device(store, utc(2026, 12, 24, 20))
    old.bus.emit(Message("mycroft.scheduler.schedule_event", {
        "event": OLD_NAME, "time": utc(2083, 12, 18).timestamp(), "repeat": 31556952,
        "data": {}}, {"skill_id": SKILL_ID}))
    assert list(old.schedules()) == [OLD_NAME]

    device = Device(store, old.now + timedelta(hours=1)).start_skill()
    assert OLD_NAME not in device.schedules()
    assert list(device.schedules().values()) == [utc(2026, 12, 25, 8)]
