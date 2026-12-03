"""v3 device pairing and three-layer authentication; never logs credentials."""
import base64, json, secrets, time
from pathlib import Path
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

HASHER=PasswordHasher(); OTP_DIGITS=8
def b64(v): return base64.b64encode(v).decode()
def unb64(v): return base64.b64decode(v.encode(),validate=True)
class AuthStore:
 def __init__(self,path:Path,config:dict): self.path=path; self.cfg=config; self.data=self._load()
 def _load(self):
  return json.loads(self.path.read_text()) if self.path.exists() else {'devices':{},'passwords':{},'failures':{}}
 def _save(self): self.path.write_text(json.dumps(self.data,indent=2),encoding='utf-8')
 def set_passwords(self,connect:str,control:str):
  if len(connect)<12 or len(control)<12 or connect==control: raise ValueError('Use two different passwords of at least 12 characters.')
  self.data['passwords']={'connect':HASHER.hash(connect),'control':HASHER.hash(control)}; self._save()
 def issue_otp(self):
  self.data=self._load(); value=''.join(str(secrets.randbelow(10)) for _ in range(OTP_DIGITS)); self.data['otp']={'value_hash':HASHER.hash(value),'expires':time.time()+self.cfg['otp_ttl_seconds'],'attempts':0}; self._save(); return value
 def pair(self,name:str,otp:str,public_key_b64:str):
  self.data=self._load(); o=self.data.get('otp')
  if not o or time.time()>o['expires']: raise PermissionError('OTP expired')
  o['attempts']+=1
  if o['attempts']>self.cfg['otp_max_attempts']: self.data['otp']=None; self._save(); raise PermissionError('OTP locked')
  try: HASHER.verify(o['value_hash'],otp)
  except VerifyMismatchError: self._save(); raise PermissionError('OTP invalid')
  key=serialization.load_der_public_key(unb64(public_key_b64));
  if not isinstance(key,ec.EllipticCurvePublicKey) or key.curve.name!='secp256r1': raise ValueError('P-256 key required')
  did=secrets.token_urlsafe(18); self.data['devices'][did]={'name':name[:80],'public_key':public_key_b64}; self.data['otp']=None; self._save(); return did
 def challenge(self,device_id):
  self.data=self._load()
  if device_id not in self.data['devices']: raise PermissionError('Unknown device')
  return b64(secrets.token_bytes(32))
 def verify_signature(self,device_id,challenge,signature):
  item=self.data['devices'].get(device_id)
  if not item: return False
  try:
   key=serialization.load_der_public_key(unb64(item['public_key'])); sig=unb64(signature)
   if len(sig)==64: sig=encode_dss_signature(int.from_bytes(sig[:32],'big'),int.from_bytes(sig[32:],'big'))
   key.verify(sig,unb64(challenge),ec.ECDSA(hashes.SHA256())); return True
  except Exception: return False
 def check_password(self,kind,value,source):
  self.data=self._load(); now=time.time(); f=self.data['failures'].get(source,{'count':0,'until':0})
  if now<f['until']: raise PermissionError('Locked')
  try: ok=HASHER.verify(self.data['passwords'][kind],value)
  except (VerifyMismatchError,KeyError): ok=False
  if ok: self.data['failures'].pop(source,None); self._save(); return True
  f['count']+=1
  if f['count']>=self.cfg['password_max_attempts']: f['until']=now+self.cfg['lockout_base_seconds']*(2**(f['count']-self.cfg['password_max_attempts']))
  self.data['failures'][source]=f; self._save(); return False
 def revoke(self,device_id): self.data['devices'].pop(device_id,None); self._save()