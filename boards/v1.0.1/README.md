# Logic Boole 16, board V1.0.1

Printed on the front and on the back: **V1.0.1**. The second build, 30 boards, December 2026. Thresholds from 0.3 to 6 V.

It has the copper of V1.0.0. What differs:

| What | V1.0.0 | V1.0.1 |
|---|---|---|
| Threshold range | 0.3 to 3 V in 0.764 mV steps | 0.3 to 6 V in 1.53 mV steps (R138 and R144 are 100 kΩ, R149 is 1 kΩ) |
| Comparators of pod B, U19 to U22 | TLV3502AIDR | MX3502S, as on pod A |
| R25 | Not fitted | 2 kΩ. The firmware reads it to tell the version |
| J8, the 40-pin stacking header | Soldered on | In the box, not soldered: solder it on to use the board on a Raspberry Pi |
| Printing | REV C · 2026 on the back | V1.0.1 on the front and the back, the names of the Pi bus jumpers, NOT ISOLATED |

It needs software 1.3.0 or later, which loads firmware 3.

| File | What it is |
|---|---|
| [docs/datasheet.pdf](docs/datasheet.pdf) | The datasheet. Printed from [datasheet.html](docs/datasheet.html) |
| [docs/quick-start.pdf](docs/quick-start.pdf) | From the box to a first capture, on two pages. Printed from [quick-start.html](docs/quick-start.html) |
| [hardware/logic-boole-16_v1.0.1_schematic.pdf](hardware/logic-boole-16_v1.0.1_schematic.pdf) | The schematic, eight sheets |
| [hardware/kicad/](hardware/kicad/) | The KiCad 10 project |
| [hardware/bom.csv](hardware/bom.csv) | The parts list |
| [hardware/fabrication/](hardware/fabrication/) | Gerber and drill files, and the parts list and placement file for JLCPCB |
| [hardware/3d/](hardware/3d/) | 3D model of the assembled board |
| [hardware/images/](hardware/images/) | Renders of the front and the back |

All versions: [../README.md](../README.md). Licenses: [the repository's README](../../README.md#license).
