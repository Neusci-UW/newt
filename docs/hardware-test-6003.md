# USB-6003 loopback test (Windows)

Checks that a whole Complex Stimulus protocol, sent as one output, works on a real USB-6003.
The test is [tests/test_hw_6003.py](../tests/test_hw_6003.py).

You need a Windows PC, a USB-6003 with its USB cable, one short wire, Git and Python 3.12
(3.11 or later works).

## 1. Make it safe and wire it

1. **Disconnect everything from the DAQ's terminals**, above all the stimulus isolator and any
   preparation. The test drives ao0 up to 2 V.
2. Run one wire from **AO 0** to **AI 3**. No ground wire is needed: both are on the same device,
   and the test reads AI 3 against the DAQ's own ground (RSE).
3. Plug the DAQ straight into the PC, not through a hub.

## 2. Install the driver and check the wire

1. Install [NI-DAQmx](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html),
   including NI MAX, and restart.
2. Open **NI MAX**. Under **Devices and Interfaces**, the USB-6003 should be listed. Run **Self-Test**.
3. Open **Test Panels**. On **Analog Output**, set ao0 to 1 V. On **Analog Input**, read ai3 in
   **RSE** mode. It should read about 1 V.
4. Set ao0 back to **0 V** and close NI MAX, so it isn't holding the device.

If ai3 doesn't follow ao0, fix the wire before going on.

## 3. Get Newt

In PowerShell, in the folder where you keep code:

```powershell
git clone --recurse-submodules -b development https://github.com/Neusci-UW/newt
cd newt
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[nidaqmx,dev]"
```

This gets what has been pushed to `development`, not uncommitted work on another computer.

Check that Python sees the DAQ:

```powershell
.venv\Scripts\python -m newt --list-devices
```

Look for a line like `Dev1: USB-6003`. The test finds the name itself, so it needn't be `Dev1`.

## 4. Run the test

Close Newt if it's open. Keep the PC awake and leave the Newt windows that appear alone.

```powershell
.venv\Scripts\python -m pytest -v -s tests/test_hw_6003.py
```

If the wire goes to another input, say so first (here, ai1):

```powershell
$env:NEWT_6003_LOOPBACK = "ai1"
```

## 5. Read the result

| Test | A pass means | Write down |
|---|---|---|
| `the_longest_whole_protocol_output...` | 20 million samples were accepted and started within 60 s | The "took … s to write" time |
| `a_protocol_with_long_waits...` | One output covered all 4 trials, with steps within 0.5 ms of each other | The "step at" times |
| `pause_finishes...` | Pause let the current stimulus finish, and Resume sent the rest | The "step at" times |

**Skipped is not passed.** It means no USB-6003 was found: go back to `--list-devices`.

| If you see | Try |
|---|---|
| Resource reserved | Close NI MAX, Newt and anything else using the DAQ |
| "wasn't lined up", or `nan` step times | Check the wire and input with the NI MAX step above |
| "the device refused it", or "it never started" | Keep the full message: `FULL_MAX_SAMPLES` may need lowering |
| An error partway through | Try another USB port, turn off USB power saving, and run it again |

Save the whole PowerShell output, pass or fail.

## 6. Finish

In NI MAX, set ao0 to 0 V and check that ai3 reads about 0 V. Then remove the wire.
Reconnect the isolator only after that, with it switched off.

## What this doesn't check

- **A full-length run.** The first test starts the 67-minute output and stops it after about a second.
- **Unplugging USB or killing the app mid-stimulus**, which may leave the output at its last voltage.
- **What the output does at power-on.** Check NI's specifications before connecting an isolator.
- **The second output (ao1)**, the isolator, or real signals.
