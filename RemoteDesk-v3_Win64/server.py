"""v3 HTTPS control plane. Pairing is intentionally local-only; media requires auth."""
import argparse, asyncio, base64, ctypes, getpass, json, secrets, ssl, time
from pathlib import Path
from aiohttp import web
from aiortc import RTCPeerConnection, RTCSessionDescription
from auth import AuthStore
from clip import get_text as get_clipboard, set_text as set_clipboard
from input import handle_message as handle_input_message, release_all as release_input, set_target as set_input_target
from jpeg import INTERVAL as JPEG_INTERVAL, grab_jpeg, open_screen
from monitors import get as monitor_info, list_monitors
from track import ScreenTrack
ROOT=Path(__file__).parent; sessions={}; nonces={}; peers=set(); FUNNEL=False
def cfg():
 d=json.loads((ROOT/'config.json').read_text()); return d
def store(app): return app['store']
def source(req): return req.remote or 'unknown'
async def index(req): return web.FileResponse(ROOT/'client.html')
async def issue(req):
 # Only loopback/LAN console can generate a pairing code.
 if FUNNEL or req.remote not in {'127.0.0.1','::1'}: raise web.HTTPForbidden()
 return web.json_response({'otp':store(req.app).issue_otp()})
async def pair(req):
 data=await req.json(); did=store(req.app).pair(data.get('name','Chromebook'),data['otp'],data['publicKey']); return web.json_response({'deviceId':did})
async def challenge(req):
 did=(await req.json())['deviceId']; nonce=store(req.app).challenge(did); nonces[nonce]=(did,time.time()+req.app['cfg']['nonce_ttl_seconds']); return web.json_response({'challenge':nonce})
async def login(req):
 d=await req.json(); s=store(req.app)
 saved=nonces.pop(d['challenge'],None)
 if not saved or saved[0]!=d['deviceId'] or saved[1]<time.time() or not s.verify_signature(d['deviceId'],d['challenge'],d['signature']): raise web.HTTPUnauthorized()
 if not s.check_password('connect',d['password'],source(req)): raise web.HTTPUnauthorized()
 token=secrets.token_urlsafe(32); now=time.time(); sessions[token]={'device':d['deviceId'],'control':False,'created':now,'seen':now}; r=web.json_response({'ok':True}); r.set_cookie('rd3',token,secure=True,httponly=True,samesite='Strict',max_age=req.app['cfg']['session_idle_seconds']); return r
def session(req):
 s=sessions.get(req.cookies.get('rd3')); now=time.time(); c=req.app['cfg']
 if not s or now-s['seen']>c['session_idle_seconds'] or now-s['created']>c['session_max_seconds']: raise web.HTTPUnauthorized()
 s['seen']=now
 return s
async def unlock(req):
 s=session(req); d=await req.json()
 if not store(req.app).check_password('control',d['password'],source(req)): raise web.HTTPUnauthorized()
 s['control']=True; return web.json_response({'ok':True})
async def ws_input(req):
 s=session(req)
 if not s['control']: raise web.HTTPForbidden()
 ws=web.WebSocketResponse(); await ws.prepare(req)
 info=monitor_info(s.get('monitor',req.app['cfg'].get('default_monitor',0))); set_input_target((info['left'],info['top'],info['width'],info['height']))
 async def watch():
  last=get_clipboard()
  while not ws.closed:
   cur=get_clipboard()
   if cur is not None and cur!=last:
    last=cur
    try: await ws.send_json({'type':'clipboard','text':cur})
    except (ConnectionResetError,RuntimeError): break
   await asyncio.sleep(1)
 task=asyncio.create_task(watch())
 try:
  async for msg in ws:
   if msg.type==web.WSMsgType.TEXT:
    try:
     data=json.loads(msg.data)
     if data.get('type')=='set_monitor':
      n=data.get('monitor')
      if isinstance(n,int) and not isinstance(n,bool) and 0<=n<len(list_monitors()):
       s['monitor']=n; info=monitor_info(n); set_input_target((info['left'],info['top'],info['width'],info['height']))
     elif data.get('type')=='clipboard_set': set_clipboard(str(data.get('text','')))
     else: handle_input_message(data)
    except (ValueError,TypeError): pass
 finally:
  task.cancel(); release_input(); set_input_target(None)
 return ws
