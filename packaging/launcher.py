"""PyInstaller entry point (the package's __main__ uses package-relative imports)."""

import multiprocessing

from spherecalib.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
