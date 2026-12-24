"""Run a command on a terminal of its own, relayed to the one on descriptors 0 and 1.

``tmux.terminal_relay`` sends this source to the guest python3 as ``-c`` text and
says why it exists. A console window carries it inside a tmux command, which tmux
caps near 16 KiB, so keep it short and free of single quotes: each level of shell
quoting multiplies those. Plain syntax and the standard library only: the guest
may run any python3 a supported Debian ships.
"""

import contextlib
import fcntl
import os
import signal
import subprocess
import sys
import termios
import threading
import tty


def copy(source: int, target: int) -> bool:
    """Copy until either end closes; whether it was ``source``."""
    while True:
        try:
            data = os.read(source, 65536)
        except OSError:
            data = b""
        if not data:
            return True
        try:
            while data:
                data = data[os.write(target, data) :]
        except OSError:
            return False


def main(command: list[str]) -> int:
    # Blocked from here on, so none is lost before sigwait takes it.
    events = {signal.SIGCHLD, signal.SIGHUP, signal.SIGTERM, signal.SIGWINCH}
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, events)
    modes = termios.tcgetattr(0)
    master, slave = os.openpty()
    termios.tcsetattr(slave, termios.TCSANOW, modes)

    def resize() -> None:
        fcntl.ioctl(master, termios.TIOCSWINSZ, fcntl.ioctl(0, termios.TIOCGWINSZ, bytes(8)))

    def adopt() -> None:
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)

    def type_in() -> None:
        if copy(0, master):  # The caller has lost its terminal, whether or not a signal says so.
            os.kill(os.getpid(), signal.SIGHUP)

    try:
        resize()
        tty.setraw(0, termios.TCSANOW)
        child = subprocess.Popen(
            command, stdin=slave, stdout=slave, stderr=slave, start_new_session=True, preexec_fn=adopt
        )
        os.close(slave)
        # A thread each way: a side that stops reading holds up only what is meant for it.
        output = threading.Thread(target=copy, args=(master, 1), daemon=True)
        output.start()
        threading.Thread(target=type_in, daemon=True).start()
        while child.poll() is None:
            event = signal.sigwait(events)
            if event == signal.SIGWINCH:
                resize()
            elif event != signal.SIGCHLD:
                return 128 + event  # Exiting closes master, which hangs up the command.
        # The output ends once no process has the terminal; do not wait on a stray one forever.
        output.join(5)
        return child.returncode if child.returncode >= 0 else 128 - child.returncode
    finally:
        with contextlib.suppress(termios.error):
            termios.tcsetattr(0, termios.TCSADRAIN, modes)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
