import sys

from worker_shell.manage import main


def run() -> None:
    sys.exit(main())


if __name__ == "__main__":
    run()
