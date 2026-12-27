"""Runtime engine: physical sticks in, vJoy out.

    hid_reader   open a stick by USB serial, hand back its latest raw report
    layout       where each axis/button/hat lives inside that report, learned
                 once by a short calibration and saved as JSON
    vjoy_out     the vJoy SDK via ctypes (proven by spikes/feed_vjoy.py)
    router       the loop: decode every stick, write every mapped input, at
                 a few hundred frames a second, on a thread, with a toggle

Everything hardware-facing is behind small classes with fake counterparts in
the tests, so the logic is tested here even though the hardware is not.
"""
