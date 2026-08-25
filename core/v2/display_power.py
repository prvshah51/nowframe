import subprocess
import time


class BlackFramePowerBackend:

    name = "black"


    def sleep(self):

        # The renderer has already drawn a black frame.
        return True


    def wake(self):

        return True



class VcgencmdPowerBackend:

    name = "vcgencmd"


    def __init__(
        self,
        command_timeout
    ):

        self.command_timeout = max(
            float(command_timeout),
            1.0
        )


    def _set_power(
        self,
        enabled
    ):

        value = (
            "1"
            if enabled
            else
            "0"
        )

        result = subprocess.run(
            [
                "vcgencmd",
                "display_power",
                value
            ],
            capture_output=True,
            text=True,
            timeout=self.command_timeout,
            check=False
        )

        expected = (
            f"display_power={value}"
        )

        output = (
            result.stdout
            or
            ""
        ).strip()


        if (
            result.returncode != 0
            or
            expected not in output
        ):

            error = (
                result.stderr
                or
                output
                or
                "unknown vcgencmd error"
            ).strip()

            raise RuntimeError(
                error
            )


        return True


    def sleep(self):

        return self._set_power(
            False
        )


    def wake(self):

        return self._set_power(
            True
        )



class DisplayPowerController:

    def __init__(
        self,
        backend_name,
        wake_delay,
        command_timeout
    ):

        self.backend_name = (
            backend_name
            .strip()
            .lower()
        )

        self.wake_delay = max(
            float(wake_delay),
            0.0
        )

        self.sleeping = False


        if self.backend_name == "vcgencmd":

            self.backend = (
                VcgencmdPowerBackend(
                    command_timeout
                )
            )

        else:

            self.backend_name = "black"

            self.backend = (
                BlackFramePowerBackend()
            )


        print(
            "Display power backend:",
            self.backend_name
        )


    def sleep(self):

        if self.sleeping:
            return True


        try:

            self.backend.sleep()

            self.sleeping = True

            print(
                "Display power: sleeping"
            )

            return True


        except Exception as error:

            print(
                "Display power sleep error:",
                error,
                "- keeping black frame"
            )

            return False


    def wake(
        self,
        force=False
    ):

        if (
            not force
            and
            not self.sleeping
        ):

            return True


        try:

            self.backend.wake()

            was_sleeping = (
                self.sleeping
            )

            self.sleeping = False


            if (
                was_sleeping
                and
                self.wake_delay > 0
            ):

                time.sleep(
                    self.wake_delay
                )


            if was_sleeping:

                print(
                    "Display power: awake"
                )


            return True


        except Exception as error:

            print(
                "Display power wake error:",
                error
            )

            return False
