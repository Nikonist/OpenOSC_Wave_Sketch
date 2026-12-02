# Wave Sketch v1.0 for OpenOSC AWG

Freeware by Nikonist - version v1.0 - released 2026-11-29

Wave Sketch is a small Windows/desktop app for making your own arbitrary waveforms for the **ZOYI ZT706S** and **ZT703S** running the [OpenOSC](https://github.com/bve/OpenOSC) firmware. Draw a waveform with the mouse or type a formula, find the sample rate to set on the scope for the frequency you want, and save it as an OpenOSC AWG CSV file.

![Example waveforms](examples/preview.png)

## Features

- **Draw** freehand with the mouse, or click two points for a straight line
- **Formula** input with 17 presets (sine, square, ECG, chirp, sinc, AM, ...)
- **Edit tools**: Flat, Undo, Smooth, Normalize, Invert, Reverse, + Noise
- **Sample rate helper**: type the frequency you want and it shows the Sample rate to set with F2 on the scope, and the frequency the scope will show
- **ZT706S and ZT703S** point limits and sample rates
- **Save / open CSV** in the OpenOSC AWG format
- **Dark theme**
- Needs only Python, no extra packages

## Supported models

| | ZT706S | ZT703S |
|---|---|---|
| Points | 20-255 | 2-1024 |
| Output levels | 8-bit (byte = code x 255 / 4095) | 12-bit (codes used directly) |
| Max sample rate | 200 MS/s | 6.25 MS/s (10 MS/s with the CPU at 280/360 MHz) |
| Top frequency | 10 MHz at 20 points | 3.125 MHz (5 MHz) at 2 points |

The waveform repeats at **sample rate / points**. Rates and frequencies are nominal, as stated in the OpenOSC documentation.

## Download

Get the ready-to-run `WaveSketch v1.0.exe` from the [Releases](../../releases) page. Windows SmartScreen may warn about an unsigned program the first time: click **More info**, then **Run anyway**.

## Run from source

1. Install Python 3.8 or newer from [python.org](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.
2. Run:

   ```
   python wavesketch_v1.0.py
   ```

On Linux you may need the Tk package first, for example `sudo apt install python3-tk`.

## Build the .exe yourself

On Windows, double-click `build_exe.bat`. It installs PyInstaller (internet needed once) and creates `dist\WaveSketch v1.0.exe`, a single file that runs without Python.

## Using it

| Control | What it does |
|---|---|
| Flat (Ctrl+N) | Clears the board; Undo brings the old waveform back |
| Draw / Line | Drag to draw, or click start and end for a straight line |
| Undo (Ctrl+Z) | Steps back through your changes |
| Formula | Python syntax: `sin(x)`, `t**2` or `t^2`, `a if t < 0.5 else b` |
| Presets | Ready-made shapes |
| Sample rate helper | Model, desired frequency and points; shows what to set on the scope |
| Best points | Picks the point count that gets closest to the desired frequency |
| Save .csv (Ctrl+S) | Saves the waveform in the OpenOSC format |
| Open .csv | Loads an existing CSV to edit |

### Formula variables

- `t` - time from 0 to 1 over one period
- `x` - 2 x pi x t
- `i` - point index, `N` - number of points, `y` - current value
- Math: `sin cos tan exp log sqrt abs floor pi` ...
- Helpers: `sq(x) tri(x) saw(x) pulse(x, duty) noise() step(t, t0) gauss(t, c, w) sinc(x)`

The result should stay between -1 and +1. Values outside are clipped.

## Load a waveform on the scope

1. On the scope: **Generator -> Wave (F1) -> AWG file** once. This creates the `/openosc/AWG/` folder.
2. Copy your `.csv` files into `/openosc/AWG/` using the Recovery USB disk, eject, and start the app.
3. Select **Arbitrary -> Open AWG file**, pick a file and press **MENU** to load it.
4. Set the **Sample rate (F2)** shown by Wave Sketch, then **Output (F4)**.

The loaded waveform is kept in RAM only, so load it again after a restart.

## CSV format

One whole number from 0 to 4095 per line. Lines starting with `#` are comments, and the first other line may be a header such as `code`. Files must have 20-255 values on the ZT706S or 2-1024 on the ZT703S, lines of 64 characters or less, and a size of 64 KiB or less.

```
# my_wave - made with Wave Sketch v1.0
# 255 pts, ZT706S
code
2048
2098
...
```

## Example waveforms

The [examples](examples) folder has 15 ready-to-load 255-point waveforms: ECG, noisy sine, sine with glitch, chirp, damped ringing, RC charge and discharge, staircase, PWM ramp, half-wave and full-wave rectified sine, AM, sinc, UART "U" frame and triangle.

## License

Freeware by Nikonist.
