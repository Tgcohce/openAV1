"""
golden/ivf.py — IVF Container Writer

IVF (Indeo Video Format) is a simple container used by AV1 tools.
Structure:
  - 32-byte file header (magic, codec, dimensions, fps, frame count)
  - Per-frame: 12-byte header (size + timestamp) + frame data

The frame data is the concatenation of all OBUs for that frame
(temporal delimiter + sequence header + frame OBU).
"""

import struct


def write_ivf_header(f, width, height, num_frames=1, fps_num=30, fps_den=1):
    """Write a 32-byte IVF file header.

    Args:
        f:          file-like object (binary write mode)
        width:      frame width in pixels
        height:     frame height in pixels
        num_frames: number of frames in the file
        fps_num:    framerate numerator
        fps_den:    framerate denominator
    """
    header = struct.pack('<4s'      # signature "DKIF"
                         'H'        # version (0)
                         'H'        # header length (32)
                         '4s'       # codec FourCC "AV01"
                         'H'        # width
                         'H'        # height
                         'I'        # time base denominator (fps_num)
                         'I'        # time base numerator (fps_den)
                         'I'        # number of frames
                         'I',       # unused
                         b'DKIF', 0, 32, b'AV01',
                         width, height,
                         fps_num, fps_den,
                         num_frames, 0)
    assert len(header) == 32
    f.write(header)


def write_ivf_frame(f, frame_data, timestamp=0):
    """Write a single IVF frame (12-byte header + data).

    Args:
        f:          file-like object (binary write mode)
        frame_data: bytes of concatenated OBUs for this frame
        timestamp:  presentation timestamp (64-bit)
    """
    frame_header = struct.pack('<I'   # frame size in bytes
                               'Q',   # timestamp (64-bit)
                               len(frame_data),
                               timestamp)
    assert len(frame_header) == 12
    f.write(frame_header)
    f.write(frame_data)


def write_ivf_file(filename, width, height, frames):
    """Write a complete IVF file.

    Args:
        filename: output file path
        width:    frame width
        height:   frame height
        frames:   list of bytes, each being concatenated OBUs for one frame
    """
    with open(filename, 'wb') as f:
        write_ivf_header(f, width, height, num_frames=len(frames))
        for i, frame_data in enumerate(frames):
            write_ivf_frame(f, frame_data, timestamp=i)


def read_ivf_header(f):
    """Read and parse a 32-byte IVF file header.

    Returns: dict with keys: codec, width, height, fps_num, fps_den, num_frames
    """
    data = f.read(32)
    if len(data) < 32:
        raise ValueError("IVF header too short")

    sig, version, hdr_len, codec, w, h, fps_num, fps_den, nframes, _ = \
        struct.unpack('<4sHH4sHHIIII', data)

    if sig != b'DKIF':
        raise ValueError(f"Bad IVF signature: {sig}")

    return {
        'codec': codec.decode('ascii'),
        'width': w,
        'height': h,
        'fps_num': fps_num,
        'fps_den': fps_den,
        'num_frames': nframes,
    }


def read_ivf_frame(f):
    """Read a single IVF frame.

    Returns: (frame_data, timestamp) or None if EOF
    """
    hdr = f.read(12)
    if len(hdr) < 12:
        return None
    size, timestamp = struct.unpack('<IQ', hdr)
    frame_data = f.read(size)
    if len(frame_data) < size:
        raise ValueError("IVF frame data truncated")
    return frame_data, timestamp


# ── Self-tests ──────────────────────────────────────────────────────

if __name__ == "__main__":
    import io

    passed = 0
    failed = 0

    def check(cond, msg):
        global passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    # ── 1. Header roundtrip ──
    print("1. IVF header roundtrip")
    buf = io.BytesIO()
    write_ivf_header(buf, 16, 16, num_frames=1, fps_num=30, fps_den=1)
    check(buf.tell() == 32, f"header size: {buf.tell()}")

    buf.seek(0)
    hdr = read_ivf_header(buf)
    check(hdr['codec'] == 'AV01', f"codec: {hdr['codec']}")
    check(hdr['width'] == 16, f"width: {hdr['width']}")
    check(hdr['height'] == 16, f"height: {hdr['height']}")
    check(hdr['fps_num'] == 30, f"fps_num: {hdr['fps_num']}")
    check(hdr['num_frames'] == 1, f"num_frames: {hdr['num_frames']}")

    # ── 2. Frame roundtrip ──
    print("2. IVF frame roundtrip")
    buf = io.BytesIO()
    write_ivf_header(buf, 320, 240, num_frames=2)
    write_ivf_frame(buf, b'\xAB\xCD\xEF', timestamp=0)
    write_ivf_frame(buf, b'\x01\x02', timestamp=1)

    buf.seek(0)
    hdr = read_ivf_header(buf)
    check(hdr['num_frames'] == 2, "2 frames")

    f1_data, f1_ts = read_ivf_frame(buf)
    check(f1_data == b'\xAB\xCD\xEF', f"frame 1 data: {f1_data.hex()}")
    check(f1_ts == 0, f"frame 1 timestamp: {f1_ts}")

    f2_data, f2_ts = read_ivf_frame(buf)
    check(f2_data == b'\x01\x02', f"frame 2 data: {f2_data.hex()}")
    check(f2_ts == 1, f"frame 2 timestamp: {f2_ts}")

    result = read_ivf_frame(buf)
    check(result is None, "EOF after 2 frames")

    # ── 3. write_ivf_file convenience ──
    print("3. write_ivf_file convenience")
    import tempfile
    import os

    with tempfile.NamedTemporaryFile(suffix='.ivf', delete=False) as tmp:
        tmpname = tmp.name
    try:
        write_ivf_file(tmpname, 64, 64, [b'\x00' * 100, b'\xFF' * 50])
        with open(tmpname, 'rb') as f:
            hdr = read_ivf_header(f)
            check(hdr['width'] == 64, "file width")
            check(hdr['height'] == 64, "file height")
            check(hdr['num_frames'] == 2, "file num_frames")
            d1, _ = read_ivf_frame(f)
            check(len(d1) == 100, f"file frame 1 size: {len(d1)}")
            d2, _ = read_ivf_frame(f)
            check(len(d2) == 50, f"file frame 2 size: {len(d2)}")
    finally:
        os.unlink(tmpname)

    # ── Summary ──
    print(f"\n{'='*50}")
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{passed + failed}")
    print(f"{'='*50}")
