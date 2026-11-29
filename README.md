# Night Light

A small, simple blue light filter for Linux (X11), made on Kali with XFCE and an AMD card.
It warms the screen through the RandR gamma ramps, without root.

<p>
  <img src="screenshots/on.png" alt="Night Light switched on" width="360">
  <img src="screenshots/off.png" alt="Night Light switched off" width="360">
</p>

## Install

Needs an X11 session (not Wayland) and PyQt5 (`sudo apt install python3-pyqt5`).

    git clone https://github.com/poa8534-crypto/night-light.git ~/night-light
    cd ~/night-light
    python3 install.py

This adds the app menu entry and desktop icon, and starts Night Light at login.
Keep the folder where it is: the shortcuts point into it.

## Use

- Open it from the app menu or the "Night Light" desktop icon.
- Switch = on/off. Slider or Mild / Medium / Strong = warmth (also switches it on).
- Closing the window keeps it running in the panel. Panel icon: click opens or hides the window,
  middle click switches on/off, right click has the menu.
- Quit restores normal colours and remembers your choice for next time.
- "Start with my computer" starts it in the panel at login.
- If the screen ever stays warm after a crash: run `./nightlight.py --quit`, which restores normal
  colours even when nothing is running.

Command line: `nightlight.py [--toggle | --quit | --hidden]`

## Commands

    python3 install.py          # menu entry, desktop icon, autostart (all in your home folder)
    python3 install.py remove   # take them away again
    python3 -B -m unittest test_nightlight   # tests with a faked screen
    python3 kernel_gamma.py     # what the graphics driver is really showing (GAMMA_LUT at white)

Settings: ~/.config/night-light/settings.json
