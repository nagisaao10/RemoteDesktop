"""JPEG fallback frames for RemoteDesk v3, ported from RemoteDesk-v1."""
import io
import mss
from PIL import Image

WIDTH = 1280
QUALITY = 60
INTERVAL = 0.1


def open_screen(mon):
    sct = mss.MSS()
    rect = {'left': mon['left'], 'top': mon['top'], 'width': mon['width'], 'height': mon['height']}
    return sct, rect


def grab_jpeg(sct, monitor) -> bytes:
    shot = sct.grab(monitor)
    frame = Image.frombytes('RGB', shot.size, shot.rgb)
    if frame.width > WIDTH:
        frame = frame.resize((WIDTH, round(frame.height * WIDTH / frame.width)))
    buf = io.BytesIO()
    frame.save(buf, format='JPEG', quality=QUALITY)
    return buf.getvalue()