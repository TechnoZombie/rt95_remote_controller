# RETEVIS RT-95 Remote Controller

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

`rt95_gui.py` contains the Tkinter interface and queues radio operations on a
worker thread. `rt95_widgets.py` draws the LCD and front-panel keys.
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
