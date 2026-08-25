from types import SimpleNamespace

import core.v2.display_power as display_power

from core.v2.display_power import (
    BlackFramePowerBackend,
    DisplayPowerController,
    VcgencmdPowerBackend,
)


def test_black_frame_backend():

    backend = BlackFramePowerBackend()

    assert backend.sleep() is True
    assert backend.wake() is True



def test_vcgencmd_backend(
    monkeypatch,
):

    calls = []


    def fake_run(
        command,
        **kwargs
    ):

        calls.append(
            command
        )

        return SimpleNamespace(
            returncode=0,
            stdout=(
                f"display_power={command[-1]}\n"
            ),
            stderr=""
        )


    monkeypatch.setattr(
        display_power.subprocess,
        "run",
        fake_run
    )

    backend = VcgencmdPowerBackend(
        5
    )

    assert backend.sleep() is True
    assert backend.wake() is True

    assert calls == [
        [
            "vcgencmd",
            "display_power",
            "0"
        ],
        [
            "vcgencmd",
            "display_power",
            "1"
        ],
    ]



def test_failed_sleep_keeps_fallback(
    monkeypatch,
):

    controller = DisplayPowerController(
        "vcgencmd",
        1,
        5
    )


    def fail():

        raise RuntimeError(
            "unsupported"
        )


    monkeypatch.setattr(
        controller.backend,
        "sleep",
        fail
    )

    assert controller.sleep() is False
    assert controller.sleeping is False



def test_wake_delay(
    monkeypatch,
):

    delays = []

    controller = DisplayPowerController(
        "black",
        1.5,
        5
    )

    controller.sleeping = True

    monkeypatch.setattr(
        display_power.time,
        "sleep",
        delays.append
    )

    assert controller.wake() is True
    assert controller.sleeping is False
    assert delays == [1.5]
