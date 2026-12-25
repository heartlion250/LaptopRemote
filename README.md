# LaptopRemote

Control your Windows laptop from your phone over the same Wi-Fi: trackpad, keyboard and live screen, straight from the phone's browser. Nothing to install on the phone.

[العربية](#بالعربي)

<img src="docs/phone.png" width="280" alt="The remote on a phone: laptop screen, trackpad, mouse buttons and keys">

## Features

- **Trackpad:** tap to click, two fingers to right-click or scroll, tap then drag to drag.
- **Keyboard:** type from the phone keyboard in any language, with Ctrl, Alt, Shift, Win, arrows, shortcuts and media keys.
- **Live screen:** tap anywhere on it to click there, long-press to right-click, pinch to zoom. Several monitors are supported.
- **Starts with Windows** in the background, if you want.

The phone interface is in Arabic.

## Install

You need Windows and [Python 3](https://www.python.org/downloads/) (tick "Add python.exe to PATH" during setup).

1. On this page choose **Code > Download ZIP** and extract it.
2. Run `start.bat`. The first run downloads the libraries.
3. If Windows Firewall asks, allow **Private networks**.
4. Scan the QR code with your phone, on the same Wi-Fi.

| File | What it does |
|---|---|
| `start.bat` | Runs the tool, or shows the QR code if it is already running |
| `autostart-on.bat` | Runs it in the background and starts it with Windows |
| `autostart-off.bat` | Stops it and turns autostart off |

## Security

- A phone needs the access code, and only local network addresses are accepted. Five wrong codes block that device for a minute.
- **Traffic is not encrypted** (plain HTTP). Use it on a home network you trust, not on public Wi-Fi, and don't expose the port to the internet.
- Anyone with the code can control the laptop. To change it, delete `code.txt` and restart the tool.

## Limits

- It can't control the Windows lock screen or administrator (UAC) prompts.
- Programs running as administrator need the tool to run as administrator too.
- The laptop must be awake.

## Built with

[aiohttp](https://github.com/aio-libs/aiohttp), [pynput](https://github.com/moses-palmer/pynput) (LGPLv3), [mss](https://github.com/BoboTiG/python-mss), [Pillow](https://github.com/python-pillow/Pillow), [qrcode](https://github.com/lincolnloop/python-qrcode). They are downloaded during setup and keep their own licenses.

## بالعربي

<div dir="rtl">

تحكم في لاب ويندوز من الموبايل على نفس الواي فاي: ماوس وكيبورد وشاشة مباشرة من المتصفح، من غير ما تنزّل حاجة على الموبايل.

**التشغيل**

1. نزّل [Python 3](https://www.python.org/downloads/) وعلّم على "Add python.exe to PATH".
2. من فوق اختار **Code** وبعدها **Download ZIP**، وفك الضغط.
3. دوس مرتين على `start.bat`، ولو ويندوز سأل عن الـ Firewall اسمح للـ Private networks.
4. صوّر الـ QR بكاميرا الموبايل.

عشان تشتغل لوحدها مع ويندوز شغّل `autostart-on.bat`، وللإلغاء `autostart-off.bat`.

**مهم:** الاتصال مش مشفّر، فاستخدمها على واي فاي البيت مش واي فاي عام، وماتديش الكود لحد مش واثق فيه.

</div>

## License

[MIT](LICENSE)
