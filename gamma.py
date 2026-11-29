"""Warm the screen by scaling the X11 gamma ramps (RandR), the way Redshift does."""

import ctypes as c

NEUTRAL = 6500
# Black-body white points (red, green, blue) every 500 K, as used by Redshift.
WHITE = {
    2000: (1.0, 0.54360078, 0.08679949),
    2500: (1.0, 0.64373109, 0.28819679),
    3000: (1.0, 0.71976951, 0.42860152),
    3500: (1.0, 0.77987699, 0.54642268),
    4000: (1.0, 0.82854786, 0.64816570),
    4500: (1.0, 0.86860704, 0.73688797),
    5000: (1.0, 0.90198230, 0.81465502),
    5500: (1.0, 0.93853986, 0.88130458),
    6000: (1.0, 0.97107439, 0.94305985),
    6500: (1.0, 1.0, 1.0),
}
COLDEST, WARMEST = NEUTRAL, min(WHITE)


def white_point(kelvin):
    kelvin = max(WARMEST, min(COLDEST, kelvin))
    low = max(k for k in WHITE if k <= kelvin)
    high = min(k for k in WHITE if k >= kelvin)
    t = 0 if high == low else (kelvin - low) / (high - low)
    return tuple(a + (b - a) * t for a, b in zip(WHITE[low], WHITE[high]))


def ramps(size, kelvin):
    """Three lists (red, green, blue) of `size` 16-bit values. 6500 K is the untouched screen."""
    return [[int(i * 65535 / (size - 1) * scale) for i in range(size)]
            for scale in white_point(kelvin)]


class _Resources(c.Structure):
    _fields_ = [("timestamp", c.c_ulong), ("configTimestamp", c.c_ulong),
                ("ncrtc", c.c_int), ("crtcs", c.POINTER(c.c_ulong)),
                ("noutput", c.c_int), ("outputs", c.POINTER(c.c_ulong)),
                ("nmode", c.c_int), ("modes", c.c_void_p)]


class _CrtcInfo(c.Structure):  # only the leading fields; the library owns the memory
    _fields_ = [("timestamp", c.c_ulong), ("x", c.c_int), ("y", c.c_int),
                ("width", c.c_uint), ("height", c.c_uint), ("mode", c.c_ulong)]


class _Gamma(c.Structure):
    _fields_ = [("size", c.c_int), ("red", c.POINTER(c.c_ushort)),
                ("green", c.POINTER(c.c_ushort)), ("blue", c.POINTER(c.c_ushort))]


class ScreenError(Exception):
    pass


_ERROR_HANDLER = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)


class Screen:
    def __init__(self):
        try:
            x = self.x = c.CDLL("libX11.so.6")
            r = self.r = c.CDLL("libXrandr.so.2")
        except OSError as e:
            raise ScreenError(f"A display library is missing: {e}")
        pointer, ulong = c.c_void_p, c.c_ulong
        for func, result, args in (
                (x.XOpenDisplay, pointer, [c.c_char_p]),
                (x.XDefaultRootWindow, ulong, [pointer]),
                (x.XSync, c.c_int, [pointer, c.c_int]),
                (x.XCloseDisplay, c.c_int, [pointer]),
                (x.XSetErrorHandler, c.c_void_p, [_ERROR_HANDLER]),
                (r.XRRGetScreenResourcesCurrent, c.POINTER(_Resources), [pointer, ulong]),
                (r.XRRFreeScreenResources, None, [c.POINTER(_Resources)]),
                (r.XRRGetCrtcInfo, c.POINTER(_CrtcInfo), [pointer, c.POINTER(_Resources), ulong]),
                (r.XRRFreeCrtcInfo, None, [c.POINTER(_CrtcInfo)]),
                (r.XRRGetCrtcGammaSize, c.c_int, [pointer, ulong]),
                (r.XRRGetCrtcGamma, c.POINTER(_Gamma), [pointer, ulong]),
                (r.XRRAllocGamma, c.POINTER(_Gamma), [c.c_int]),
                (r.XRRSetCrtcGamma, None, [pointer, ulong, c.POINTER(_Gamma)]),
                (r.XRRFreeGamma, None, [c.POINTER(_Gamma)])):
            func.restype, func.argtypes = result, args
        self.display = x.XOpenDisplay(None)
        if not self.display:
            raise ScreenError("Cannot reach the X display. Night Light needs an X11 session.")
        self.root = x.XDefaultRootWindow(self.display)
        # A monitor can vanish between two requests. Xlib's default answer to that is to end the
        # program, which would leave the screen tinted, so note nothing and carry on: the read
        # back afterwards shows whether the colours really changed.
        self._ignore_errors = _ERROR_HANDLER(lambda display, error: 0)
        x.XSetErrorHandler(self._ignore_errors)

    def crtcs(self, idle_too=False):
        """(id, ramp size) of every display controller driving a screen, or of all of them."""
        res = self.r.XRRGetScreenResourcesCurrent(self.display, self.root)
        if not res:
            return []
        found = []
        try:
            for i in range(res.contents.ncrtc):
                crtc = res.contents.crtcs[i]
                info = self.r.XRRGetCrtcInfo(self.display, res, crtc)
                if not info:
                    continue
                active = idle_too or info.contents.mode != 0
                self.r.XRRFreeCrtcInfo(info)
                size = self.r.XRRGetCrtcGammaSize(self.display, crtc) if active else 0
                if size > 1:
                    found.append((crtc, size))
        finally:
            self.r.XRRFreeScreenResources(res)
        return found

    def read(self, crtc):
        gamma = self.r.XRRGetCrtcGamma(self.display, crtc)
        if not gamma:
            return None
        try:
            g = gamma.contents
            return [channel[:g.size] for channel in (g.red, g.green, g.blue)]
        finally:
            self.r.XRRFreeGamma(gamma)

    def apply(self, kelvin, only_if_changed=False):
        """Set every screen to `kelvin`. Returns (screens now showing it, screens found)."""
        found = self.crtcs()
        if kelvin == NEUTRAL:
            # Unused controllers keep their ramp, and a monitor plugged in later would get it.
            for crtc, size in self.crtcs(idle_too=True):
                if (crtc, size) not in found:
                    self._write(crtc, size, ramps(size, NEUTRAL))
        done = 0
        for crtc, size in found:
            wanted = ramps(size, kelvin)
            if only_if_changed and self.read(crtc) == wanted:
                done += 1
                continue
            if self._write(crtc, size, wanted):
                done += self.read(crtc) == wanted
        return done, len(found)

    def _write(self, crtc, size, wanted):
        gamma = self.r.XRRAllocGamma(size)
        if not gamma:
            return False
        for channel, values in zip((gamma.contents.red, gamma.contents.green, gamma.contents.blue), wanted):
            c.memmove(channel, (c.c_ushort * size)(*values), size * 2)
        self.r.XRRSetCrtcGamma(self.display, crtc, gamma)
        self.r.XRRFreeGamma(gamma)
        self.x.XSync(self.display, 0)
        return True

    def close(self):
        if self.display:
            self.x.XCloseDisplay(self.display)
            self.display = None
