"""Read the desktop again and again: from the graphics card (screen_copy), else by a plain copy into kept buffers."""
import desktop
from desktop_capture import CaptureBuffer
from screen_copy import ScreenReader


class RuntimeCapture:
    def __init__(self):
        self.screen, self.patch = ScreenReader(), ScreenReader()
        self.cpu_buffer = CaptureBuffer()
        self.confirmation_buffer = CaptureBuffer()

    def close(self):
        self.screen.close()
        self.patch.close()
        try:
            self.cpu_buffer.close()
        finally:
            self.confirmation_buffer.close()

    def read(self, roi, fallback):
        return self._read_buffer(self.screen, self.cpu_buffer, tuple(roi or desktop.bounds()),
                                 fallback, roi, reuse_unchanged=True)

    def confirm(self, roi, fallback):
        """Read a fresh patch without replacing the main desktop bitmap."""
        return self._read_buffer(self.patch, self.confirmation_buffer, tuple(roi), fallback, roi)

    @staticmethod
    def _read_buffer(screen, buffer, rect, fallback, roi, *, reuse_unchanged=False):
        try:
            frame = screen.read(rect)
            if frame.getbbox():
                return frame
        except OSError:
            pass
        try:
            frame = buffer.read(*rect, include_layered=False,reuse_unchanged=reuse_unchanged)
            if frame.getbbox():
                return frame
        except OSError:
            pass
        return fallback(roi)
