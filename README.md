# WiFi Talk

**Your iPhone or Android phone becomes your Windows or Mac computer's keyboard, trackpad, microphone and speaker, over your Wi-Fi.**

[![Watch the WiFi Talk demo](docs/demo.gif)](https://youtu.be/h5PTBmKwreI)

**[Try it on its page](https://wifi-talk.pages.dev)** · **[Watch the full video on YouTube](https://youtu.be/h5PTBmKwreI)**

<p align="center">
  <a href="https://github.com/ibnkabed/wifi-talk-app/releases/latest/download/WiFiTalk.exe"><img src="https://img.shields.io/badge/Windows-download%20WiFiTalk.exe-1E7BF5?style=for-the-badge" alt="Download the Windows companion"></a>
  &nbsp;
  <a href="https://github.com/ibnkabed/wifi-talk-app/releases/latest/download/WiFiTalk-Mac.dmg"><img src="https://img.shields.io/badge/Mac-download%20WiFiTalk--Mac.dmg-555555?style=for-the-badge&logo=apple&logoColor=white" alt="Download the Mac companion"></a>
  &nbsp;
  <a href="#iphone-from-a-windows-pc"><img src="https://img.shields.io/badge/iPhone-how%20to%20install-111111?style=for-the-badge&logo=apple&logoColor=white" alt="Install on iPhone"></a>
  &nbsp;
  <a href="https://github.com/ibnkabed/wifi-talk-app/releases/latest/download/WiFiTalk.apk"><img src="https://img.shields.io/badge/Android-download%20WiFiTalk.apk-2e7d32?style=for-the-badge&logo=android&logoColor=white" alt="Download WiFiTalk.apk for Android"></a>
</p>

You need two parts: the small companion on your computer (Windows or Mac), and the app on your phone.

No AI model, no account, no cloud: the phone app (iPhone or Android) and a tiny companion on the computer talk directly over your local network. The companion is an icon beside the clock (in the menu bar on a Mac) that does exactly what the phone says (type this, press these keys, move the mouse) and nothing else.

## What it does

Everything is on one screen of the phone app, the same on iPhone and Android:

- **Keyboard:** type in the box and every letter goes straight to the computer's active field, in any language the iPhone has. Below it are Esc, Tab, Ctrl, Shift, Alt and the arrow keys. Connected to a Mac, the keys become Ctrl ⌃, Opt ⌥, Cmd ⌘ and Shift ⇧.
- **Trackpad:** slide to move, tap to click, use two fingers to scroll and right-click, and tap, then slide, to drag.
- **Clipboard:** copy the iPhone's clipboard to the computer, or get the computer's clipboard on the iPhone.
- **Paste snippets:** saved texts typed into the computer with one tap.
- **Files:** browse the `WiFi Talk` folder inside the computer's Downloads, fetch a file to the iPhone, or send a file, a photo or a camera shot to the computer.
- **Microphone key:** the iPhone becomes the computer's microphone in every app there. This needs the free [VB-CABLE](https://vb-audio.com/Cable/) driver (on a Mac, [BlackHole](https://existential.audio/blackhole/) works too).
- **Headphones key:** the computer's sound plays on the iPhone or its headphones.
- **Restart and shut down**, with confirmation.

## Install

### Windows computer

1. Download `WiFiTalk.exe` from this repository's latest release.
2. Run it. It needs no installation and no administrator rights.
   - Windows SmartScreen may warn that the program is unsigned. Choose **More info**, then **Run anyway**.
   - When Windows Firewall asks, allow it on **private networks**.
3. Its icon appears beside the clock. Click it to see the computer's address and a 6-digit PIN. Right-click it for:
   - **Start with Windows**
   - **Unpair all phones**
   - **Close**

### Mac

It needs macOS 14.4 or later, on Apple silicon or Intel.

1. Download [`WiFiTalk-Mac.dmg`](https://github.com/ibnkabed/wifi-talk-app/releases/latest/download/WiFiTalk-Mac.dmg), open it and drag **WiFi Talk** to Applications.
2. Open it. The app is not signed with a paid Apple certificate, so macOS stops it the first time: open **System Settings › Privacy & Security**, scroll down and choose **Open Anyway**.
3. Its window shows the Mac's address and a 6-digit PIN, and its icon stays in the menu bar.
4. macOS asks for each permission when it is first needed:
   - **Accessibility**, to type and move the mouse. Turn on WiFi Talk in System Settings › Privacy & Security › Accessibility. After an update, remove it from that list and add it again.
   - **System Audio Recording**, only for the headphones key. Until it is allowed, the phone plays silence.
   - **Downloads folder**, only for files.
   - **Automation**, only for restart and shut down.

The phone app must be version 1.1 or later to show the Mac's keys.

### iPhone (from a Windows PC)

1. Download [Downloadal.exe](https://github.com/ibnkabed/wifi-talk-app/releases/latest/download/Downloadal.exe), the free tool for **installing iOS apps from Windows**. It needs Apple Devices (or iTunes) from the Microsoft Store. Windows SmartScreen may warn that it is unsigned: choose **More info**, then **Run anyway**.
2. Download [`WiFiTalk-unsigned.ipa`](https://github.com/ibnkabed/wifi-talk-app/releases/latest/download/WiFiTalk-unsigned.ipa): Downloadal picks it up from your Downloads folder by itself. Connect the iPhone by cable and unlock it, type your Apple Account in Downloadal (a free one is enough) and press **Install** beside WiFi Talk. Downloadal signs it with your account and installs it. It needs iOS 17 or later.
3. The first time, on the iPhone: turn on Developer Mode (Settings › Privacy & Security), then trust your account (Settings › General › VPN & Device Management).
4. Open WiFi Talk, then enter the computer's address and PIN. Both devices must be on the same Wi-Fi.

With a free Apple Account an installed app runs for 7 days. Downloadal renews it by itself every 5 days (a setting you can change) when the iPhone is on the same Wi-Fi (or the cable). Your password goes to Apple only, and is kept in Windows Credential Manager only if you tick "Remember". Downloadal's source code is in [ibnkabed/downloadal-desktop](https://github.com/ibnkabed/downloadal-desktop).

From a Mac, or to use another sideloading tool, `WiFiTalk-unsigned.ipa` stays in the release.

### Android

Download `WiFiTalk.apk` from the same release and open it on the phone (allow installing from your browser or file manager once). Enter the computer's address and the PIN its window shows.

## Security

- **Local network only:** the companion accepts connections only from the local network, never from the internet.
- **Pairing:** a phone pairs once with the PIN shown on the computer, and then uses a private token. After five wrong PINs, pairing locks for a minute. **Unpair all phones** makes a new PIN and drops every paired phone.
- **Fixed actions:** the companion runs only the fixed set of actions in [`WiFi Talk Desktop/windows/WiFiTalk.cs`](WiFi%20Talk%20Desktop/windows/WiFiTalk.cs) or [`WiFi Talk Desktop/mac/WiFiTalk.swift`](WiFi%20Talk%20Desktop/mac/WiFiTalk.swift), and nothing the phone could send runs a shell command or opens a program.

## Build it yourself

- **Windows:** run `WiFi Talk Desktop/windows/build.ps1`. It uses the C# compiler that ships with Windows, so there is no SDK to install. Then run `WiFi Talk Desktop/windows/test_companion.py` against the running program to check the protocol.
- **Mac:** run `bash "WiFi Talk Desktop/mac/build.sh"` with Xcode's command line tools; it is one Swift file with no package. `WiFi Talk Desktop/windows/test_companion.py` checks its protocol too, and [`.github/workflows/mac-test.yml`](.github/workflows/mac-test.yml) checks that every key, click and sound really arrives.
- **Android:** [`android/`](android), Kotlin and Jetpack Compose with Gradle. [`.github/workflows/android.yml`](.github/workflows/android.yml) builds it and presses every control in an Android emulator against the same `tests/mock_companion.py`.
- **iPhone:** [XcodeGen](https://github.com/yonaskolb/XcodeGen) with `ios/project.yml`; the app uses no third-party package. GitHub Actions builds both in [`.github/workflows/build.yml`](.github/workflows/build.yml), and [`.github/workflows/simulator-test.yml`](.github/workflows/simulator-test.yml) presses every control in the iOS simulator against `tests/mock_companion.py`.

## Protocol

There is one TCP connection on port 47831. Each frame is one byte of type, four bytes of big-endian length, then the payload:

| Type | Direction | Payload |
|---|---|---|
| 1 | both | JSON |
| 2 | phone → computer | The phone's microphone: float32, mono, 48 kHz |
| 3 | computer → phone | The computer's sound: float32, stereo, 48 kHz |
| 4 | both | A file being transferred, in pieces |

The phone first sends `{"hello":{"pin":"123456"}}` (or a saved token), then actions such as:

```json
{"id": 7, "do": [{"t": "keys", "k": "ctrl+t"}, {"t": "text", "s": "Hello"}]}
```

The companion answers a correct hello with `{"welcome":{"token":"...","name":"...","mic":true}}`; a Mac adds `"os":"mac"`.

## Support

A problem or a question? Write on the [support page](https://ibnkabed-support.pages.dev/?app=wifi-talk&lang=en), or choose Support in the app.

## License

MIT. See [LICENSE](LICENSE).

The [`downloadal/`](downloadal) folder is the source of `Downloadal.exe`, the free Windows tool on this repository's Releases, under its own license, GPL-3.0-or-later ([downloadal/LICENSE](downloadal/LICENSE)).

Copyright (c) 2026 IbnKabed
