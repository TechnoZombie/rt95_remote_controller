# RETEVIS RT-95 Remote Controller

### **Desktop app**

<div style="text-align:center">
  <img src="images/02.png" width="30%" style="margin: 0 0.5%;" alt="rt95 remote control gui">
  <img src="images/03.png" width="30%" style="margin: 0 0.5%;" alt="rt95 remote control gui">
  <img src="images/04.png" width="30%" style="margin: 0 0.5%;" alt="rt95 remote control gui">
</div>
<div style="text-align:center">
<img src="images/05.png" width="30%" style="margin: 0 0.5%;" alt="rt95 remote control gui">  
<img src="images/06.png" width="30%" style="margin: 0 0.5%;" alt="rt95 remote control gui">
<img src="images/07.png" width="30%" style="margin: 0 0.5%;" alt="rt95 remote control gui">
</div>

### **Android app**

<div style="text-align:center">
<img src="images/11.png" width="15%" style="margin: 0 0.5%;" alt="rt95 remote control gui">  
<img src="images/12.png" width="15%" style="margin: 0 0.5%;" alt="rt95 remote control gui">
<img src="images/13.png" width="15%" style="margin: 0 0.5%;" alt="rt95 remote control gui">
</div>

A Python desktop application for remotely operating and monitoring a Retevis
RT-95 through its microphone-port programming cable. It provides a virtual
microphone keypad and reads radio status and channel information back into the
GUI. Audio is handled separately.

## Current state

The keypad and radio-confirmed channel feedback have been used successfully
with an RT-95. Memory names and channel navigation have also been exercised on
the radio. The expanded settings monitor and individual programmable keys
should be checked against your radio and firmware; not every combination has
been verified on hardware.

The AnyTone AT-778UV might also work, but this application has not been tested
on that radio.

### Controls

- The numeric keypad, `*` and `#` send microphone keypresses.
- `PA`, `PB`, `PC` and `PD` invoke the functions programmed on the radio; the
  app does not assign their functions. `A/B` switches the selected VFO.
- `MEM.DOWN` and `MEM.UP` navigate programmed memories on the selected VFO,
  skip empty channels and wrap at either end. They require at least two
  programmed channels and the selected VFO to be in memory mode. The app
  enters the three-digit channel number and reads back the result. This is a
  temporary emulation/workaround: the physical microphone's UP and DOWN
  buttons use dedicated lines on the RJ45 plug rather than keypad commands.
- The scrollable `MEMORY LIST` grid has a button for every programmed channel,
  three per row, labelled with its name (`CH005` style if it has none).
  Pressing one enters its number on the selected VFO, which must be in memory
  mode, and confirms the result with the radio. The current channel is highlighted.
- `STATUS` requests an immediate status and live-state update.

The window is styled like a dual-band mobile radio: an LCD shows A and B side by
side (`MAIN` marks the selected VFO, `BUSY` marks COS activity) and lights up
when connected, with a hand-microphone keypad beside it. As on the radio, only the
selected VFO is shown when dual watch is off. The `DISPLAY` selector
switches the LCD between amber (default), white and dark backgrounds. The choice
is remembered in `.rt95_lcd_theme` in your user folder.

### Monitoring

The app shows the selected VFO, carrier-operated squelch (COS) activity for A
and B, and each side's memory channel or VFO mode. On connection it scans the
programmed-channel bitmap and reads channel names in the background. Names are
shown alongside channel numbers when available; reconnect to rescan after
changing the memory bank.

It also reads the model and firmware, volume, A/B squelch levels, dual-watch
setting, and the selected channel or VFO records: frequency, bandwidth,
repeater shift and offset/split, configured TX power, RX/TX tones and TX-disabled
setting. These are decoded settings, **not measured signal strength or RF
output power**. Values may be unavailable, delayed or stale if a read fails or
the radio changes while it is being queried.

## Requirements

