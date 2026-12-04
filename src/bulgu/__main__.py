from __future__ import annotations

import multiprocessing
import sys


def main() -> int:
    multiprocessing.freeze_support()  # paketlenmiş exe'de işçi süreçler için şart
    args = sys.argv[1:]
    if args and args[0] == "--self-test":  # paket doğrulaması; gerçek verilere dokunmaz
        from .selftest import run

        return run(args[1] if len(args) > 1 else None)
    from .cli import COMMANDS

    if args and args[0] in COMMANDS:
        from .cli import main as cli_main

        return cli_main(args)
    from .app import run_gui

    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
