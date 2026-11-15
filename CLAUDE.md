# edge-efficiency-lab — Project Instructions

Private repository: whole-board DC energy and wake behaviour of edge devices,
measured by an instrument separate from the device under test. First target:
the Arduino UNO Q. `SPEC.md` states the requirements, `docs/IMPLEMENTATION_PLAN.md`
orders the work, and `docs/VALIDATION.md` is the dated record of what was
checked and what was not. Update all three in the change that affects them.

**Nothing has been measured.** The first experiment is in `targets/uno-q/`,
imported verbatim from the UNO Q Power Lab archive, revision 0.1 (issue #1,
D25). The archive states that no physical test was performed in creating it.
Never write a power, timing or wake figure into this repository without the
trace that produced it, and label datasheet, upstream and default values as
candidates.

**One directory per device under test**, under `targets/`; a second device is
a sibling of `targets/uno-q/`. `targets/uno-q/PROCEDURE.md` is the archive's
README, renamed and otherwise as received: it is the build and test
procedure, and its relative paths resolve from `targets/uno-q/`. Change an
imported file only under an issue that says why, so the change reads as a
diff against what was received.

**Created from the [benchseed](https://github.com/jasoneplumb/benchseed)
template, and not a template itself.** Everything below "Quality Gate" about
ESP32 boards, Zephyr, board profiles and `bridge/` is inherited and kept as
received until issue #2 decides what it is for here. Two things inherited
from benchseed must not be renamed (the precedent is D22 in `h201`'s own
decisions file, not D22 here): the
`"benchseed: "` console prefix, which is the wire protocol the verbatim
captures in `tools/testdata/` contain, and `~/benchseed-flash-backup/`, a real
bench directory shared across projects.

## Quality Gate

**Enforced in CI** on every PR:

```bash
npx markdownlint-cli2   # ci job
make -C tools test      # ci job — smoke-harness self-test + verbatim-capture parse
python3 targets/uno-q/tests/test_analysis.py   # ci job — the analyzer's synthetic tests
```

The third needs no board and no pyserial. `host/capture.py` does need
pyserial (`targets/uno-q/host/requirements.txt`) and a recorder, and is not
run in CI.

**CI does not build the firmware** (docs/DECISIONS.md D6). A green run means
the markdown is clean, the harness's host tests pass and the analyzer's
synthetic tests pass — nothing more. The
cross-build with a cached SDK on a hosted runner is deferred work, not an
oversight.

**Bench-only — the smoke gate.** `tools/smoke.py` reads
`boards/<profile>/profile.json`, optionally flashes (`--flash`), and asserts
the boot report: at least two `"benchseed: "` JSON lines, the profile's board
name, strictly increasing ticks. It runs its own self-test before touching
the board, resolves every port by **USB descriptor, never by device name**
(D12), and refuses to write a unit with no backup on file — backups are a
dated series per unit (D13) and the gate names a command that satisfies it.
Run with the Zephyr venv on PATH:

```bash
python3 tools/smoke.py --flash --build-dir /tmp/bs-app
python3 tools/smoke.py --profile <a-not-yet-proven-profile> --attempt
```

Only a `proven` profile runs the gate. `--attempt` gathers a verdict on a
profile that is not yet proven — which is how a profile earns the status;
promotion is always a human edit to `profile.json`, never something the tool
does to itself. When the console is read through a bridge, the bridge's own
`"bridge: "` line is asserted too: its silence localizes the fault to the
bridge rather than the target.

**Local, before any PR touching `app/` or `bridge/`** — CI builds no
firmware (D6), so this is the only thing that proves it compiles.
Cross-build every profile the change affects:

```bash
export PATH="$HOME/zephyrproject/.venv/bin:$PATH"
export ZEPHYR_BASE=$HOME/zephyrproject/zephyr
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=$HOME/zephyr-sdk-0.17.4

west build -p always -b esp32c3_devkitm app -d /tmp/bs-app
west build -p always -b adafruit_feather_esp32s2_tft app -d /tmp/bs-app-s2

# bridge/ is firmware too — build it for every board it targets
west build -p always -b esp32c3_devkitm bridge -d /tmp/bs-bridge
```

Run from the repository root; the build tree stays outside the repo. A green
build proves the firmware compiles and links — never describe it as a passing
test.

## Toolchain (pinned)

Pins are forced by the Intel Mac (x86_64) host. **Do not bump casually.**

| Component | Version | Note |
| --- | --- | --- |
| Zephyr | v4.3.1 | newest Zephyr pinning an SDK with a macOS x86_64 build |
| Zephyr SDK | 0.17.4 | **last** SDK release shipping `macos-x86_64`; 1.0.x is aarch64-only |
| Python | 3.11.x (venv) | Zephyr's tested range |
| esptool | 5.3.1 | |

Workspace: `~/zephyrproject` (freestanding app layout — this repo is not a
west manifest repo). `native_sim` does not run on macOS; do not write code
that assumes a local simulator.

**The SDK is modular — one toolchain per architecture.** The C3 uses
`riscv64-zephyr-elf`; the S2 family is Xtensa and needs its own, installed
with:

```bash
~/zephyr-sdk-0.17.4/setup.sh -t xtensa-espressif_esp32s2_zephyr-elf
```

A missing-toolchain CMake error on a new board means this, not a broken
SDK.

## Board Profiles

A profile is `boards/<profile>/FACTS.md` + `boards/<profile>/RECIPE.md` +
`boards/<profile>/profile.json`, where `<profile>` is the Zephyr board name.
The devicetree overlay (`app/boards/<board>.overlay`) and board-specific
Kconfig (`app/boards/<board>.conf`) live where Zephyr auto-applies them;
everything else about a board lives in its profile. **On a board whose target
is qualified, those files are named for the target, not the board** — the S3
needs `app/boards/esp32s3_devkitm_esp32s3_procpu.overlay`, and a bare
`esp32s3_devkitm.overlay` is picked up by nothing and reports no error (D18). The two markdown files
are the human record and the JSON is what tooling consumes; they must not
disagree (D9).

`profile.json` names ports **by USB descriptor** — `vid` and `pid`, plus a
`serial` whenever VID/PID alone cannot pick one board out of what is attached.
That is not only two units of one family: **the C3 and the H2 both present
`303a:1001`**, because the descriptor identifies the on-die USB-Serial-JTAG
peripheral rather than the part, so both profiles pin a serial (D19). Never by
device name, which renumbers as devices enumerate (D12):

- `flash_port` — where the board is written
- `console_port` — where its output is read, **or**
- `console_via_bridge` — the name of another profile whose console port
  carries this board's output

Rules, inherited from benchloop the hard way:

- **Facts are measured, not assumed.** A datasheet value for a similar board
  is a candidate, recorded as such until this bench rules on it. Record
  nothing the hardware has not ruled on.
- **The flash path is a recorded property, not a requirement**
  (docs/DECISIONS.md D4). A profile states whether unattended flash exists
  and how; a board without it simply cannot run unattended loops.
- **A board the host cannot reach directly is read through a bridge**, and
  says so in its profile rather than being marked unobservable.

**`bridge/` is a bench instrument, not application firmware.** Built for the
C3, it forwards every byte arriving on `uart0` out the USB-Serial-JTAG
console verbatim — interpreting nothing, so a capture read through it stays
a verbatim capture of the target — and announces itself once at boot with a
`"bridge: "` line. Wire target TX → C3 **GPIO20**, share ground, listen-only,
and join **no** power pin. While a C3 carries `bridge/` it is not an app
board: its own gate stays red until `app` is reflashed, and a bench with one
C3 can read the target or gate the C3, not both.

## Serial discipline (per family)

**ESP32-C3 (on-die USB-Serial-JTAG):** DTR/RTS select download mode, not flow
control. pyserial asserts DTR at `open()` by default and silently parks the
board in the ROM downloader. Construct the port, clear both lines, then open:

```python
s = serial.Serial()
s.port, s.baudrate, s.timeout = port, 115200, 1
s.dtr = False; s.rts = False   # BEFORE open()
s.open()
```

Reset with `esptool --after watchdog-reset`, never `hard-reset` (no physical
RTS→EN wire). **Opening the port reboots the board** — measured on benchloop's
bench, repeatably. A harness must open the port first, then drive the
firmware; there is no attaching to a running board without restarting it.

**ESP32-H2 (on-die USB-Serial-JTAG, same `303a:1001` descriptor as the C3):**
the C3's rule **inverts** here, measured 2026-08-21 over four alternating
trials. Clearing DTR/RTS before `open()` is what *resets* the board
(`rst:0x15 (USB_UART_HPSYS)`, ticks from 0); leaving pyserial's defaults
asserted attaches to a running board mid-stream without resetting it, and does
**not** park it in the ROM downloader. Both are useful — the profile keeps the
clearing because a gate should observe a boot, not just liveness (D20) — but do
not carry either behaviour to another family. Board target is bare
(single-core), the toolchain is the C3's `riscv64-zephyr-elf`, the stock
console is `uart0` on GPIO24/23 and is overridden to `usb_serial` by
`app/boards/esp32h2_devkitm.overlay`. No Wi-Fi on this part — BLE and 802.15.4
only.

**ESP32-S2 (native USB OTG, no USB-Serial-JTAG):** under the pinned Zephyr
there is **no USB console at all** on this family — USB-OTG/USB-CDC is
unsupported (Zephyr issue #29394, quoted in the board's own devicetree), so
the console is `uart1`, reached through an external USB-TTL adapter or a
bridge board. On the TFT variant the console pins are **GPIO1 (TX) / GPIO2
(RX)**: the board `.dts` overrides the family pinctrl's GPIO39/38, so read
both files before wiring.

Console and execution are **measured** since 2026-08-19, read through a C3
running `bridge/` (D12) — see `boards/adafruit_feather_esp32s2_tft/FACTS.md`.
Measured too: the board has **no USB presence at all while firmware runs**,
under ESP-IDF as well as Zephyr, so there is nothing to attach to and no
port to wait for; and entering the downloader with valid firmware on flash
is the attended **hold BOOT, tap RESET, release BOOT** path. The
download-mode USB serial-number descriptor gave **three different answers
across sessions** — absent, the MAC, and `"0"` — so it is not a unit identity
at all on this family: the profile derives identity from the chip with
`unit_identity: esptool-mac` (D14). Do not assume C3 serial behaviour on this
family.

## The inherited constraint

Failures must be structured, never prose a human interprets. The template
firmware emits one JSON line per second with a stable `"benchseed: "` prefix;
`tools/smoke.py` parses it, emits exactly one JSON verdict, and proves its
own comparator can fail before trusting a pass. Keep that property in every
descendant: a `printk` a human reads is a hint, not a result.

## Decision loop

qsitu and intent run in this repo from inception, **untracked**: `.qsitu/`,
`.intent/`, `intent.config.yaml`, and `docs/cases/` are gitignored. The
committed record of conclusions is `docs/DECISIONS.md` — append-only, one
entry per decision. When the loop concludes something, write it there in the
same change.

## Git & Review Workflow

- Default branch: `mainline`. Branch prefixes: `feature/`, `fix/`,
  `refactor/`, `docs/`, `test/`. Conventional commits:
  `<type>(<scope>): <description>`.
- **GitHub repo: Private. Not a template.**
- Create a GitHub issue before starting work, and check for duplicates first.
- Add the `review-requested` label to PRs as a separate step after creation
  to trigger Claude review.
