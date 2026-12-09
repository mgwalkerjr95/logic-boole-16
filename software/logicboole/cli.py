# Copyright (C) 2026 Michael Walker
# SPDX-License-Identifier: GPL-3.0-or-later

"""The command line.

    logicboole                          the app: waveforms and protocol decoders in the browser
    logicboole check                    the first thing to run: checks this computer and the board, and says what
                                        to do about anything that is missing
    logicboole info                     what is on USB, and the board's settings
    logicboole capture FILE ...         one capture, written to each FILE (.sr .vcd .csv .lb16)
    logicboole capture --trigger "B0=r" FILE ...    the same, waiting for B0 to rise ("capture -h" lists it all)
    logicboole capture --fast A0-A3 -t 10ms FILE    four inputs at 750 MS/s (or a pod, "--fast A", at 375 MS/s)
    logicboole threshold A [B]          sets the thresholds, in volts
    logicboole inputs                   the 16 inputs as they are now
    logicboole board [REVISION]         which revision the board is taken for; with one (V1.0.1), sets it by hand
    logicboole selftest                 checks the path from the FPGA to the computer with its test pattern
                                        (selftest --fast: with the fast design)
    logicboole show FILE                what a saved capture (.lb16 or .sr) holds
    logicboole measure FILE A0 ...      periods, frequencies and pulse lengths read off a saved capture
    logicboole find FILE "A0=0 pulse ..50ns"     every moment in a saved capture that a trigger's text describes
    logicboole detect FILE              what is on each channel: I2C, SPI, serial, a clock, PWM
    logicboole plot FILE A0 A1 --from 1ms --to 2ms   a picture of a saved capture, as a PNG file
    logicboole decode FILE i2c scl=A1 sda=A0     what a protocol decoder finds in a saved capture (sigrok's
                                        decoders, through sigrok-cli; "logicboole decoders" lists them)
    logicboole convert IN OUT ...       a saved capture in other formats
    logicboole mcp                      a Model Context Protocol server, for an AI agent to use the board
    logicboole skill --install          the skill file that tells an AI agent how to use the board
    logicboole load                     loads the firmware and the FPGA's design again (or ones you built)
    logicboole unload                   sends the board back to its boot loader

A board that has just been plugged in is loaded by whichever command needs it first.  "logicboole COMMAND -h"
lists a command's options; --fake before the command uses a stand-in for the board; --json makes info, inputs,
threshold, board, capture, show, measure, find, detect, plot, decode and decoders print JSON for a program to read.
"""
import argparse
import json
import os
import signal
import sys
import time

from . import __version__, board as B, decode as D, fast as F, guide as G, trigger as T, usb
from .capture import CHANNELS, LB16_SAMPLES, Capture, TooLong, parse_names, writable
from .selftest import selftest, selftest_fast

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = G.SKILL
SKILLS = os.path.join("~", ".claude", "skills")    # where Claude Code looks for a user's skills
skill_file = G.skill_file


def number(text):
    """1M, 250k, 2.5G or a plain number."""
    scale = {"k": 1e3, "M": 1e6, "G": 1e9}.get(text[-1:])
    try:
        return float(text[:-1]) * scale if scale else float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("%s is not a number (1000, 250k, 1M and the like are)" % text)


def duration(text):
    """Seconds: 2, 0.5, 20ms, 100us, 50ns."""
    for unit, scale in (("ms", 1e-3), ("us", 1e-6), ("ns", 1e-9), ("s", 1.0)):
        if text.endswith(unit):
            text = text[:-len(unit)]
            break
    else:
        scale = 1.0
    try:
        return float(text) * scale
    except ValueError:
        raise argparse.ArgumentTypeError("a time is in seconds: 2, 0.5, 20ms, 100us")


