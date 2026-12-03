# RemoteDesk — Phase 1 LAN prototype

Windows PC の画面を Chromebook の Chrome で表示し、マウスとキーボードを送る最小構成です。音声・クリップボード・ファイル転送・マルチモニタ・インターネット公開は含みません。

## 起動

このフォルダで、Python 3.14 の実行ファイルを直接指定して依存関係を入れます。現在の `py` ランチャーが古い `C:\Python314\python.exe` を指す環境でも起動できるよう、以下では直接指定しています。

```powershell
& 'C:\Users\user\AppData\Local\Python\pythoncore-3.14-64\python.exe' -m pip install -r requirements.txt
& 'C:\Users\user\AppData\Local\Python\pythoncore-3.14-64\python.exe' .\host.py
```

表示された `http://<PC の LAN IP>:8765/` を、同じ LAN の Chromebook の Chrome で開きます。Windows Defender ファイアウォールの確認が出た場合は、**プライベート ネットワークだけ**を許可してください。パブリック ネットワークは許可しません。

## 使い方

1. Chromebook でページを開き、映像が出るまで待ちます。
2. 映像をクリックして、キーボード操作の対象にします。
3. 切断時はページ上部の「切断」を押すか、ホスト側で `Ctrl+C` を押します。

同時に操作できるブラウザは 1 台だけです。ホストは RFC1918 / ULA・リンクローカル・ループバック以外の接続を拒否しますが、Phase 1 は認証なしです。信頼できる同一 LAN だけで使い、ルーターのポート開放は行わないでください。

## 調整

既定値は JPEG quality 60、最大幅 1280、8 FPS です。映像が重い場合は、例えば次のように落とせます。

```powershell
& 'C:\Users\user\AppData\Local\Python\pythoncore-3.14-64\python.exe' .\host.py --fps 5 --max-width 960 --quality 45
```

UAC の確認画面と Windows のサインイン画面は、Windows のセキュア デスクトップのため表示・操作できません。Chromebook の特殊キーや日本語 IME の挙動も、Phase 1 の対象外です。

## 確認項目

- Chromebook に PC の画面が見える
- クリック、ドラッグ、ホイールが PC 側に反映される
- 英数字、Enter、Esc、矢印キーが PC 側に反映される
- 操作から画面反映までのおおよその遅延を記録する
