# The Logic Boole 16 with PulseView and sigrok-cli

[sigrok](https://sigrok.org) is the open-source suite for logic analyzers: PulseView is its window with
waveforms and protocol decoders, and `sigrok-cli` is its command line. The board works with both, in two ways.

| Way | What you do | What you need |
|---|---|---|
| **Through files** | Capture with the board's own software, open the file in PulseView or sigrok-cli | `pipx install logicboole` and any PulseView or sigrok-cli |
| **With the driver** | Capture from PulseView or sigrok-cli directly | A [ready-made download](#ready-made-downloads) for macOS or Linux, or your own build |

## Through files

    logicboole capture bus.sr -r 10e6 -t 0.5        # half a second at 10 MS/s
    pulseview bus.sr
    sigrok-cli -i bus.sr -P i2c:sda=A0:scl=A1

This uses everything the board's software has (triggers of several stages, the glitch filter, the 750 MS/s
design), and needs no build. `logicboole capture --help` lists the options.

## With the driver

The driver is named `logic-boole-16`. It is not in the sigrok project's releases yet, so for now it comes in our
copy of their library: as a ready-made download, or built from source. It loads the board's firmware and FPGA design
itself when the board is plugged in.

### Ready-made downloads

PulseView and `sigrok-cli` with the driver and all of sigrok's protocol decoders. Nothing to build, and no other packages
needed. The first start fetches the board's firmware, so be online that once.

**macOS 13 or later.** In Terminal:

    [ "$(uname -m)" = arm64 ] && chip=apple-silicon || chip=intel
    curl -L -o /tmp/lb16.zip \
        https://github.com/mgwalkerjr95/logic-boole-16-sigrok/releases/download/v2/PulseView-LB16-2-macos-$chip.zip
    ditto -x -k /tmp/lb16.zip /Applications
    open /Applications/PulseView-LB16.app

`sigrok-cli` is inside the app. To use it as in the examples below:

    alias sigrok-cli=/Applications/PulseView-LB16.app/Contents/MacOS/sigrok-cli

(The app is not notarized by Apple. Downloaded with a web browser instead of the commands above, macOS refuses to open it the
first time: go to System Settings > Privacy & Security, and choose Open Anyway.)

**Linux** (64-bit; Debian 12, Ubuntu 22.04, Raspberry Pi OS "Bookworm" or anything newer):

    base=https://github.com/mgwalkerjr95/logic-boole-16-sigrok/releases/download/v2
    curl -L -o pulseview-lb16 $base/PulseView-LB16-2-linux-$(uname -m).AppImage
    curl -L -o sigrok-cli-lb16 $base/sigrok-cli-LB16-2-linux-$(uname -m).AppImage
    chmod +x pulseview-lb16 sigrok-cli-lb16

    # let your user open the board, once
    ./sigrok-cli-lb16 --udev-rule | sudo tee /etc/udev/rules.d/60-logic-boole.rules
    sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=usb

    ./pulseview-lb16

`./sigrok-cli-lb16` is the `sigrok-cli` of the examples below. If either says that it needs FUSE, add
`--appimage-extract-and-run` as the first option.

Then go to [sigrok-cli](#sigrok-cli) or [PulseView](#pulseview). The checksums, the sources and the build scripts are on the
[download page](https://github.com/mgwalkerjr95/logic-boole-16-sigrok/releases).

### Building it yourself

**macOS** (with [Homebrew](https://brew.sh)):

    brew install autoconf automake libtool pkg-config glib libzip libusb python

**Debian, Ubuntu, Raspberry Pi OS:**

    sudo apt install git gcc g++ make autoconf autoconf-archive automake libtool pkg-config \
        libglib2.0-dev libzip-dev libusb-1.0-0-dev python3-dev

Then, on either, three parts: the library with the driver, sigrok's decoders, and sigrok-cli.

    export PKG_CONFIG_PATH=$HOME/sigrok-lb16/lib/pkgconfig:$PKG_CONFIG_PATH

    git clone -b logic-boole-16 https://github.com/mgwalkerjr95/libsigrok
    cd libsigrok
    ./autogen.sh
    ./configure --prefix=$HOME/sigrok-lb16 --disable-all-drivers --enable-logic-boole-16 --enable-demo \
        --disable-bindings
    make
    make install
    cd ..

    git clone https://github.com/sigrokproject/libsigrokdecode
    cd libsigrokdecode
    ./autogen.sh
    ./configure --prefix=$HOME/sigrok-lb16
    make
    make install
    cd ..

    git clone https://github.com/sigrokproject/sigrok-cli
    cd sigrok-cli
    ./autogen.sh
    ./configure --prefix=$HOME/sigrok-lb16 LDFLAGS="-Wl,-rpath,$HOME/sigrok-lb16/lib"
    make
    make install
    cd ..

(`LDFLAGS` makes sigrok-cli look for the library where it was just installed. Without it, on Linux, sigrok-cli
takes the system's libsigrok, which does not have the driver, or finds none.)

`$HOME/sigrok-lb16/bin/sigrok-cli` is the result. Put it first in this terminal's search path, or `sigrok-cli` in the
examples below starts the one that Homebrew or your system installed, which does not have the driver:

    export PATH=$HOME/sigrok-lb16/bin:$PATH
    sigrok-cli -L | grep logic-boole-16                 # one line: this is the right one

(To keep it for new terminals, add the `export` line to `~/.zshrc` on macOS or `~/.bashrc` on Linux.)

This builds two drivers, the board's and sigrok's demo device. Leave out `--disable-all-drivers --enable-logic-boole-16 --enable-demo` to build every driver sigrok has for
your other instruments.

On Linux, let your user open the board, once:

    sudo cp libsigrok/contrib/60-libsigrok.rules libsigrok/contrib/61-libsigrok-uaccess.rules /etc/udev/rules.d/
    sudo udevadm control --reload
    sudo udevadm trigger --subsystem-match=usb     # or unplug the board and plug it in again

### The two files the driver loads into the board

(The ready-made downloads bring or fetch these themselves.)

    mkdir -p ~/.local/share/sigrok-firmware
    cd ~/.local/share/sigrok-firmware
    curl -L -o logic-boole-16-firmware.img \
        https://github.com/mgwalkerjr95/logic-boole-16/releases/download/firmware-3/logic-boole-16-firmware-3.img
    curl -L -o logic-boole-16-gateware.bin \
        https://raw.githubusercontent.com/mgwalkerjr95/logic-boole-16/software-1.3.1/software/logicboole/data/gateware.bin

These are the files the board's own software loads. sigrok looks for them in `~/.local/share/sigrok-firmware`
and in the folder that `SIGROK_FIRMWARE_DIR` names.

### sigrok-cli

    sigrok-cli -d logic-boole-16 --scan                 # is the board there?
    sigrok-cli -d logic-boole-16 --show                 # its channels and settings

    # half a second at 10 MS/s, into a file for PulseView
    sigrok-cli -d logic-boole-16 --config samplerate=10m --time 500 -o bus.sr

    # 1.8 V logic: the threshold is half the logic voltage
    sigrok-cli -d logic-boole-16 --config samplerate=10m:voltage_threshold=0.9-0.9 --samples 1m -o bus.sr

    # wait for A0 to fall, keep a tenth of the capture from before it
    sigrok-cli -d logic-boole-16 --config samplerate=10m:captureratio=10 --samples 1m \
        --triggers A0=f -o bus.sr

    # until you press Enter
    sigrok-cli -d logic-boole-16 --config samplerate=10m --continuous -o bus.sr

    # capture and decode in one go
    sigrok-cli -d logic-boole-16 --config samplerate=1m --time 1000 --channels A0,A1 \
        -P i2c:sda=A0:scl=A1 -A i2c=address-write:data-write

| Setting | How it is given |
|---|---|
| Channels | `A0` ... `A7`, `B0` ... `B7`; groups `A` and `B` |
| Sample rate | `samplerate=`, 100 Hz to 200 MHz. The board samples at 200 MS/s divided by a whole number, and takes the nearest |
| Length | `--samples`, `--time` (milliseconds) or `--continuous`. End `--continuous` with Enter: Ctrl-C ends sigrok-cli at once, and the file then lacks its last part |
| Threshold | `voltage_threshold=1.65-1.65`: half the logic voltage, twice. With two different numbers (`0.8-2.0`, the highest low level and the lowest high level) the board's threshold is put midway. Within 0.3 V to 3.0 V on a V1.0.0 board and 0.3 V to 6.0 V on a V1.0.1. It starts at 1.65 V, for 3.3 V logic. One sigrok-cli call sets one threshold for both pods; PulseView sets each pod's |
| Trigger | `--triggers`, with `0`, `1`, `r` (rises), `f` (falls) and `e` (either edge) on any channels: `A0=f,A1=1`. One edge, with levels on other channels. The board's FPGA finds it, at any sample rate |
| Before the trigger | `captureratio=`, the percentage of the capture kept from before the trigger. The board holds its last 8184 changes of the inputs while it waits, so busy signals leave less, and so does a trigger that comes right after the start. The capture then has more from after the trigger: its length stays what you asked for |

### PulseView

<img src="images/pulseview.png" alt="PulseView capturing all 16 channels from a Logic Boole 16 at 100 MHz">

PulseView has to be built against the same library to see the driver. The [ready-made download](#ready-made-downloads)
is; the one from sigrok.org is not, and for that one, use the file route above.

Start it, open the device list, choose "Connect to Device", pick the driver `logic-boole-16`, the interface USB, and
"Scan for devices".

To build it yourself you also need the library's C++ part:

    # macOS: brew install doxygen glibmm@2.66 qt boost cmake ninja
    # Debian: sudo apt install doxygen libglibmm-2.4-dev qt6-base-dev qt6-svg-dev qt6-tools-dev qt6-l10n-tools \
    #             libboost-all-dev cmake ninja-build
    export PKG_CONFIG_PATH=$HOME/sigrok-lb16/lib/pkgconfig:$PKG_CONFIG_PATH
    # macOS only: add Homebrew's older glibmm to that path
    export PKG_CONFIG_PATH="$(brew --prefix glibmm@2.66)/lib/pkgconfig:$(brew --prefix libsigc++@2)/lib/pkgconfig:$PKG_CONFIG_PATH"

    cd libsigrok                                        # the C++ part of the library
    ./configure --prefix=$HOME/sigrok-lb16 --disable-all-drivers --enable-logic-boole-16 --enable-demo \
        --enable-cxx --disable-python --disable-ruby --disable-java
    make && make install && cd ..

    git clone https://github.com/sigrokproject/pulseview
    mkdir pulseview-build && cd pulseview-build
    cmake ../pulseview -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$HOME/sigrok-lb16 \
        -DCMAKE_PREFIX_PATH="$HOME/sigrok-lb16" -DCMAKE_INSTALL_RPATH=$HOME/sigrok-lb16/lib \
        -DDISABLE_WERROR=TRUE -DENABLE_TESTS=FALSE
    ninja && ninja install

(On macOS, add `;$(brew --prefix qt);$(brew --prefix)` inside the quotes of `CMAKE_PREFIX_PATH`; if `ninja`
stops at `ld: framework 'AGL' not found`, run `sed -i '' 's/ -framework AGL//g' build.ninja` and `ninja && ninja install`.)
On a Raspberry Pi 5 this takes about ten minutes; on an Apple Silicon Mac, under two.

Then start `$HOME/sigrok-lb16/bin/pulseview -d logic-boole-16`, or start it plain, open the device list, choose
"Connect to Device", pick the driver `logic-boole-16`, the interface USB, and "Scan for devices". The button with
the tools, right of the device's name, sets the threshold of both pods and how much is kept from before a
trigger. The button right of it (on some desktops it shows no picture) lists the channels by pod, A and B, each
with a threshold of its own. PulseView writes a threshold with one decimal: 1.65 V reads "L<1.6V H>1.6V".

Also with this sigrok build: [automated hardware tests in labgrid](labgrid.md) and
[sigrok-mcp-server](sigrok-mcp.md).

## What the driver leaves out

The board's own software does these and the sigrok driver does not: the 750 MS/s design, the glitch filter, the
capture clock, the Raspberry Pi's lines, pulse-width triggers, the TRIG IN pin and triggers of several stages.
Capture with `logicboole` and open the file when you need one of them.

In a live view, a quiet signal shows up late: the board sends its data in blocks of 16 kB, and a block of a signal
that seldom changes takes a while to fill. The capture itself is not affected.

One program uses the board at a time. Close the board's app, or the agent's MCP server, before capturing with
sigrok.

## When something does not work

| What you see | What to do |
|---|---|
| The scan finds nothing | Try another cable and port; a cable made only for charging carries no data. On macOS, choose Allow when asked "Allow accessory to connect?". On Linux, install the two rules above |
| "Failed to open resource 'logic-boole-16-firmware.img'" (or `...-gateware.bin`), "The firmware could not be loaded" | The two files are not where sigrok looks: see above. `sigrok-cli -l 5 -d logic-boole-16 --scan` prints the folders it tried |
| The driver is not in `sigrok-cli -L` | That `sigrok-cli` is another one, for example Homebrew's or your system's: run `$HOME/sigrok-lb16/bin/sigrok-cli`, or set `PATH` as above. Or it was built without the `LDFLAGS` above and uses the system's library: `sigrok-cli --version` then names libsigrok 0.5 |
| "Device only sent ... samples." with `--wait-trigger` | sigrok-cli does not count the samples from before the trigger. The file is whole; leave `--wait-trigger` out |
| "Failed to load decoder max7219" (or gpib, iec) on Linux | Those are old decoders of your system's own sigrok package, which sigrok looks through as well. It does no harm |
| The threshold reads 1.6 V | 1.65 V, written with one decimal |
| PulseView on macOS stops at "ld: framework 'AGL' not found" | Qt older than your Xcode. In `pulseview-build`, run `sed -i '' 's/ -framework AGL//g' build.ninja` and `ninja` again |
| "Another program is using the board." | The board's app, an agent's MCP server or another program has it. One program captures at a time |

The sigrok project does not maintain this driver. If something in it does not work, please tell us, not them:
https://github.com/mgwalkerjr95/logic-boole-16/issues.
