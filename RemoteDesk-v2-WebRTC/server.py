"""RemoteDesk v2: HTTPS/WebRTC host. Requires REMOTEDESK_TOKEN and TLS files."""
import argparse, asyncio, json, os, secrets, ssl
from pathlib import Path
import aiohttp.web as web
import dxcam
from aiortc import RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from av import VideoFrame

ROOT=Path(__file__).parent; peers=set()
class ScreenTrack(VideoStreamTrack):
 def __init__(self, monitor=0, width=1280, fps=30):
  super().__init__(); self.cam=dxcam.create(output_idx=monitor); self.w=width; self.delay=1/fps
 def stop(self): self.cam.stop(); super().stop()
 async def recv(self):
  pts,tb=await self.next_timestamp(); frame=await asyncio.to_thread(self.cam.grab)
  if frame is None: await asyncio.sleep(self.delay); return await self.recv()
  out=VideoFrame.from_ndarray(frame,format='bgr24'); out.pts=pts; out.time_base=tb; return out
def token_ok(value): return value and secrets.compare_digest(value,os.environ.get('REMOTEDESK_TOKEN',''))
async def index(request): return web.FileResponse(ROOT/'client.html')
async def signal(request):
 ws=web.WebSocketResponse(heartbeat=20,max_msg_size=200000); await ws.prepare(request)
 try:
  auth=await ws.receive_json(timeout=15)
  if auth.get('type')!='auth' or not token_ok(auth.get('token')): await ws.close(code=4003,message=b'authentication failed'); return ws
  pc=RTCPeerConnection(); peers.add(pc); track=ScreenTrack()
  @pc.on('datachannel')
  def channel(ch):
   @ch.on('message')
   def input_message(raw):
    # Input is deliberately rejected until M2 SendInput mapping is enabled.
    pass
  offer=await ws.receive_json(timeout=30); await pc.setRemoteDescription(RTCSessionDescription(offer['sdp'],offer['type']))
  pc.addTrack(track); answer=await pc.createAnswer(); await pc.setLocalDescription(answer)
  await ws.send_json({'type':pc.localDescription.type,'sdp':pc.localDescription.sdp})
  async for _ in ws: pass
 finally:
  for pc in list(peers):
   if pc.connectionState=='closed': peers.discard(pc)
 return ws
async def shutdown(app):
 await asyncio.gather(*(pc.close() for pc in peers),return_exceptions=True)
def main():
 p=argparse.ArgumentParser(); p.add_argument('--cert',required=True); p.add_argument('--key',required=True); p.add_argument('--port',type=int,default=8443); a=p.parse_args()
 if not os.environ.get('REMOTEDESK_TOKEN'): p.error('REMOTEDESK_TOKEN must be set')
 ctx=ssl.create_default_context(ssl.Purpose.CLIENT_AUTH); ctx.load_cert_chain(a.cert,a.key)
 app=web.Application(); app.router.add_get('/',index); app.router.add_get('/signal',signal); app.on_shutdown.append(shutdown)
 web.run_app(app,host='0.0.0.0',port=a.port,ssl_context=ctx)
if __name__=='__main__': main()
