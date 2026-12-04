"""PyInstaller giriş noktası (paket göreli içe aktarma kullandığı için ayrı bir betik gerekir)."""
import multiprocessing
import sys

from bulgu.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()  # işçi süreçler exe'nin kendisiyle başlatılır
    sys.exit(main())
