"""WebRTC screen track for RemoteDesk v3, ported from RemoteDesk-v2-WebRTC."""
import asyncio
import time
from fractions import Fraction
import dxcam
from aiortc import VideoStreamTrack
from av import VideoFrame

_cams = {}

def _cam(monitor):
 if monitor not in _cams: _cams[monitor] = dxcam.create(output_idx=monitor)
 return _cams[monitor]

class ScreenTrack(VideoStreamTrack):
 def __init__(self, monitor=0, width=None, fps=30):
  super().__init__(); self.cam = _cam(monitor); self.w = width; self.fps = fps; self._pts = 0; self._start = None
 def stop(self): super().stop()
 async def recv(self):
  if self._start is None: self._start = time.time()
  frame = await asyncio.to_thread(self.cam.grab)
  if frame is None: await asyncio.sleep(0.01); return await self.recv()
  out = VideoFrame.from_ndarray(frame, format='rgb24')
  if self.w and out.width > self.w:
   h = max(2, round(out.height * self.w / out.width / 2) * 2); out = out.reformat(width=self.w, height=h)
  out.pts = self._pts; out.time_base = Fraction(1, 90000); self._pts += int(90000 / self.fps)
  wait = self._start + self._pts / 90000 - time.time()
  if wait > 0: await asyncio.sleep(wait)
  return out