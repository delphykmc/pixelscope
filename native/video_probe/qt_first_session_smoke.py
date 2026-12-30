"""Build-only Windows smoke: create QApplication before loading the candidate DLL."""

import argparse
import ctypes
import os
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll", required=True, type=Path)
    parser.add_argument("--sdk-bin", required=True, type=Path)
    args = parser.parse_args()

    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    # Use actual host declarations/Session, not the standalone ctypes mirror.
    # This tests an unpublished build; owner smoke uses the immutable hash pin.
    from pixelscope.video import State
    from pixelscope.video._abi import bind
    from pixelscope.video.runtime import Runtime

    with os.add_dll_directory(str(args.sdk_bin.resolve())):
        runtime = Runtime(bind(ctypes.CDLL(str(args.dll.resolve()))), args.dll.resolve().parent)
        for _ in range(3):
            session = runtime.create_session()
            snap = session.snapshot()
            assert snap.state == State.CLOSED and not snap.renderer_attached
            assert session.poll() == ()
            session.request_shutdown()
            deadline = time.monotonic() + 10
            while not session.try_destroy():
                assert time.monotonic() < deadline, "Qt-first session did not destroy"
                app.processEvents()
                time.sleep(0.005)
    print("Qt-first real DLL create/snapshot/shutdown/destroy PASS (3 sessions)", flush=True)


if __name__ == "__main__":
    main()
