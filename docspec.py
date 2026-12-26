"""Portable invocation: python3 docspec.py --help."""

import sys

sys.dont_write_bytecode = True


if __name__ == "__main__":
    from docspec.cli import main

    sys.exit(main())