def glitch(text):
    """--glitch: what capture() takes, or what is wrong with it in argparse's way."""
    try:
        return T.parse_filter(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def before_text(text):
    """--before as (seconds, None) for a time, or (None, samples) for a whole number of samples."""
    t = T.seconds(text)
    if t is not None:
        return t, None
    try:
        n = number(text)
    except argparse.ArgumentTypeError:
        n = None
    if n is None or n < 0 or n != int(n):
        raise ValueError("--before %s: write 50ms, or a whole number of samples." % text)
    return None, int(n)


def rate_text(rate):
    return "%.10g MS/s" % (rate / 1e6) if rate >= 1e6 else "%.10g kS/s" % (rate / 1e3)


def span(t):
    """A time for reading: 10 us, 2.5 ms."""
    for unit, scale in (("s", 1.0), ("ms", 1e-3), ("us", 1e-6)):
        if t >= scale:
            return "%.6g %s" % (t / scale, unit)
    return "%.6g ns" % (t * 1e9)


def hertz(f):
    for unit, scale in (("MHz", 1e6), ("kHz", 1e3)):
        if f >= scale:
            return "%.6g %s" % (f / scale, unit)
    return "%.6g Hz" % f


def levels(v):
    return "  ".join("%s %d" % (c, v >> i & 1) for i, c in enumerate(CHANNELS))


def durations(text):
    """Times separated by commas: 1ms,1.5ms,0.002."""
    return [duration(t) for t in text.split(",") if t.strip()]


def describe(cap):
    """Lines about what each channel did."""
    out, quiet, summary = [], [], cap.summary()
    for k, ch in enumerate(summary):
        if ch["changes"]:
            out.append("  %s: %d changes, the first at %.9g s; it starts %s"
                       % (cap.label(k), ch["changes"], ch["first"], "high" if ch["starts"] else "low"))
        else:
            quiet.append(k)
    if quiet:
        high = [cap.label(k) for k in quiet if summary[k]["starts"]]
        out.append("  no change on %s (%s)" % (" ".join(cap.label(k) for k in quiet),
                                              "high: " + " ".join(high) if high else "all low"))
    return out


def as_json(cap, files=()):
    return {"ok": cap.ok, "problems": cap.problems, "overflow": cap.overflow, "stopped": cap.stopped,
            "sample_rate": cap.rate, "samples": cap.samples, "seconds": cap.seconds,
            "trigger_sample": cap.trigger, "trigger_seconds": None if cap.trigger is None else cap.trigger / cap.rate,
            "thresholds": cap.thresholds, "channels": cap.summary(), "files": list(files), "info": cap.info}


def trigger_lines(cap):
    """What became of a capture's trigger, if it had one."""
    what = cap.info.get("trigger")
    if cap.trigger is not None:
        where = ("sample %d" % cap.trigger if cap.info.get("clock")
                 else "%.9g s into the capture (sample %d)" % (cap.trigger / cap.rate, cap.trigger))
        return ["  trigger%s: %s" % (" (%s)" % what if what else "", where)]
    if what:
        return ["  NOT TRIGGERED (%s): these are the last %d samples the board saw." % (what, cap.samples)]
    return []


def parser():
    p = argparse.ArgumentParser(prog="logicboole", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version="logicboole " + __version__)
    p.add_argument("--fake", action="store_true", help="use a stand-in for the board (nothing needs to be plugged in)")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    def command(name, text):
        return sub.add_parser(name, help=text, description=text)

    c = command("app", "the app in the browser (also what plain \"logicboole\" starts)")
    for q in (p, c):
        q.add_argument("--port", type=int, default=8016, help="the port the app is served on (8016)")
        q.add_argument("--host", default="127.0.0.1", help="0.0.0.0 makes the app reachable from other computers, "
                                                           "for a Raspberry Pi with no screen")
        q.add_argument("--no-browser", action="store_true", help="do not open a browser window")

    c = command("info", "what is on USB, and the board's settings")
    c.add_argument("--json", action="store_true")

    c = command("capture", "one capture, written to each FILE (.sr .vcd .csv .lb16)")
    c.epilog = ("The exit status is 0 for a capture as asked for, 1 if something went wrong (what is printed "
                "says what), and 3 for a capture that was saved but is not what was asked for: it overflowed, or "
                "--timeout passed before its trigger came (or, with --clock, before it had its samples).")
    c.add_argument("files", nargs="*", metavar="FILE")
    c.add_argument("-r", "--rate", type=number, help="samples a second: 200M, 100M, 50M, 10M, 1M (the "
                   "default), 250k ...; the board takes the nearest of 200 MS/s / 1, / 2, / 3 ...")
    c.add_argument("-t", "--time", type=duration, help="how long: 2, 0.5, 20ms (1 s is the default; with --fast, "
                                                       "10 ms)")
    c.add_argument("-n", "--samples", type=number, help="how many samples, in place of --time; 0: until Ctrl-C")
    c.add_argument("-a", type=float, metavar="VOLTS", help="pod A's threshold")
    c.add_argument("-b", type=float, metavar="VOLTS", help="pod B's threshold")
    c.add_argument("--raw", action="store_true", help="have every sample sent, not only the changes: for signals "
                                                       "that change at nearly every sample.  At 200 MS/s that is "
                                                       "all the board can pass on, and such a capture is short")
    c.add_argument("--test", nargs="?", const="8", metavar="SHIFT", help="the FPGA's test pattern in place "
                   "of the probes: a counter of the samples shifted right by SHIFT bits (8), checked word for word")
    c.add_argument("--trigger", metavar="WHAT", help="wait for this, and count the capture's length from it.  "
                   "\"B0=r\": B0 rises (f: falls, e: either).  \"A0=1 A1=0\": levels.  \"A2=f A0=1\": an edge "
                   "while a level holds.  \"A0=1 for 10us\": a level has lasted.  \"A0=1 pulse 100ns..1us\": a "
                   "pulse of that length has ended (\"..50ns\": at most, \"1us..\": at least).  \"in=r\": the "
                   "TRIG IN pin.  Up to four of these in turn: \"B7=f then B0=r\"")
    c.add_argument("--before", metavar="TIME", help="with --trigger: how much from before the trigger is kept, as "
                   "a time (5ms) or a number of samples.  A tenth of the length if not given; the board keeps "
                   "its last 8184 changes of the inputs while it waits")
    c.add_argument("--timeout", type=duration, metavar="TIME", help="with --trigger: stop waiting after this long "
                   "(Ctrl-C does it too).  The capture then holds what the board saw last")
    c.add_argument("--clock", metavar="INPUT=EDGE", help="a capture clock: \"A0=r\" keeps a sample at each rising "
                   "edge of A0 (f: falling, e: either), the circuit's own clock up to 50 MHz, in place of one "
                   "every so many nanoseconds.  The length is then a number of samples (-n), and --rate is only "
                   "what the files give as the clock's frequency")
    c.add_argument("--glitch", type=glitch, metavar="TIME", help="a glitch filter: \"20ns\" for every "
                   "input, or \"A0=20ns,B=1us\" for a channel and a pod (10 ns ... 1.25 us).  A change counts "
                   "once the input has held its new level for that long")
    c.add_argument("--pi", metavar="LINES", help="lines of the Raspberry Pi the board sits on, in place of probes: "
                   "\"i2c\" (SDA for A0, SCL for A1), \"uart\" (TXD for A2, RXD for A3), \"spi\" (MOSI, MISO, "
                   "SCLK, CE0 for A4 ... A7, CE1 for B0), \"all\", or single lines such as \"scl,gpio14\".  The "
                   "line's solder jumper on the board has to be closed")
    c.add_argument("--name", action="append", metavar="CH=NAME,...", help="names for channels, saved with the "
                   "capture: \"A0=SDA,A1=SCL\".  The app shows them, and measure, find, plot and decode take them "
                   "in place of A0 ... B7")
    c.add_argument("--fast", metavar="INPUTS", help="the fast design: four inputs at 750 MS/s (A0-A3, A4-A7, B0-B3 "
                   "or B4-B7), a pod at 375 MS/s (A or B) or all 16 at 187.5 MS/s (all).  The FPGA is loaded with "
                   "it first, and with the standard design again by the next capture without --fast.  Goes with "
                   "-t, -n, -a, -b, --raw and --test only")
    c.add_argument("--json", action="store_true")

    c = command("threshold", "sets the thresholds, in volts at the probe")
    c.add_argument("a", type=float, metavar="A", help="pod A's, and pod B's too if B is not given")
    c.add_argument("b", type=float, nargs="?", metavar="B")
    c.add_argument("--json", action="store_true")

    c = command("inputs", "the 16 inputs as they are now")
    c.add_argument("--json", action="store_true")

    c = command("board", "which revision the connected board is taken for, and where that comes from; with a "
                         "REVISION, sets it by hand for this board, on this computer, from now on")
    c.add_argument("revision", nargs="?", metavar="REVISION", help="%s, or \"auto\" to forget what was set by "
                   "hand and take what the board says again" % ", ".join(B.REVISIONS))
    c.add_argument("--json", action="store_true")

    c = command("selftest", "checks the path from the FPGA to the computer with the FPGA's test pattern")
    c.add_argument("--fast", action="store_true", help="check the fast design instead (it is loaded first)")
    command("check", "the first thing to run: checks this computer and the board, and says what is missing")

    c = command("show", "what a saved capture holds")
    c.add_argument("file", metavar="FILE", help="a capture saved as .lb16 or .sr")
    c.add_argument("--json", action="store_true")

    c = command("measure", "periods, frequencies and pulse lengths read off a saved capture")
    c.add_argument("file", metavar="FILE", help="a capture saved as .lb16 or .sr")
    c.add_argument("channels", nargs="*", metavar="CHANNEL", help="A0 ... B7, or the names the capture gives "
                                                                   "them; none: the channels that change")
    c.add_argument("--from", dest="start", type=duration, metavar="TIME", help="look at the capture from this "
                   "time on (seconds from its start: 0.5, 20ms, 100us)")
    c.add_argument("--to", dest="end", type=duration, metavar="TIME", help="and up to this time")
    c.add_argument("--list", type=int, default=0, metavar="N", help="also list the first N changes of these "
                   "channels, with their times")
    c.add_argument("--json", action="store_true")

    c = command("find", "every moment in a saved capture that a trigger's text describes: edges, pulses of a "
                        "length, levels that last, stages one after the other")
    c.add_argument("file", metavar="FILE", help="a capture saved as .lb16 or .sr")
    c.add_argument("text", metavar="TEXT", help="what to find, as a trigger is written: \"B0=r\", \"A0=0 pulse "
                   "..50ns\" (glitches), \"A1=1 for 100us\" (gaps), \"A3=f then A6=r\".  Channels by id or name")
    c.add_argument("--from", dest="start", type=duration, metavar="TIME", help="look from this time on (seconds "
                   "from the capture's start: 0.5, 20ms, 100us)")
    c.add_argument("--to", dest="end", type=duration, metavar="TIME", help="and up to this time")
    c.add_argument("--limit", type=int, default=20, metavar="N", help="list N at the most (20; the total is "
                                                                      "always counted)")
    c.add_argument("--json", action="store_true")

    c = command("detect", "what is on each channel of a saved capture: I2C, SPI, serial, a clock, PWM, or "
                          "steady; with the words that decode each bus")
    c.add_argument("file", metavar="FILE", help="a capture saved as .lb16 or .sr")
    c.add_argument("--json", action="store_true")

    c = command("plot", "a picture of a saved capture, as a PNG file: the channels over a time axis, with the "
                        "trigger, marks and what decoders found")
    c.add_argument("file", metavar="FILE", help="a capture saved as .lb16 or .sr")
    c.add_argument("channels", nargs="*", metavar="CHANNEL", help="ids or names; none: those that change in the "
                                                                   "part shown")
    c.add_argument("-o", "--out", metavar="FILE.png", help="where to write it (FILE with .png in place of its "
                                                           "ending if not given)")
    c.add_argument("--from", dest="start", type=duration, metavar="TIME", help="show from this time on (seconds "
                   "from the capture's start)")
    c.add_argument("--to", dest="end", type=duration, metavar="TIME", help="and up to this time")
    c.add_argument("--mark", type=durations, action="extend", default=[], metavar="TIME,...", help="lines at "
                   "these times, numbered 1, 2 ...: \"1.2ms,1.35ms\"")
    c.add_argument("--decode", action="append", default=[], metavar="WORDS", help="a row of what a decoder finds, "
                   "as decode takes it: \"i2c scl=A1 sda=A0\" (needs sigrok-cli)")
    c.add_argument("--width", type=int, default=1200, metavar="PIXELS", help="1200 if not given")
    c.add_argument("--json", action="store_true")

    c = command("decode", "what a protocol decoder finds in a saved capture: sigrok's decoders, run by "
                          "sigrok-cli, which has to be installed")
    c.add_argument("file", metavar="FILE", help="a capture saved as .lb16 or .sr")
    c.add_argument("decoder", nargs="+", metavar="DECODER [NAME=VALUE ...]", help="a decoder, then its channels "
                   "and options: \"i2c scl=A1 sda=A0\", \"uart rx=B0 baudrate=9600\", \"spi clk=A0 mosi=A1 "
                   "miso=A2 cs=A3\".  A second decoder goes on top of the first: \"i2c scl=A1 sda=A0 "
                   "eeprom24xx\".  \"logicboole decoders NAME\" lists a decoder's channels and options")
    c.add_argument("--only", metavar="CLASS,...", help="list only these classes of what was found (the JSON "
                   "names each one's class): \"address-write,data-write\", \"rx-data\", \"bit\".  Not "
                   "given: all that the last decoder found, except single bits")
    c.add_argument("--from", dest="start", type=duration, metavar="TIME", help="list what begins at this time "
                   "or later (seconds from the capture's start: 0.5, 20ms, 100us)")
    c.add_argument("--to", dest="end", type=duration, metavar="TIME", help="and before this time")
    c.add_argument("--limit", type=int, metavar="N", help="list N at the most")
    c.add_argument("--json", action="store_true")

    c = command("decoders", "the protocol decoders sigrok-cli has, or what one of them takes")
    c.add_argument("name", nargs="?", metavar="NAME", help="a decoder: its channels, its options and what it "
                                                           "reports")
    c.add_argument("--json", action="store_true")

    c = command("mcp", "a Model Context Protocol server on the standard input and output: an AI agent's program "
                       "starts this, and the agent then has the board's captures, measurements and decoders as "
                       "tools")
    c.add_argument("--dir", metavar="FOLDER", help="where the server keeps the captures it takes (a folder for "
                                                    "temporary files if not given)")

    c = command("skill", "the skill file that tells an AI agent how to use the board: printed, or installed "
                         "for Claude Code with --install")
    c.add_argument("--install", nargs="?", const=SKILLS, metavar="FOLDER", help="write it into FOLDER/%s/SKILL.md "
                   "(FOLDER: %s if not given, where Claude Code looks for skills; a project's .claude/skills "
                   "for that project only)" % (SKILL, SKILLS))

    c = command("convert", "a saved capture in other formats")
    c.add_argument("file", metavar="IN", help="a capture saved as .lb16 or .sr")
    c.add_argument("files", nargs="+", metavar="OUT", help=".sr .vcd .csv .lb16")

    c = command("load", "loads the firmware and the FPGA's design, also when they are running already")
    c.add_argument("--firmware", metavar="FILE.img", help="a firmware image you have built")
    c.add_argument("--gateware", default=B.GATEWARE, metavar="FILE.bin", help="an FPGA bitstream you have built")

    command("unload", "sends the board back to its boot loader")
    return p


def main(argv=None):
    try:
        args = parser().parse_args(argv)
        return run(args) or 0
    except KeyboardInterrupt:               # anywhere: one line, no traceback
        print("Stopped (Ctrl-C).", file=sys.stderr)
        return 130
    except FileNotFoundError as e:
        print("%s: there is no such file." % e.filename, file=sys.stderr)
        return 1
    except (B.BoardError, usb.UsbError, ValueError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1


def check(backend, stand_in):
    """The first thing to run with a board: this computer, then the board, each with what to do if it is missing.
    About five seconds.  Returns 0 if a capture can be taken."""
    print("Python %d.%d.%d: fine." % sys.version_info[:3])
    if backend is usb:
        usb.library()                       # says what to install if it is not there
        print("libusb: found.")

    def told(line):                         # what the person must know of, or answer, on the way; not each step
        if not line.startswith(("firmware: ", "FPGA: ")):
            print(line)

    found = B.look(backend, log=told)
    if found["state"] == "none":
        print("The board: not on USB.  Connect its USB-C socket to this computer and run this again.")
        return 1
    if found["state"] in ("noaccess", "other", "inuse"):
        print("The board: %s" % found["text"])
        return 1
    print("The board: on USB.")
    if backend is usb:
        had = os.path.exists(B.FIRMWARE) or os.path.exists(B.kept_firmware())
        B.firmware_image()                  # downloads it if it is not here
        print("The firmware: %s." % ("on this computer" if had else "downloaded, checked and kept on this computer"))
    with B.connect(backend=backend, log=told) as board:
        s, r = board.status(), board.registers()
        serial = board.dev.serial()
        print("Loaded: firmware version %d, FPGA design version %d%s."
              % (s["version"], r["version"], ", serial number %s" % serial if serial else ""))
        if s["speed"] == 3:
            print("USB: 5 Gbit/s.")
        else:
            print("USB: %s.  The board works on this link and carries about a ninth of what USB 3 carries: use "
                  "a USB 3 port and a USB 3 cable for signals that change more than about 10 million times a "
                  "second." % B.LINK.get(s["speed"], "?"))
        ok = True
        for fmt, rate, shift, seconds in (("rle", 200e6, 8, 0.5), ("raw", 10e6, 0, 0.2)):
            cap = board.capture(rate=rate, seconds=seconds * (0.02 if stand_in else 1), fmt=fmt, test=shift)
            ok = ok and cap.ok and not cap.overflow
            print("A capture of the FPGA's test pattern, %d samples at %s: %s."
                  % (cap.samples, rate_text(cap.rate), "every word right" if cap.ok and not cap.overflow
                     else "WRONG: " + "; ".join(cap.problems or ["it overflowed"])))
    if not ok:
        print("The board did not pass.  Try another USB port or cable, then \"logicboole selftest\".")
        return 1
    print("The board is ready.  \"logicboole\" opens the app.")
    return 0


def run(args):
    if args.fake:
        from . import fake
        backend = fake.FakeBus()
    else:
        backend = usb
    cmd = args.command or "app"
    say = (lambda line: print(line, file=sys.stderr))       # what is done to the board on the way: not the result

    if cmd == "app":
        from . import server
        return server.serve(backend, args.fake, args.host, args.port, not args.no_browser)

    if cmd == "mcp":
        from . import mcp
        return mcp.serve(backend, args.fake, args.dir)

    if cmd == "skill":
        return skill(args)

    if cmd == "decoders":
        return decoders(args)

    if cmd == "decode":
        return decode(args)

    if cmd == "measure":
        return measure(args)

    if cmd == "find":
        return find(args)

    if cmd == "detect":
        return detect(args)

    if cmd == "plot":
        return plot(args)

    if cmd in ("show", "convert"):
        cap = Capture.load(args.file)
        if cmd == "convert":
            for path in args.files:
                cap.save(path)
                print("wrote %s" % path)
        elif args.json:
            print(json.dumps(as_json(cap), indent=1))
        else:
            print("%s for %.9g s: %d samples%s" % (rate_text(cap.rate), cap.seconds, cap.samples,
                                                  "; thresholds %.2f V and %.2f V" % tuple(cap.thresholds)
                                                  if cap.thresholds else ""))
            print("\n".join(trigger_lines(cap) + describe(cap)))
        return 0

    if cmd == "check":
        return check(backend, args.fake)

    if cmd == "info":
        found = B.look(backend, log=say)
        code = 0 if found["state"] in ("ready", "boot", "unconfigured") else 1
        if args.json:
            print(json.dumps(found, indent=1))
            return code
        print(found["text"])
        if "firmware" in found:
            print("  firmware version %d%s" % (found["firmware"], ", FPGA design version %d" % found["design"]
                                               if "design" in found else ""))
        if "serial" in found:
            print("  serial number %s" % found["serial"])
        if found["state"] == "ready":
            print("  board %s (%s): thresholds from %g V to %g V"
                  % ((found["revision"], B.REVISION_FROM[found["revision_from"]]) + tuple(found["threshold_range"])))
            print("  thresholds: pod A %.2f V, pod B %.2f V" % (found["threshold_a"], found["threshold_b"]))
            print("  inputs now: %s" % levels(found["inputs"]))
        elif found["state"] in ("boot", "unconfigured"):
            print("  Any command that needs the board loads it; \"logicboole load\" does only that.")
        return code

    if cmd == "load":
        B.connect(backend=backend, log=print, firmware=args.firmware, gateware=args.gateware, reload=True).close()
        return 0

    if cmd == "board":
        return board_revision(backend, args, say)

    if cmd == "capture":
        if args.test is not None:           # "--test x.sr": a file, not the pattern's shift
            try:
                args.test = int(args.test)
            except ValueError:
                args.files.insert(0, args.test)
                args.test = 8
        for path in args.files:             # a file that cannot be written fails before the capture, not after
            writable(path)
        if args.before is not None:
            before_text(args.before)
        lb16_fits(args)
        if not args.files:
            say("No FILE given: the capture is shown, not saved.")
        args.names = {}
        for text in args.name or ():        # and so does a name that cannot be given
            args.names.update(parse_names(text))
        named = Capture(1, (), ())
        for k, (_, name) in T.pi_names(T.pi_lines(args.pi)).items():   # the Pi's lines are named after them
            named.names[k] = name
        named.set_names(args.names)
        if args.trigger and named.names != CHANNELS:    # the trigger may use the names: the board is given ids
            from .search import with_ids
            args.trigger = with_ids(named, args.trigger)

    with B.connect(backend=backend, log=say) as board:
        if cmd == "unload":
            board.unload()
            boot = backend.open_device(B.IDS_BOOT, wait=5)   # it is back on USB within about a second
            if boot is None:
                raise B.BoardError("The board did not return to its boot loader: unplug it and plug it in again.")
            boot.close()
            print("The board is back in its boot loader.")
        elif cmd == "threshold":
            a, b = board.set_thresholds(args.a, args.a if args.b is None else args.b)
            if args.json:
                print(json.dumps({"threshold_a": round(a, 3), "threshold_b": round(b, 3)}))
            else:
                print("pod A %.3f V, pod B %.3f V" % (a, b))
        elif cmd == "inputs":
            v = board.inputs()
            print(json.dumps({c: v >> i & 1 for i, c in enumerate(CHANNELS)}) if args.json else levels(v))
        elif cmd == "selftest":
            ok = (selftest_fast if args.fast else selftest)(board, scale=0.02 if args.fake else 1.0)
            print("The capture path passed." if ok else "The capture path did NOT pass.")
            return 0 if ok else 1
        elif cmd == "capture":
            return capture(board, args)
    return 0


def board_revision(backend, args, say):
    """"logicboole board": the revision the connected board is taken for; with a name, sets it by hand for this
    board (kept by its serial number, B.save_revision()), and "auto" forgets that.  A change of revision changes
    what the duty cycles in the FPGA mean, so the thresholds are then set to where a loaded board starts."""
    name = args.revision
    if name is not None and name.strip().lower() != "auto":
        B.revision_of(name)                 # a name that is not a revision fails before the board is touched
    with B.connect(backend=backend, log=say) as board:
        serial, before = board.dev.serial(), board.revision
    if name is not None:
        B.save_revision(serial, None if name.strip().lower() == "auto" else name)
    with B.connect(backend=backend, log=say) as board:
        if board.revision is not before:
            board.set_thresholds(B.START_THRESHOLD, B.START_THRESHOLD)
        rev, where = board.revision, board.revision_from
        a, b = board.thresholds()
    if args.json:
        out = dict(rev.about(), revision_from=where, threshold_a=round(a, 3), threshold_b=round(b, 3))
        if serial:
            out["serial"] = serial
        print(json.dumps(out, indent=1))
        return 0
    print("Board %s%s (%s): thresholds from %g V to %g V."
          % (rev.name, ", serial number %s" % serial if serial else "", B.REVISION_FROM[where], rev.low, rev.high))
    if rev is not before:
        print("It was taken for %s: the thresholds are now set again, to %.2f V and %.2f V." % (before.name, a, b))
    if name is not None and where in ("given", "environment"):
        print("%s in the environment names the revision for this program, whatever is set here." % B.BOARD_ENV)
    return 0


def skill(args):
    text = G.skill_text()
    if args.install is None:
        sys.stdout.write(text)
        return 0
    folder = os.path.join(os.path.expanduser(args.install), SKILL)
    path = os.path.join(folder, "SKILL.md")
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = f.read()
    if old == text:
        print("%s is there already, as this version has it." % path)
        return 0
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print("%s %s." % ("updated" if old is not None else "wrote", path))
    if os.path.normpath(os.path.expanduser(args.install)) == os.path.normpath(os.path.expanduser(SKILLS)):
        print("Claude Code finds it in its next session.")
    return 0


def decoders(args):
    if args.name is None:
        found = D.decoders()
        if args.json:
            print(json.dumps(found, indent=1))
        else:
            for d in found:
                print("  %-20s %s" % (d["id"], d["name"]))
            print("%d decoders.  \"logicboole decoders NAME\" lists what one takes." % len(found))
        return 0
    d = D.about(args.name)
    if args.json:
        print(json.dumps(d, indent=1))
        return 0
    print("%s: %s.  %s" % (d["id"], d["name"], d["description"]))
    if "logic" in d["inputs"]:
        print("  reads the inputs")
    else:
        print("  goes on top of a decoder that gives it %s" % " or ".join(d["inputs"]))
    for c in d["channels"]:
        print("  channel  %s=CHANNEL   %s%s" % (c["id"], c["about"], "" if c["required"] else " (may be left out)"))
    for o in d["options"]:
        print("  option   %s=%s   %s%s" % (o["id"], o.get("default", "..."), o["about"],
                                         ": " + ", ".join(o["values"]) if "values" in o else ""))
    if d["classes"]:
        print("  reports  %s" % ", ".join("%s (%s)" % (c["id"], c["about"]) for c in d["classes"]))
    if d["outputs"]:
        print("  a decoder on top of it is given %s" % " or ".join(d["outputs"]))
    return 0


def decode(args):
    only = [w for w in args.only.replace(",", " ").split()] if args.only else None
    found = D.decode(args.file, args.decoder, only=only, start=args.start, end=args.end, limit=args.limit)
    if args.json:
        print(json.dumps(found, indent=1))
        return 0
    rows = found["annotations"]
    print("%s: %s, %d samples.  %s found %d%s" % (args.file, rate_text(found["sample_rate"]), found["samples"],
                                                 " ".join(args.decoder), found["total"],
                                                 ":" if rows else "."))
    if found["trigger_sample"] is not None:
        print("  the trigger is at %.9f s (sample %d)" % (found["trigger_seconds"], found["trigger_sample"]))
    several = len({r["decoder"] for r in rows}) > 1
    names = [r["decoder"] + "." + r["class"] if several else r["class"] for r in rows]
    width = min(max(map(len, names), default=0), 28)
    for r, name in zip(rows, names):
        print("  %13.9f s  %-*s  %s" % (r["start"], width, name, r["text"]))
    if found["total"] > len(rows):
        print("  ... and %d more." % (found["total"] - len(rows)))
    return 0


def measure(args):
    cap = Capture.load(args.file)
    m = cap.measure(args.channels or None, start=args.start, end=args.end, listed=max(args.list, 0))
    if args.json:
        print(json.dumps(m, indent=1))
        return 0
    print("%s: %s (a sample is %s), from %.9g s to %.9g s" % (args.file, rate_text(cap.rate),
                                                            span(m["sample_seconds"]), m["start"], m["end"]))
    if not m["channels"]:
        print("  no channel changes there")
    for c in m["channels"]:
        print("  %s: %d changes (%d rising, %d falling); %s at the start"
              % (cap.label(CHANNELS.index(c["channel"])), c["changes"], c["rising"], c["falling"],
                 "high" if c["starts"] else "low"))
        for key, name in (("period", "period"), ("high", "high for"), ("low", "low for")):
            v = c[key]
            if v is None:
                continue
            line = "      %-9s %s" % (name, span(v["median"]) if v["min"] == v["max"]
                                      else "%s ... %s, the median %s" % (span(v["min"]), span(v["max"]),
                                                                         span(v["median"])))
            if key == "period":
                average = c["average_frequency"]       # a steady clock between whole samples: the precise figure
                steady = (v["max"] - v["min"]) * m["sample_rate"] <= 2.5
                line += "  (%s%s%s)" % (hertz(c["frequency"]),
                                        "; %s on average over all of them" % hertz(average)
                                        if steady and abs(average / c["frequency"] - 1) >= 1e-3 else "",
                                        ", high %.4g %% of the time" % (100 * c["duty"]))
            print(line)
    for e in m["changes"]:
        print("  %13.9f s  %s %s" % (e["time"], cap.label(CHANNELS.index(e["channel"])),
                                     "rises" if e["level"] else "falls"))
    if m["changes"] and m["changes_total"] > len(m["changes"]):
        print("  ... and %d more changes." % (m["changes_total"] - len(m["changes"])))
    return 0


def find(args):
    from . import search
    cap = Capture.load(args.file)
    found = search.find(cap, args.text, start=args.start, end=args.end, limit=max(0, args.limit))
    if args.json:
        print(json.dumps(found, indent=1))
        return 0
    print("%s: \"%s\" found %d time%s from %.9g s to %.9g s (a sample is %s)%s"
          % (args.file, found["find"], found["total"], "" if found["total"] == 1 else "s", found["start"],
             found["end"], span(found["sample_seconds"]), ":" if found["found"] else "."))
    for f in found["found"]:
        line = "  %13.9f s" % f["time"]
        if "span" in f:
            line += "   %s after the first stage (at %.9f s)" % (span(f["span"]), f["first"])
        h = f.get("held")
        if h:
            line += "   %s %s, from %.9f s%s%s" % ("pulse" if "pulse" in found["find"] else "held", span(h["seconds"]),
                                                 h["start"], " (before the part looked at)" if h.get("before") else "",
                                                 ", still at the end" if h.get("to_end") else "")
        print(line)
    if found["total"] > len(found["found"]):
        print("  ... and %d more (--limit lists more)." % (found["total"] - len(found["found"])))
    h = found.get("held")
    if h and found["total"] > 1:
        print("  %s: the shortest %s, the median %s, the longest %s"
              % ("pulses" if "pulse" in found["find"] else "held", span(h["min"]), span(h["median"]), span(h["max"])))
    return 0


def detect(args):
    from . import detect as DT
    cap = Capture.load(args.file)
    found = DT.detect(cap)
    if args.json:
        print(json.dumps(found, indent=1))
        return 0
    print("%s: %s for %.9g s" % (args.file, rate_text(cap.rate), cap.seconds))
    for b in found["buses"]:
        if b["bus"] == "i2c":
            what = "I2C      SDA %s, SCL %s; %s" % (b["sda"], b["scl"], hertz(b["clock_hz"]))
        elif b["bus"] == "spi":
            what = "SPI      %s; mode %d, %s" % (", ".join("%s %s" % (r.upper(), b[r]) for r in ("clk", "cs", "mosi", "miso")
                                                         if r in b), b["mode"], hertz(b["clock_hz"]))
        else:
            what = "serial   %s at %d baud, %d%s1" % (b["rx"], b["baudrate"], b["data_bits"], b["parity"][0].upper())
        print("  %s; %d bytes\n             decode: %s" % (what, b["bytes"], b["decode"]))
    steady = {0: [], 1: []}
    for c in found["channels"]:
        k = CHANNELS.index(c["channel"])
        if c["kind"] in ("clock", "pwm"):
            print("  %s: %s, %s, high %.3g %% of the time" % (cap.label(k), "a clock" if c["kind"] == "clock" else "PWM",
                                                           hertz(c["frequency"]), 100 * c["duty"]))
        elif c["kind"] == "data":
            print("  %s: %d changes, no bus found (high %.3g %% of the time)" % (cap.label(k), c["changes"],
                                                                              100 * c["high"]))
        elif c["kind"] == "steady":
            steady[c["level"]].append(cap.label(k))
    if steady[0] or steady[1]:
        print("  steady: %s" % "; ".join("%s %s" % (" ".join(v), "low" if lvl == 0 else "high")
                                         for lvl, v in steady.items() if v))
    if not found["buses"]:
        print("  no I2C, SPI or serial bus decodes cleanly here.")
    else:
        print("  The wiring is a guess from the signals: check it.  To name these channels in a capture: --name %s"
              % ",".join(b["names"] for b in found["buses"]))
    return 0


def plot(args):
    from . import plot as P
    cap = Capture.load(args.file)
    annotations = P.decoded(args.file, args.decode, args.start, args.end, cap.seconds)
    png, info = P.plot(cap, args.channels or None, start=args.start, end=args.end, width=args.width,
                       marks=args.mark, annotations=annotations, title=os.path.basename(args.file))
    out = args.out or os.path.splitext(args.file)[0] + ".png"
    with open(out, "wb") as f:
        f.write(png)
    info["file"] = out
    if args.json:
        print(json.dumps(info, indent=1))
        return 0
    print("wrote %s: %s from %.9g s to %.9g s, %s a pixel" % (out, " ".join(info["channels"]), info["start"],
                                                             info["end"], span(info["seconds_per_pixel"])))
    if info["busy"]:
        print("  %s change more than once in a pixel in places, shown as bands: a shorter part (--from, --to) "
              "shows each edge." % " ".join(info["busy"]))
    for m in info["marks"]:
        print("  mark %d at %.9g s" % (m["mark"], m["time"]))
    if args.decode:
        print("  %d decoded results drawn" % info["annotations"])
    return 0


def lb16_fits(args):
    """Refuses, before the capture is taken, a length that an .lb16 file among its files cannot hold.  A capture
    of no set length (-n 0) is checked as it is saved instead (save())."""
    if not any(p.lower().endswith(".lb16") for p in args.files) or args.samples == 0:
        return
    if args.fast:
        rate = F.mode_of(args.fast).rate(F.FASTEST)
        count = round(args.samples) if args.samples is not None else round((args.time or 0.01) * rate)
    else:
        rate = B.nearest_rate(1e6 if args.rate is None else args.rate)[1]
        count = round(args.samples) if args.samples is not None else round(
            (1.0 if args.time is None else args.time) * rate)
        if args.trigger:                    # what is kept from before the trigger comes on top
            if args.before is None:
                count += count // 10
            else:
                t, n = before_text(args.before)
                count += n if t is None else round(t * rate)
    if count >= LB16_SAMPLES:
        raise ValueError("An .lb16 file holds 2^32 samples at most (%.4g s at %s), and this capture would have %d: "
                         "save it as .sr, .vcd or .csv, or make it shorter." % (LB16_SAMPLES / rate, rate_text(rate),
                                                                                count))


def save(cap, paths):
    """Writes the capture to each file, and returns the files written.  An .lb16 file that cannot hold it (a
    capture of no set length that ran long) is written as an .sr file of the same name in its place, so that
    nothing is lost."""
    written = []
    for path in paths:
        try:
            cap.save(path)
            written.append(path)
        except TooLong as e:
            instead = path[:-len(".lb16")] + ".sr"
            if instead not in paths:
                cap.save(instead)
                written.append(instead)
                print("%s  Written as %s in its place." % (e, instead), file=sys.stderr)
            else:
                print("%s  It is in %s." % (e, instead), file=sys.stderr)
    return written


class Progress:
    """What a capture is doing, on the standard error, for a person watching: waiting for its trigger, then how
    far it has got (on a terminal, once it has run for a second)."""

    def __init__(self, trigger=None, timeout=None, until_stopped=False, stream=None):
        self.stream = stream or sys.stderr
        self.trigger, self.timeout = trigger, timeout
        self.tty = self.stream.isatty()
        self.waiting, self.shown, self.line = False, None, False
        self.t0 = time.monotonic()
        if until_stopped:
            self.say("Capturing until Ctrl-C.")

    def say(self, text):
        self.clear()
        print(text, file=self.stream, flush=True)

    def clear(self):
        if self.line:
            self.stream.write("\r" + " " * 6 + "\r")
            self.line = False

    def finish(self, cap):
        """After the capture: a trigger that came between two looks at the board is still told of."""
        self.clear()
        if self.waiting and cap.trigger is not None:
            self.say("Triggered.")

    def __call__(self, part):
        if part is None:                    # the board waits for the trigger
            if not self.waiting:
                self.waiting = True
                self.say("Waiting for the trigger (%s)%s.  Ctrl-C stops."
                         % (self.trigger, ", %s at the most" % span(self.timeout) if self.timeout else ""))
            return
        if self.waiting:
            self.waiting = False
            self.say("Triggered.")
        if self.tty and time.monotonic() - self.t0 >= 1.0:
            percent = int(100 * part)
            if percent != self.shown:
                self.shown, self.line = percent, True
                self.stream.write("\r%3d %%" % percent)
                self.stream.flush()


def capture(board, args):
    if args.clock and args.samples is None:
        raise ValueError("With --clock the capture's length is a number of samples: -n 100000.")
    before = samples_before = None
    if args.before is not None:             # a time, or a number of samples
        before, samples_before = before_text(args.before)
    samples = None if args.samples is None else round(args.samples)
    if args.fast:                           # the fast design: it has the inputs, the length and the format only
        given = [name for name, value in (("--rate", args.rate), ("--trigger", args.trigger),
                                          ("--before", args.before), ("--timeout", args.timeout),
                                          ("--clock", args.clock), ("--glitch", args.glitch), ("--pi", args.pi))
                 if value is not None]
        if given:
            raise ValueError("--fast goes without %s: the fast design takes samples and sends them, and its rate "
                             "is set by how many inputs it takes." % " and ".join(given))
    asked = []
    old = signal.signal(signal.SIGINT, lambda *_: asked.append(1))     # Ctrl-C ends the capture; what it has is kept
    progress = Progress(args.trigger, args.timeout, until_stopped=samples == 0)
    try:
        if args.fast:
            cap = board.capture_fast(args.fast, seconds=0.01 if args.time is None else args.time, samples=samples,
                                     fmt="raw" if args.raw else "rle", test=args.test, a=args.a, b=args.b,
                                     cancel=lambda: bool(asked), progress=progress,
                                     log=lambda line: print(line, file=sys.stderr))
        else:
            cap = board.capture(rate=1e6 if args.rate is None else args.rate,
                                seconds=1.0 if args.time is None else args.time, samples=samples,
                                fmt="raw" if args.raw else "rle", test=args.test, a=args.a, b=args.b,
                                cancel=lambda: bool(asked), trigger=args.trigger, before=before,
                                samples_before=samples_before, timeout=args.timeout, clock=args.clock,
                                glitch=args.glitch, pi=args.pi, progress=progress)
    finally:
        progress.clear()
        signal.signal(signal.SIGINT, old)
    progress.finish(cap)
    if getattr(args, "names", None):
        cap.set_names(args.names)
    files = save(cap, args.files)
    # 3: saved, but not what was asked for
    code = 1 if not cap.ok else 3 if cap.overflow or cap.stopped == "timeout" else 0
    if args.json:
        print(json.dumps(as_json(cap, files), indent=1))
        return code
    print("%s: %d samples in %d words (%.1f MB), USB at %s; thresholds %.2f V and %.2f V"
          % ("a sample at each edge %s" % cap.info["clock"] if cap.info.get("clock")
             else "%s for %.9g s" % (rate_text(cap.rate), cap.seconds),
             cap.samples, cap.info["words"], cap.info["words"] * 4 / 1e6, cap.info["usb"], cap.thresholds[0],
             cap.thresholds[1]))
    if cap.info.get("fast"):
        print("  the fast design: inputs %s; the other inputs read low" % " ".join(cap.info["inputs"]))
    if cap.info.get("glitch_ns"):
        print("  glitch filter: %s" % ", ".join("%s %d ns" % (c, ns) for c, ns in zip(CHANNELS, cap.info["glitch_ns"])
                                                if ns))
    if cap.info.get("pi"):
        print("  the Pi's lines: %s" % ", ".join("%s is %s" % item for item in cap.info["pi"].items()))
    for line in trigger_lines(cap):
        print(line)
    if cap.overflow:
        print("  OVERFLOW: the signals made more data than the board and USB carry, or the computer did not take "
              "it fast enough.  The capture ends after %.9g s and is whole up to there.%s"
              % (cap.seconds, B.slow_link(cap)))
    if cap.stopped:
        print("  ended early: %s" % {"stopped": "Ctrl-C", "size": "it had grown too large",
                                     "timeout": "the time given with --timeout had passed"}[cap.stopped])
    for p in cap.problems:
        print("  WRONG: %s" % p)
    if args.test is not None:
        if cap.ok:
            print("  every word is the test pattern's")
    elif cap.samples <= 50e6 or cap.format == "rle" or cap.info.get("fast"):
        print("\n".join(describe(cap)))
    else:
        print("  The channels are not listed: going through more than 50 million raw samples takes a while.  "
              "--json lists them.")
    for path in files:
        print("wrote %s" % path)
    return code


if __name__ == "__main__":
    sys.exit(main())
