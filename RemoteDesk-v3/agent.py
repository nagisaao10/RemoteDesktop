"""v3.2 relay agent. Keeps an authenticated outbound connection to the Relay room."""
import asyncio, base64, json, random
from pathlib import Path
import aiohttp, websockets
ROOT=Path(__file__).parent
def config(): return json.loads((ROOT/'config.json').read_text(encoding='utf-8'))
async def proxy(ws, frame, port):
 try:
  url=f"http://127.0.0.1:{port}{frame['p']}"
  headers={}
  if frame.get('ct'): headers['Content-Type']=frame['ct']
  if frame.get('cookie'): headers['Cookie']=frame['cookie']
  body=frame.get('b') or None
  async with aiohttp.ClientSession() as s:
   async with s.request(frame['m'], url, headers=headers, data=body) as r:
    text=await r.text(errors='replace')
    res={'t':'res','id':frame['id'],'s':r.status,'ct':r.headers.get('Content-Type'),'sc':r.headers.get('Set-Cookie'),'b':text}
 except Exception:
  res={'t':'res','id':frame['id'],'s':502,'ct':'text/plain; charset=utf-8','sc':None,'b':'local server unavailable'}
 await ws.send(json.dumps(res))
async def pump(relay, sid, lws, streams):
 # JPEG frames are binary; when the relay link is slow, older frames are
 # dropped and only the newest one is sent, so delay stops accumulating.
 # Text frames (input / signalling) are never dropped.
 latest = None
 sender = None
 async def send_latest():
  nonlocal latest, sender
  try:
   while latest is not None:
    frame = latest; latest = None
    await relay.send(json.dumps({'t':'wsb','id':sid,'d':base64.b64encode(frame).decode()}))
  except Exception: pass
  finally:
   sender = None
   if latest is not None:
    sender = asyncio.ensure_future(send_latest())
 try:
  async for msg in lws:
   if isinstance(msg, bytes):
    latest = msg
    if sender is None: sender = asyncio.ensure_future(send_latest())
   else: await relay.send(json.dumps({'t':'ws','id':sid,'d':msg}))
 except Exception: pass
 finally:
  streams.pop(sid, None)
  if sender is not None: sender.cancel()
  try: await relay.send(json.dumps({'t':'ws-close','id':sid}))
  except Exception: pass
async def open_stream(relay, frame, port, streams, tasks):
 sid=frame['id']; url=f"ws://127.0.0.1:{port}{frame['p']}"
 headers={}
 if frame.get('cookie'): headers['Cookie']=frame['cookie']
 try:
  if headers:
   try: lws=await websockets.connect(url, max_size=None, additional_headers=headers)
   except TypeError: lws=await websockets.connect(url, max_size=None, extra_headers=headers)
  else: lws=await websockets.connect(url, max_size=None)
 except Exception:
  try: await relay.send(json.dumps({'t':'ws-close','id':sid}))
  except Exception: pass
  return
 streams[sid]=lws
 task=asyncio.ensure_future(pump(relay, sid, lws, streams)); tasks.add(task); task.add_done_callback(tasks.discard)
async def run():
 c=config(); name=c['pc_name']; secret=c['host_secret']; url=c['relay_url'].rstrip('/')+f'/agent/{name}'; port=int(c.get('port',8443))
 delay=1
 while True:
  streams={}
  try:
   async with websockets.connect(url, max_size=None, ping_interval=20) as ws:
    await ws.send(json.dumps({'secret':secret})); ready=json.loads(await ws.recv())
    if ready.get('type')!='ready': raise RuntimeError('relay authentication failed')
    delay=1; tasks=set()
    async for message in ws:
     try: frame=json.loads(message)
     except Exception: continue
     if not isinstance(frame,dict): continue
     kind=frame.get('t')
     if kind=='req':
      task=asyncio.ensure_future(proxy(ws, frame, port)); tasks.add(task); task.add_done_callback(tasks.discard)
     elif kind=='ws-open':
      task=asyncio.ensure_future(open_stream(ws, frame, port, streams, tasks)); tasks.add(task); task.add_done_callback(tasks.discard)
     elif kind=='ws':
      lws=streams.get(frame['id'])
      if lws is not None:
       try: await lws.send(frame['d'])
       except Exception: pass
     elif kind=='ws-close':
      lws=streams.pop(frame['id'], None)
      if lws is not None:
       try: await lws.close()
       except Exception: pass
     else: print('relay message received; local proxy integration pending')
  except Exception as error:
   for lws in list(streams.values()):
    try: await lws.close()
    except Exception: pass
   print(f'relay disconnected: {type(error).__name__}; retrying')
   await asyncio.sleep(delay + random.random()); delay=min(delay*2,30)
if __name__=='__main__': asyncio.run(run())