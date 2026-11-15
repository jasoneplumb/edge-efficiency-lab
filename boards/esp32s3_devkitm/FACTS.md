# esp32s3_devkitm — facts

Measured, not assumed. **This is a host half only** (D10's pattern): everything
here was established against the pinned tree with no board on the bench. The
profile is `unproven` and stays that way until hardware rules on it.

Nothing below is a claim about how the silicon behaves. A green cross-build
proves the toolchain and the tree, never the board.

## Host facts (pinned tree, no hardware — measured 2026-08-20)

| Fact | Value | How established |
| --- | --- | --- |
| Board exists in Zephyr v4.3.1 | yes — `esp32s3_devkitm`, alongside `esp32s3_devkitc` and `esp32s3_eye` | `boards/espressif/` in the pinned tree |
| Toolchain | `xtensa-espressif_esp32s3_zephyr-elf` — **its own**, not the S2's | installed 2026-08-20; the SDK is modular and the S2 toolchain does not cover this part |
| Board target is **qualified** | `esp32s3_devkitm/esp32s3/procpu` (or `/appcpu`). A bare `-b esp32s3_devkitm` is **refused** | CMake: "Board qualifiers `/esp32s3` … not found", listing the two valid targets |
| `CONFIG_BOARD` under that target | `"esp32s3_devkitm"` — the **bare** name | build `.config`; the qualifier is a build concern only |
| Cross-build of `app` | passes — FLASH 135,336 B of 8 MB (1.61%), iram 10.19%, dram 11.42% | `west build -p always -b esp32s3_devkitm/esp32s3/procpu app` |
| Board-file naming | `app/boards/esp32s3_devkitm_esp32s3_procpu.overlay` — the target with `/` → `_`. The bare `esp32s3_devkitm.overlay` is **silently ignored** | **measured**: a probe overlay under the qualified name was reported as "Found devicetree overlay"; the C3's build finds its bare-named file, this build found nothing |
| Stock console | `zephyr,console = &uart0`; `&usb_serial { status = "disabled"; }` | board dts |
| ROM SHA-256 warning | the build emits `SHA256 digest is not appended`, same as every other target here | build log; see `boards/esp32c3_devkitm/FACTS.md` for what it means |

## The two traps, stated plainly

**A bare board name does not build.** The C3 and S2 are single-core and take
one. The S3 is dual-core, so every recipe pattern in this repo — `-b <board>` —
fails on it with an error that reads like a missing board rather than a missing
qualifier.

**The board-file convention does not fire under the bare name.** This repo's
rule is that `app/boards/<board>.overlay` lives "where Zephyr auto-applies
them". Under a qualified target the file Zephyr looks for is named for the
*target*, not the board, so a file named `esp32s3_devkitm.overlay` is picked up
by nothing and reports no error. The failure mode is a build that succeeds and
quietly ignores your configuration (D18).

That second one matters here specifically: the stock console is `uart0` with
`usb_serial` disabled, which is the same situation the C3 fixed with an
overlay. Whoever writes the S3's overlay must name it for the qualified target
or watch it do nothing.

## Not established — needs the board

Nothing in this section has been ruled on, and none of it should be guessed at
from the C3 or the S2:

- **Which console is reachable.** The stock choice is `uart0`. The DevKitM-1
  carries two USB ports — one through a USB-to-UART bridge chip, one native —
  but which one carries `uart0`, whether the native port enumerates under this
  Zephyr, and whether `usb_serial` works if enabled are all open. The C3's
  answer (native USB-Serial-JTAG) and the S2's answer (no USB console at all)
  are different from each other; there is no reason to assume the S3 matches
  either.
- **Flash and console port descriptors.** Unknown, so `profile.json` names
  none. The S3's USB-Serial-JTAG would likely share the C3's `303a:1001`, and a
  bridge chip would present its own vendor's descriptor entirely — which of
  those appears, and whether both do at once, is exactly the kind of thing D12
  says must be resolved by measurement.
- **Unattended flash.** Unknown. D4 makes this a recorded property, and there
  is nothing to record yet.
- **Serial discipline.** Whether DTR/RTS must be cleared before `open()`, and
  whether opening the port reboots the board, are per-family facts. The C3's
  rule is not transferable — the Jeff Probe and the Pico both proved that
  assuming one family's DTR behaviour on another is how a working device gets
  read as dead.
- **Dual-core implications.** Whether `appcpu` needs anything, and what the
  gate should assert on a two-core part, is unconsidered.

## What would make this `proven`

The board on the bench, its ports resolved by descriptor, `tools/smoke.py
--flash --attempt` driving a real flash and reading a real boot report with
strictly increasing ticks, and a human editing `status` in `profile.json` on
the strength of that verdict. Promotion is never something the tool does to
itself (D11).
