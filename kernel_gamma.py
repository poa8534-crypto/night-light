"""Diagnostic: print the colour lookup table the kernel (DRM) holds for each active controller.

This reads the hardware side, independently of what the X server reports."""

import ctypes as c
import glob
import os

CRTC_OBJECT = 0xcccccccc
u32, u64 = c.c_uint32, c.c_uint64


class Res(c.Structure):
    _fields_ = [("count_fbs", c.c_int), ("fbs", c.c_void_p), ("count_crtcs", c.c_int), ("crtcs", c.POINTER(u32))]


class Props(c.Structure):
    _fields_ = [("count", u32), ("props", c.POINTER(u32)), ("values", c.POINTER(u64))]


class Prop(c.Structure):
    _fields_ = [("prop_id", u32), ("flags", u32), ("name", c.c_char * 32)]


class Blob(c.Structure):
    _fields_ = [("id", u32), ("length", u32), ("data", c.c_void_p)]


def read():
    """[(card, controller id, property name, (red, green, blue) at full white or None)]"""
    drm = c.CDLL("libdrm.so.2")
    drm.drmModeGetResources.restype = c.POINTER(Res)
    drm.drmModeObjectGetProperties.restype = c.POINTER(Props)
    drm.drmModeGetProperty.restype = c.POINTER(Prop)
    drm.drmModeGetPropertyBlob.restype = c.POINTER(Blob)
    found = []
    for path in sorted(glob.glob("/dev/dri/card*")):
        fd = os.open(path, os.O_RDWR)
        try:
            res = drm.drmModeGetResources(fd)
            if not res:
                continue
            for i in range(res.contents.count_crtcs):
                crtc = res.contents.crtcs[i]
                props = drm.drmModeObjectGetProperties(fd, crtc, CRTC_OBJECT)
                if not props:
                    continue
                values = {}
                for j in range(props.contents.count):
                    prop = drm.drmModeGetProperty(fd, props.contents.props[j])
                    values[prop.contents.name.decode()] = props.contents.values[j]
                if not values.get("ACTIVE", 1):
                    continue
                for name in ("DEGAMMA_LUT", "CTM", "GAMMA_LUT"):
                    if name not in values:
                        continue
                    white = None
                    if values[name] and name != "CTM":
                        blob = drm.drmModeGetPropertyBlob(fd, u32(values[name]))
                        if blob:
                            n = blob.contents.length // 8  # struct drm_color_lut: r, g, b, reserved
                            lut = c.cast(blob.contents.data, c.POINTER(c.c_uint16))
                            white = tuple(lut[(n - 1) * 4 + k] for k in range(3))
                    found.append((path, crtc, name, values[name] if name == "CTM" else white))
        finally:
            os.close(fd)
    return found


if __name__ == "__main__":
    for row in read():
        print(*row)