async def signal(req):
 s=session(req)
 if not s['control']: raise web.HTTPForbidden()
 ws=web.WebSocketResponse(heartbeat=20); await ws.prepare(req)
 pc=RTCPeerConnection(); peers.add(pc)
 @pc.on('connectionstatechange')
 async def state():
  if pc.connectionState in {'failed','closed'}: await pc.close(); peers.discard(pc)
 try:
  offer=await ws.receive_json(timeout=30); await pc.setRemoteDescription(RTCSessionDescription(offer['sdp'],offer['type']))
  w=offer.get('width') if offer.get('width') in {640,854,1280,1920} else req.app['cfg'].get('default_width',1920)
  f=offer.get('fps') if offer.get('fps') in {10,15,20,30} else req.app['cfg'].get('default_fps',30)
  n=offer.get('monitor')
  if not(isinstance(n,int) and not isinstance(n,bool) and 0<=n<len(list_monitors())): n=s.get('monitor',req.app['cfg'].get('default_monitor',0))
  s['monitor']=n; info=monitor_info(n)
  pc.addTrack(ScreenTrack(monitor=info['dxcam'],width=w,fps=f)); answer=await pc.createAnswer(); await pc.setLocalDescription(answer)
  for _ in range(50):
   if pc.iceGatheringState=='complete': break
   await asyncio.sleep(0.1)
  await ws.send_json({'type':pc.localDescription.type,'sdp':pc.localDescription.sdp})
  async for _ in ws: pass
 finally:
  peers.discard(pc); await pc.close()
 return ws
async def jpeg_stream(req):
 s=session(req)
 if not s['control']: raise web.HTTPForbidden()
 ws=web.WebSocketResponse(); await ws.prepare(req)
 sct,mon=open_screen(monitor_info(s.get('monitor',req.app['cfg'].get('default_monitor',0))))
 try:
  while not ws.closed:
   try: await ws.send_bytes(grab_jpeg(sct,mon))
   except (ConnectionResetError,RuntimeError): break
   await asyncio.sleep(JPEG_INTERVAL)
 finally: sct.close()
 return ws
async def shutdown(a):
 ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
 await asyncio.gather(*(pc.close() for pc in list(peers)),return_exceptions=True)
async def app():
 c=cfg(); a=web.Application(); a['store']=AuthStore(ROOT/'devices.json',c); a['cfg']=c; a.on_shutdown.append(shutdown)
 if c.get('keep_awake'): ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)
 a.add_routes([web.get('/',index),web.post('/api/local-otp',issue),web.post('/api/pair',pair),web.post('/api/challenge',challenge),web.post('/api/login',login),web.post('/api/unlock',unlock),web.get('/ws',ws_input),web.get('/signal',signal),web.get('/jpeg',jpeg_stream)])
 return a
def main():
 p=argparse.ArgumentParser(); p.add_argument('--cert');p.add_argument('--key');p.add_argument('--issue-otp',action='store_true');p.add_argument('--list-devices',action='store_true');p.add_argument('--revoke-device');p.add_argument('--set-passwords',action='store_true');p.add_argument('--plain',action='store_true'); a=p.parse_args(); st=AuthStore(ROOT/'devices.json',cfg())
 if a.set_passwords:
  while True:
   connect=getpass.getpass('第1パスワード（接続用）: ')
   if connect==getpass.getpass('第1パスワード（確認）: ') and len(connect)>=12: break
   print('不一致、または12文字未満です')
  while True:
   control=getpass.getpass('第2パスワード（操作用）: ')
   if control==getpass.getpass('第2パスワード（確認）: ') and len(control)>=12 and control!=connect: break
   print('不一致、12文字未満、または第1パスワードと同じです')
  st.set_passwords(connect,control); print('✅ パスワード2枚を設定しました'); return
 if a.issue_otp: print(st.issue_otp()); return
 if a.list_devices: print('\n'.join(x['name'] for x in st.data['devices'].values())); return
 if a.revoke_device:
  for k,v in list(st.data['devices'].items()):
   if v['name']==a.revoke_device: st.revoke(k); return
  p.error('device not found')
 if a.plain:
  global FUNNEL; FUNNEL=True; web.run_app(app(),host='127.0.0.1',port=cfg()['port']); return
 if not(a.cert and a.key): p.error('--cert and --key are required')
 x=ssl.create_default_context(ssl.Purpose.CLIENT_AUTH);x.load_cert_chain(a.cert,a.key); web.run_app(app(),host='0.0.0.0',port=cfg()['port'],ssl_context=x)
if __name__=='__main__':main()