- A Retevis RT-95 and a compatible microphone-port serial programming cable.
- Python 3 with Tkinter. Python 3.12 has been used with the application.
- [pySerial](https://pyserial.readthedocs.io/).
- Tested on Raspberry Pi 5 running Debian GNU/Linux 13 (trixie), and on
  Windows 11.

On Windows, from a PowerShell terminal in the project directory:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install pyserial
.\.venv\Scripts\python.exe .\rt95_gui.py
```

On a Raspberry Pi running Debian 13, from a terminal in the project directory:

```bash
sudo apt update
sudo apt install python3-tk python3-serial
python3 rt95_gui.py
```

Connect the cable and radio, select the radio's serial port in the app (for
example, `COM3` on Windows or `/dev/ttyUSB0` or `/dev/ttyACM0` on Linux), and
click **Connect**. Use **Refresh** if the port is not listed. On Linux, if
access to the serial port is denied, add your account to the `dialout` group
with `sudo usermod -aG dialout "$USER"`, then log out and back in. The
connection uses 9600 baud, 8 data bits, no parity and one stop bit (9600 8N1).
Close other software using the port before connecting.

## Android remote control

The Android app in `android/` controls the radio through an HTTP API provided by
the computer the cable is plugged into. Landscape mirrors the desktop layout;
portrait places the memory list between the display and microphone.

### 1. Start the API

Use one of these (only one program can use the serial port and API port):

```powershell
# Desktop window plus API
.\.venv\Scripts\python.exe .\rt95_gui.py --api

# No window, for example a Raspberry Pi without a screen
.\.venv\Scripts\python.exe .\rt95_server.py --serial COM3
```

On the Pi, use `python3 rt95_server.py --serial /dev/ttyUSB0`. `--serial` is
optional because the app can also choose a port and connect. `--api-port`
(default 8095) and `--api-host` (default all interfaces) work with both.

### Access token

The Android app must use the same token as the server. On first startup, the
server generates a token in `.rt95_api_token` in the server user's home folder.
To display it on the computer running the server:

```powershell
# Windows PowerShell
Get-Content "$HOME\.rt95_api_token"
```

```bash
# Raspberry Pi / Linux
cat ~/.rt95_api_token
```

Alternatively, set `RT95_API_TOKEN` **before starting the server**. Use a
long, randomly generated token consisting of printable ASCII characters without
spaces; the minimum is eight characters. For example, replace the placeholder
below with your own token:

```powershell
# Windows PowerShell: valid for this terminal and programs started from it
$env:RT95_API_TOKEN = 'YOUR_RANDOM_TOKEN'
.\.venv\Scripts\python.exe .\rt95_gui.py --api
```

```bash
# Raspberry Pi / Linux: valid for this shell and programs started from it
export RT95_API_TOKEN='YOUR_RANDOM_TOKEN'
python3 rt95_server.py --serial /dev/ttyUSB0
```

The environment variable takes precedence over the file but **does not change
it**. Restart the server after changing the variable. A server launched from an
IDE or another terminal only sees the environment of that process; set the
variable in its launch environment, or use the generated file token instead.
Keep tokens private and out of version control.

To start the headless server at boot on a Pi, create
`/etc/systemd/system/rt95.service`, adjusting the user and paths:

```ini
[Unit]
Description=RT-95 remote control server
After=network-online.target
Wants=network-online.target

[Service]
User=pi
WorkingDirectory=/home/pi/rt95_remote_controller
ExecStart=/usr/bin/python3 rt95_server.py --serial /dev/ttyUSB0
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Then run `sudo systemctl enable --now rt95`. By default this service uses
`/home/pi/.rt95_api_token`, not the home folder of the user running `sudo`.
Shell exports do not automatically reach systemd services.

To supply a custom token to systemd instead, create a protected directory and
edit a token file:

```bash
sudo install -d -m 700 /etc/rt95
sudoedit /etc/rt95/token.env
sudo chmod 600 /etc/rt95/token.env
```

Add `RT95_API_TOKEN=YOUR_RANDOM_TOKEN` to that file, replacing the placeholder.
Then run `sudo systemctl edit rt95` and add:

```ini
[Service]
EnvironmentFile=/etc/rt95/token.env
```

Restart with `sudo systemctl restart rt95`. The service now uses the custom
token instead of the generated file token.

### 2. Build and install the app

Android 8.0 or newer is required on the phone. To build the debug APK, install
Android Studio (including the Android SDK Platform 36 and platform tools) and a
JDK. JDK 21 has been used with this project. The Gradle wrapper downloads the
configured Gradle version and dependencies on the first build.

Open the `android` folder as a project in Android Studio and use **Build > Build
Bundle(s) / APK(s) > Build APK(s)**, or run the wrapper from a terminal:

```powershell
# Windows PowerShell, from the repository root
cd android
.\gradlew.bat :app:assembleDebug
```

```bash
# Linux, from the repository root
cd android
./gradlew :app:assembleDebug
```

The resulting file is `android/app/build/outputs/apk/debug/app-debug.apk`.
This is a debug-signed APK, not a Play Store release build.

If the SDK cannot be found, set `ANDROID_HOME` to its location, or configure
`sdk.dir` in the ignored `android/local.properties` file. Android Studio normally
configures this when the project is opened. Make sure `JAVA_HOME` points to the
JDK if Gradle cannot find it.

Copy the APK to the phone and open it, allowing installation from that source
when prompted. Alternatively, enable USB debugging, connect the phone and run
the following from the `android` folder, with `adb` on your PATH:

```powershell
adb install -r app\build\outputs\apk\debug\app-debug.apk
```

On Linux, use `adb install -r app/build/outputs/apk/debug/app-debug.apk`.
The `-r` option updates an existing installation when its signing key matches.

### 3. Connect

In the app, enter the server's LAN IP address (or its VPN address when away),
the port and the token. Allow inbound TCP 8095 through the server's firewall.

**Security:** traffic, including the token, is unencrypted HTTP. Use it only on
a trusted LAN or through a VPN, and never port-forward it to the internet.

A command accepted by the server is only queued; the app displays what the radio
reports afterwards. Commands are never retried automatically.

## Limitations and safety

- There is no audio transport or PTT control in the application. The
  documented microphone socket has a separate PTT line; verify the pinout and
  electrical interface before wiring external hardware.
- Captures from one RT-95 showed status bytes changing with PTT on A and B, but
  their meaning is not fully verified and the app does not display them as
  transmit indicators. Replaying a captured A-side status frame did not trigger
  PTT in a radio test. Status frames are not established serial PTT commands.
- COS indicates carrier/squelch activity, not signal strength. No S-meter or
  measured transmit-power display is implemented.
- Startup scanning and periodic reads share a half-duplex serial bus with
  control commands. Updates and button actions can be delayed; the radio
  remains the authority on its actual state. Read requests may be retried,
  but keypresses are not automatically retried because some keys toggle state.
- The app reads channel records rather than providing a channel editor. Key
  presses and programmable buttons can still change radio settings. Avoid
  sending arbitrary serial data or undocumented write and factory commands.
  Keep a separate backup of your radio's programming and calibration data.

## How it works

`rt95_core.py` holds the radio session and queues radio operations on a worker
thread. `rt95_gui.py` is its Tkinter interface, `rt95_server.py` its HTTP API
and headless runner, and `rt95_widgets.py` draws the LCD and front-panel keys.
`rt95_protocol.py` handles serial transport, status frames,
16-byte block reads and decoding. The GUI polls approximately every two seconds;
background scans and channel-detail reads are interleaved with other work.

The implementation draws on the `at778uv.c` AT-778UV/RT95 mic-bus driver by
[muurk](https://github.com/muurk), from
[Hamlib/Hamlib#2233](https://github.com/Hamlib/Hamlib/pull/2233), the
[AT-778UV / RT95 mic-bus research and instruction set](https://github.com/muurk/at778uv-rt95-mic-bus),
and the [CHIRP AnyTone AT-778UV driver](https://github.com/kk7ds/chirp/blob/master/chirp/drivers/anytone778uv.py)
for the radio's memory layout. The published firmware analysis primarily
describes an AT-778UV build; RT-95 firmware differs, so compatibility should
not be assumed beyond what has been tested.

## Troubleshooting and development

- If no port appears, check the cable, its driver and the radio connection.
  If the port cannot be opened, make sure another program is not using it.
- If status or channel names are unavailable, check the connection and the
  Activity panel; reconnect to restart the memory scan. The shared bus can
  produce malformed frames or timeouts.
- Serial traffic is appended to `rt95_raw_serial.log` in the working directory.
  Review it before sharing: it can contain radio configuration and activity.
- Run the unit tests from the project directory:

  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -v
  ```

  The tests use simulated serial traffic; they do not replace testing with a
  radio. The GUI layout test requires a working Tk display and may be skipped
  when one is unavailable.
