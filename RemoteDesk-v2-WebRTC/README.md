# RemoteDesk v2 — WebRTC edition

これは親フォルダにある v1（JPEG/WebSocket 試作）とは**別の実装**です。v1 の `host.py` や `client.html` を変更・再利用せず、v2 は WebRTC/H.264、RTCDataChannel、HTTPS、トークン認証を前提にします。

## 進行状況

| マイルストーン | 状態 | 内容 |
| --- | --- | --- |
| M1 | 実装済み・実機未検証 | WebRTC 映像（dxcam → aiortc → H.264） |
| M2 | 未実装 | DataChannel 入力と日本語配列スキャンコード |
| M3 | 未実装 | 解像度/FPS、統計、クリップボード、モニタ、再接続、スリープ抑止 |
| M4 | 未実装 | Tailscale HTTPS、トークン認証、常駐化 |

このフォルダは v2 を安全に始めるための分離済み基盤です。認証や TLS 証明書を作らずに待ち受けるサーバーは置いていません。未認証で画面・入力を公開する状態を作らないためです。

## 準備（まだサーバーは起動しません）

```powershell
Set-Location 'D:\Programming\remote desktop\RemoteDesk-v2-WebRTC'
Copy-Item .\config.example.json .\config.json
& 'C:\Users\user\AppData\Local\Python\pythoncore-3.14-64\python.exe' -m pip install -r .\requirements.txt
```

認証トークンは `config.json` に書かず、環境変数に設定します。

```powershell
$env:REMOTEDESK_TOKEN = 'nagisa121001'
```

## 実装順序

1. M1: `aiohttp` の HTTPS シグナリング、`dxcam` キャプチャ、`aiortc` の H.264 VideoTrack、ブラウザの `<video>` 表示と統計。
2. M2: DataChannel の入力と `SendInput`。未対応キーをログで確認する。
3. M3: 画質制御・再接続などの実用機能を、統計値で検証しながら追加する。
4. M4: Tailscale の証明書と Tailscale 側に限定した待受を設定し、未認証アクセスを拒否する。

v2 は HTTPS 証明書、Tailscale のホスト名、トークンを必要とします。`server.py` は、TLS 証明書と環境変数のトークンなしには起動しません。
