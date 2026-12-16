# Decisions

Append-only log, one entry per decision, newest last. This file is the
committed record of what the untracked decision loop (qsitu + intent, see
`.gitignore`) concludes. Do not rewrite past entries; supersede them with new
ones.

## D1 — benchseed exists, and what it claims (2026-08-10)

A private GitHub template repo distilled from benchloop. Claim: bench
knowledge captured once as board profiles gets a new ESP32 project from
`gh repo create --template` to firmware on the board in one sitting. The
claim is verified intrinsically by the first follow-on project — which is why
this repo carries none of benchloop's evidence apparatus (see D6).

## D2 — the bench and toolchain are pinned (2026-08-10)

Intel Mac x86_64 forces Zephyr v4.3.1 + SDK 0.17.4 (the last macOS x86_64
SDK), Python 3.11 venv, esptool 5.3.1. Pins are facts of the bench, not
preferences; bumping any of them is a decision that belongs in this file.

## D3 — multi-board support is board profiles in one template (2026-08-10)

`boards/<profile>/` = `FACTS.md` (measured, not assumed) + `RECIPE.md`
(flash + console). Overlays and board Kconfig live in `app/boards/` where
Zephyr auto-applies them. Rejected: C3-only-for-now (defers the cost onto the
first S2 follow-on, defeating the one-sitting claim) and one-template-per-
family (stops bench facts and tooling fixes propagating).

## D4 — unattended flash is a recorded property, not a requirement (2026-08-10)

benchloop required an unattended-reset path because the loop was the project.
benchseed records, per profile, whether unattended flash exists and how
(C3: esptool auto-reset over USB-Serial-JTAG; S2 Feather TFT candidate:
TinyUF2 1200-baud touch, unmeasured). A board without it is not excluded; it
simply cannot run unattended loops, and its profile says so.

## D5 — the must-diverge is a self-test inside smoke.py (2026-08-10)

`tools/smoke.py` (Phase 2) will assert against a deliberately wrong expected
value and require the comparison to fail, ~10 lines. Rejected: benchloop-style
tripwire firmware images — apparatus that defends benchloop's claim, not this
one. The principle survives (a comparator that cannot go red proves nothing);
the fleet does not.

## D6 — ceremony deltas from benchloop (2026-08-10)

No RFCs (this file instead), no `docs/evidence/`, no coverage protocol, no
self-hosted runner, no governance tooling in-tree, CLAUDE.md an order of
magnitude smaller. CI lints markdown only; the firmware cross-build in CI
(cached SDK on a hosted runner) is deferred, not forgotten — adding it is a
future decision here.

## D7 — one overlay per board; no app-policy split (2026-08-10)

benchloop split measured hardware facts (board overlay) from application
policy (chosen nodes, in `app-policy.overlay` via `EXTRA_DTC_OVERLAY_FILE`).
benchseed folds both into `app/boards/<board>.overlay` — template minimalism
over taxonomy. A descendant that grows real measured geometry may reintroduce
the split; that is its decision, recorded in its copy of this file.

## D8 — the decision loop runs untracked from inception (2026-08-10)

qsitu and intent were started before the first commit (operator instruction),
and their artifacts — `.qsitu/`, `.intent/`, `intent.config.yaml`,
`docs/cases/` — are gitignored. benchloop published its `.qsitu/` model
deliberately; benchseed inverts that. Conclusions the loop reaches are
committed here, and only here.

## D9 — profiles carry a machine-readable profile.json (2026-08-10)

`boards/<profile>/profile.json` is what `tools/smoke.py` consumes: board
name, port glob, serial discipline flags, flash command, and a `status`
field — a profile marked `unmeasured` is refused with a structured error
rather than run on hope. `FACTS.md`/`RECIPE.md` stay the human record; the
JSON restates only what tooling needs, and the two must not disagree.

## D10 — the S2 graft is constrained by the pin, and the profile says so (2026-08-10)

Established against the pinned tree (not on glass): the board definition
exists (`adafruit_feather_esp32s2_tft` — the profile directory was renamed
to match, per D9's profile-key-is-board-name rule), the cross-build passes,
the SDK needed its Xtensa toolchain installed (the modular-SDK fact is now
in CLAUDE.md), and **USB-CDC is unsupported for ESP32-S2 in Zephyr v4.3.1**
— the console is `uart1`, so the boot report is unobservable over the USB
cable alone. Decision: the profile stays `unmeasured` and the smoke gate is
not weakened to accommodate the board. When the bench half runs, the console
assertion either runs through a real USB-RS232 adapter or is reported as
skipped — a flash-only result is not a pass. Rejected: unpinning Zephyr to
chase S2 USB-CDC support (the pin is a bench fact, D2, and newer SDKs drop
macOS x86_64 entirely).

## D11 — smoke refuses any profile that is not `proven` (2026-08-10)

The bench half of the S2 graft measured its flash path (ROM downloader over
native USB-CDC; no USB presence at all once Zephyr runs; unit flash was
fully erased at first contact, so TinyUF2 and the 1200-baud path do not
exist on this unit). That made the old binary `unmeasured`-vs-run refusal
dishonest in both directions: the S2 profile is no longer unmeasured, and it
still must not run the gate — there is no observable. `tools/smoke.py` now
refuses **any** profile whose status is not `proven`, echoing the status in
the structured refusal; the S2 profile records `console-unreachable`. A
profile earns `proven` only by passing the full gate on this bench.

## D12 — the console may come from a bridge board, and a profile therefore needs two ports (2026-08-19)

The S2's console became observable on this bench for the first time, through
an ESP32-C3 running `bridge/`: S2 header TX (GPIO1) → C3 GPIO20, shared
ground, listen-only, no power pin joined. The captured boot report carries
the correct board name and strictly increasing ticks, and because the S2 has
**no USB presence at all** while firmware runs, bytes arriving on the
bridge's port can only have crossed the wire — the capture is evidence of
execution, not of enumeration. The S2 profile moves from
`console-unreachable` to `console-via-bridge`; D10's constraint is lifted by
hardware, not by weakening anything.

Two consequences follow, and both are why the profile is **not** yet
`proven`:

**A profile can no longer assume one port.** The flash port (the S2's ROM
downloader, which exists only in download mode) and the console port (the
C3 bridge, always present) are different devices. `profile.json` carries a
single `port_glob` and `tools/smoke.py` reads one port; neither can express
this. The schema needs a flash port and a console port as separate fields,
with the console port optionally naming a bridge profile.

**Boards must be resolved by USB descriptor, never by device name.**
`port_glob: /dev/cu.usbmodem*` matches two devices as soon as a bridge is
attached, so `bench.py`'s `find_port` raises `port-resolution` — reachable
today on the C3 profile. Worse, names renumber: on this date the C3 and S2
swapped names mid-session and an esptool op went to the wrong board,
parking the bridge in its ROM downloader. Identity lives in VID/PID plus the
serial number (`303a:1001` for the C3's USB-Serial-JTAG, `303a:0002` for the
S2 downloader), and resolution must key on that.

Rejected: relaxing the gate so a bridge-read console counts as a pass
without the harness actually driving it. The gate asserts what it drives.

Also recorded, so it is not re-derived: the **Jeff Probe** (Black Magic
Probe firmware v1.6.2) does not work as a UART adapter on this bench — its
GDB interface answers RSP, but no pin on its serial header carried a byte in
loopback under either `convert_tdio` state. A plain USB-TTL adapter remains
the simplest path and would free the C3 to be an app board again.

## D13 — backups are keyed on identity *and* date, and taken before any overwriting session (2026-08-19)

The S2 unit was found carrying an unrelated ESP-IDF application built
2026-08-13 — six days after the graft was measured, and covered by no
backup. The 2026-08-10 backup for that unit records an *erased* flash, so it
proves a pre-state but would not have restored what was actually there.

The ritual changes on two points. Backups are taken **before any session
that will overwrite**, not only before the first flash of a new unit; and
the filename carries the MAC **and** a date and a short what
(`XX-XX-XX-XX-XX-XX-cue-tft-2026-08-19.bin`), because identity alone cannot
say *when*. Every backup is checked for non-`0xFF` content on capture: a
blank read and a genuinely blank flash are indistinguishable by size, and
only one of them is worth keeping.

This makes a unit's backup a series rather than a single file, which the
profile records in a table.

## D14 — unit identity is derived per profile, because the USB descriptor is not one everywhere (2026-08-19)

The flash-backup gate keyed on the USB serial-number descriptor. On the C3
that descriptor *is* the MAC, so it worked and the assumption went unnoticed.
On the ESP32-S2 the same descriptor returned three different values in two
days: **absent** (`ioreg`, 2026-08-10), the **MAC** (pyserial, 2026-08-19),
and **`"0"`** (pyserial, later that day, downloader entered by BOOT-hold). A
value that varies across sessions identifies nothing.

This was not cosmetic. The gate refused to write the S2 while looking for
`0*.bin`, with two valid backups sitting on disk under the unit's real MAC —
a refusal that was correct in form and wrong in substance, which is the
worst kind.

A profile now declares `unit_identity`: `usb-serial` or `esptool-mac`. The
esptool path reads the MAC from the chip with `--after no-reset`, so
identifying a unit does not knock it out of a ROM downloader the operator
entered by hand. Refusals name the identity source they used, so the next
failure of this kind is visible in the verdict rather than inferred.

Rejected: hardcoding the unit's MAC into the profile. Profiles are per
board-family; unit facts belong in FACTS.md, and pinning one there would tie
a family profile to a single board.

## D15 — the S2 profile is `proven`, and its gate depends on a second board (2026-08-19)

`adafruit_feather_esp32s2_tft` passed the full smoke gate on this bench —
flash and console assertion in one invocation, `flashed: true`,
`bridge_up: true`, ticks starting at 1 (the board was written and rebooted
inside the gate run, not observed already running). Under D11 that is what
earns `proven`, so the status is promoted.

Two properties of this `proven` are unlike the C3's and are recorded rather
than smoothed over:

- **It is not self-contained.** The gate cannot run without a second board
  carrying `bridge/`. `proven` here means "proven in this arrangement", and
  the profile names the bridge it depends on.
- **It has no unattended flash path.** Entering the downloader is the
  attended BOOT-hold, so the board cannot run unattended loops (D4) even
  though it now passes the gate. `proven` and `unattended` are different
  claims, and this profile separates them.

The bench consequence, stated plainly: with one C3 on the bench, that board
is either the bridge or the C3 gate's app board. Both profiles cannot be
gated in one session until a USB-TTL adapter or a second C3 arrives.

## D16 — establish a peripheral works under *some* stack before debugging ours against it (2026-08-19)

An attempt to let this bench rule on the S2's display controller — the
profile's last candidate-not-measured entry — ended with the panel dark
under every Zephyr configuration tried: node enabled, power rail hogged
before driver init, upstream's own `samples/drivers/display` unmodified, and
chip select moved from pinctrl `SPIM2_CSEL` to `cs-gpios`. Pin assignments
were checked against Adafruit's Arduino variant header and every one matches
Zephyr's board definition.

Flashing **CircuitPython 10.2.1** ended it in one step: Adafruit's own stack
reports `board.DISPLAY` 240x135, sets brightness, and `displayio` renders
without error — into a panel that shows nothing. **The panel on this unit is
faulty.** The controller is therefore unmeasurable here and stays a
candidate permanently; the `cue_tft: ST7789 up` line recorded earlier was a
foreign firmware rendering into the same dead panel.

The method rule, which is the part worth keeping: **when a peripheral cannot
be read back, establish that it works under some known-good stack before
attributing failure to the stack under test.** Four Zephyr iterations rested
on the unexamined assumption that the hardware worked. One vendor-stack
flash tested that assumption directly. The board's `write-only` MIPI-DBI bus
made this trap unavoidable from software alone: with no MISO, every display
call returns success whether or not a controller is listening, so a display
API on this board *cannot fail*. An API that cannot fail is not evidence
(D5).

The display code was reverted rather than kept. A template shipping
`"ready":true` for a panel that displays nothing would hand every descendant
a false positive — the exact failure this repo exists to prevent. What the
work leaves behind is the record above and one piece of harness hardening it
forced out: the gate now selects its own report kind (`report == "alive"`)
rather than asserting over every `benchseed:` line, so firmware may add
report kinds without silently changing what the gate means.

Also recorded, unrelated to this unit's fault: the board's own documentation
names `samples/drivers/display` and the lvgl sample as the way to test the
TFT, and **neither compiles** for this board — `__device_dts_ord_26
undeclared`, because the board ships the panel node `disabled` and the
samples never enable it. That is an upstream defect, reproducible on any
unit.

## D17 — the gate asserts liveness; other peripherals are recorded as facts, not assertions (2026-08-19)

With the display dead, the S2's remaining peripherals were surveyed for
something the bench could assert on instead. The survey used D16's rule —
readable or not — and the answer was mostly no:

- **Write-only** (NeoPixel, both LEDs): cannot fail, so cannot be evidence.
  Adding one would reproduce the display trap and ship it to every
  descendant.
- **Needs a human** (user button): breaks unattended loops (D4).
- **Not declared** (fuel gauge): the board doc mentions it; no devicetree
  node exists, and it would need a battery to read meaningfully.
- **Blocked upstream** (PSRAM): the board includes `esp32s2_wroom.dtsi`, a
  module with no PSRAM, while the silicon is ESP32-S2FNR2 with 2 MB
  embedded. `psram0` stays `size = <0x0>`, SPIRAM heaps fail to link, and
  forcing the size makes the board unable to reach its console at all.
- **Works** (core temperature): a real hardware read per fetch, 24.29 °C
  ambient rising to 28.29 °C under a fingertip. Quantized to 1.00 °C.

Decision: **the gate keeps asserting liveness only.** The temperature
sensor is the one peripheral that cleanly answers, and it is still not worth
a gate assertion — a 1 °C-resolution die reading on a bench board would fail
essentially never, and when it did it would be reporting on the room, not
the board. An assertion earns its place by being able to go red for a reason
someone would act on.

The general rule, which is what a template needs: **a profile records what
the bench measured; it does not become a conformance suite.** Peripheral
findings go in FACTS.md. Every assertion added here is inherited by every
descendant project, forever, and maintained by people who did not choose it.

Rejected: adding the NeoPixel as a "visible sign of life". It is exactly the
write-only, human-interpreted signal the inherited constraint forbids, and
today is the second time that trap was nearly walked into.

## D18 — a qualified board target renames the board files, silently (2026-08-20)

An ESP32-S3 is inbound, so the S3 was grafted as a **host half** first — D10's
pattern, established against the pinned tree with no board on the bench. The
toolchain (`xtensa-espressif_esp32s3_zephyr-elf`, its own, not the S2's) is
installed and `app` cross-builds clean. Two things the build taught, both of
which break patterns this repo states as flat rules.

**A bare board name does not build.** The S3 is dual-core, so Zephyr demands
`esp32s3_devkitm/esp32s3/procpu`. Every recipe here says `-b <board>`, and on
this part that fails with an error that reads like a missing board rather than
a missing qualifier. `CONFIG_BOARD` still resolves to the bare name, so the
gate's board-name assertion and `profile.json`'s `board` field are unaffected —
the qualifier is a build concern only.

**The board-file convention does not fire under the bare name, and says
nothing.** This repo's rule (D3, CLAUDE.md) is that `app/boards/<board>.overlay`
lives where Zephyr auto-applies it. Under a qualified target Zephyr looks for
the *target* name with `/` → `_`. Measured both ways: a probe overlay named
`esp32s3_devkitm_esp32s3_procpu.overlay` was reported as "Found devicetree
overlay"; the bare-named build found none and **still exited 0**.

That silence is the decision-worthy part. A wrong overlay name here is not a
build error, it is a build that succeeds while ignoring your hardware
configuration — the class of failure this repo exists to prevent, arriving
through a naming convention rather than through firmware. It matters
immediately: the S3's stock console is `uart0` with `usb_serial` disabled,
which is exactly what the C3's overlay exists to override.

Decision: **CLAUDE.md's overlay rule is amended to state the qualified-target
form**, and the S3 profile records both traps before hardware arrives. Rejected:
committing an S3 overlay now to "get ahead" — nothing has established which
console is reachable on this board, and the C3's answer (native USB-Serial-JTAG)
and the S2's (no USB console at all) differ from each other, so there is no
default to inherit.

The profile is `unproven` and names no port descriptors. A green cross-build
proves the toolchain and the tree, never the board.


## D19 — two families share one USB descriptor, so a proven profile gained a pinned serial (2026-08-21)

An ESP32-H2 (Waveshare ESP32-H2-Zero) arrived and enumerated as `303a:1001` —
**the same VID/PID the ESP32-C3 presents**. Both parts reach the host over the
on-die USB-Serial-JTAG, and that peripheral's descriptor identifies the
peripheral, not the part.

`bench.find_port` requires exactly one match and raises a structured
`port-resolution` error otherwise. So the collision is not a wrong-board
hazard — D12's rule already prevents that. It is worse in a quieter way: with
both boards attached, the **C3's** gate goes red, and the error names the C3's
own descriptor spec while the actual cause is a different board being plugged
in. A green-to-red transition on a proven profile, caused by hardware that
profile has never heard of.

The S3 profile predicted this collision in the abstract and named the fix —
pin the serial number. It arrived from a different part than expected, which
is the argument for having written it down.

Decision: **both profiles pin `serial` in `flash_port` and `console_port`.**
`profile.json`'s schema already carried the optional field and
`matching_ports` already honoured it; only the data was missing. This is an
edit to a `proven` profile, made deliberately and recorded here because the
repo's default is to leave those alone.

Rejected: leaving the C3 unpinned and relying on not having both boards
attached at once. The bench has three boards and one of them is a bridge; "do
not plug both in" is not a property a gate can assert.

Rejected: making `find_port` disambiguate by preferring some heuristic. The
refusal is correct behaviour — a tool that guesses which of two identical
descriptors you meant is exactly what D12 exists to prevent.

Note that pinning a serial makes a profile **unit-specific**. That is a real
cost: a descendant cloning this template inherits a profile naming a board it
does not own, and must re-measure the serial. It is the smaller cost. The
alternative is a family-generic profile that silently breaks whenever a second
board of any related family is on the bench.

## D20 — the H2's DTR/RTS behaviour inverts the C3's, and the gate keeps resetting anyway (2026-08-21)

The C3's facts record two things about opening its console: DTR/RTS select
download mode rather than flow control, so both must be cleared before
`open()`; and opening the port reboots the MCU on every host connect.

Neither held on the H2. Measured 2026-08-21, four alternating trials on a board
running `app`:

- Clearing DTR/RTS before `open()` **resets the board**, 2/2 —
  `rst:0x15 (USB_UART_HPSYS)`, ticks from 0.
- Leaving pyserial's defaults asserted **does not reset it**, 2/2 — no ROM
  banner, ticks continuing mid-stream from 7. It also does not strand the board
  in the ROM downloader, which on the C3 is the documented symptom.

So on this part the reset is caused by the *clearing*, not by the connection,
and the C3's rule is not merely unnecessary here — it is the thing doing the
resetting.

Decision: **`clear_dtr_rts_before_open` stays `true` in the H2 profile.** Not
because the C3's reason applies, but for a different one: the gate exists to
prove the board boots, and an open that resets makes every run observe a real
boot from tick 0 rather than whatever the board happened to be doing. A gate
that attaches mid-stream proves something is alive; a gate that resets proves
something boots. The second is the stronger assertion and costs nothing here.

The asserted-DTR open is recorded in the recipe as the measured way to attach
to a running board without disturbing it — a capability the C3 does not appear
to have, and one a future harness may want.

Rejected: editing the C3's facts to match. The C3 was not on the bench for this
work. It is entirely possible its reboot-on-open has the same cause and was
attributed to the connect, but that is a hypothesis, and this repo does not
record hypotheses as facts. Both profiles now carry the open question
explicitly, to be settled the next time both boards are on the bench.

The general rule this reinforces, third time now: **serial discipline is a
per-family fact and does not transfer.** The C3, the S2 and the H2 each
answered differently, and on two occasions this bench has read a working
device as dead by assuming otherwise.

## D21 — the H2 profile is `proven`, and the profile is unit-specific (2026-08-21)

Promoted on the strength of four bench runs on 2026-08-21, all green:
`--attempt --flash` from a board parked in the bootloader (7 reports, ticks
0–6); `--attempt` with no flash, proving the console alone (7 reports, ticks
0–6); `--attempt --flash` against a board **executing `app`**, which is what
establishes unattended flash rather than assuming it (6 reports, ticks 0–5);
and one run with no `--attempt` after the status edit, confirming the gate
accepts the profile on its own terms.

Promotion is a human edit to `profile.json`, made here on that evidence (D11).
The tool never does it to itself, and `--attempt` is how a profile earns the
status rather than a way around the refusal.

Two caveats travel with the promotion, and both are recorded in the profile
rather than left to be rediscovered.

**The profile is unit-specific.** D19 pinned a serial number to break the
`303a:1001` collision with the C3, so `boards/esp32h2_devkitm/profile.json`
names *this* board. A descendant cloning the template inherits a profile
pointing at hardware it does not own and must re-measure the serial before the
gate resolves anything. That is the cost of the pin and it is the smaller one;
the alternative breaks silently whenever a second Espressif part is attached.

**The board is a Waveshare ESP32-H2-Zero built against Zephyr's
`esp32h2_devkitm`.** Zephyr v4.3.1 ships no Waveshare H2 board and the SoC is
the same part. The substitution is sound for everything `proven` covers,
because the console path is the SoC's own USB-Serial-JTAG rather than anything
the board routes — but it does **not** extend to pin assignments or the
partition layout, which remain DevKitM values nothing has ruled on. `proven`
here means the gate's assertion holds: the board boots, reports, and ticks. It
has never meant more than that (D17), and on a board-name substitution it is
worth saying so out loud.

## D22 — the CoreS3 profile is written from both halves, and needs less ceremony than any board before it (2026-08-22)

An M5Stack CoreS3 came onto the bench and was measured the same day: host half
against the pinned tree, bench half against the board. `boards/m5stack_cores3/`
is written from those measurements and `status` stays `unproven` pending the
human edit that promotes it (D11). The gate passes under `--attempt --flash`:
7 reports, ticks 0–6, real flash through the profile's own sequence.

The profile is thinner than every one before it, and that is a measured
property rather than a shortcut anyone took.

**No console overlay.** Upstream Zephyr already sets `zephyr,console =
&usb_serial` and enables the node in `m5stack_cores3_procpu_common.dtsi`. The
C3, the H2 and the S2 each need `app/boards/<board>.overlay` to reach a usable
console; this board needs nothing, so `app/boards/` gains no file for it. An
empty overlay would be a file that does nothing and implies something. D18
still governs whatever this board eventually *does* need — the target is
qualified, so a future overlay is named for the target.

**One-command flash.** The C3 and the H2 follow `west flash` with a benign
`esptool --after watchdog-reset` op, because west's esp32 runner ends in a hard
reset that is a no-op on a JTAG-only board with no physical RTS→EN wire. On the
CoreS3 that hard reset works. Measured, not inferred: after a plain `west
flash`, attaching **without touching DTR/RTS** — the non-resetting open — read
`tick:1`, a boot nothing else could have caused. The second command would be
ceremony, so `profile.json` carries a single-entry `flash` sequence.

**DTR/RTS inverts the C3 and matches the H2 — with a different reset cause.**
Clearing both lines before `open()` reboots this board (`rst:0x15
(USB_UART_CHIP_RESET)`, ticks from 0); leaving pyserial's defaults asserted
attaches to a running board mid-stream and does not park it in the ROM
downloader. The H2 reports `USB_UART_HPSYS` for the same-shaped behaviour, so
the two are not one mechanism reported identically. The profile keeps the
clearing regardless, for D20's reason: a gate should observe a boot, not merely
liveness.

Three families on this bench now give three different DTR/RTS answers and three
of them share `303a:1001`. The rule that a family's serial discipline is never
transferable (D20) is not softening with evidence; it is hardening.

**What the profile does not cover.** The BMI270 is on the board and absent from
the devicetree, and its INT1/INT2 are reported no-connect by a schematic this
bench has not verified itself — nothing here rules on reaching it. PSRAM,
`appcpu`, the `se` variant, and every enabled peripheral in the board
devicetree (LCD, touch, PMIC, RTC, amp, expander, SD) are untouched. Per D17
the gate asserts liveness and nothing more, which on a board this well-populated
is worth restating.

## D23 — the CoreS3 profile is `proven`, and USB presence is not implied by the cable (2026-08-22)

Promoted on four green bench runs on 2026-08-22, every one of them 7 reports
with ticks 0–6: `--attempt --flash` against a board executing `app`, twice —
which is what establishes unattended flash rather than assuming it; `--attempt`
with no flash, proving the console alone; and one run with **no** `--attempt`
after the status edit, confirming the gate accepts the profile on its own terms.

Promotion is a human edit to `profile.json`, made here on that evidence (D11).
`tools/testdata/cores3-boot-capture.txt` is the verbatim capture from the
console-only run and is parsed host-side by `make -C tools test`, so this board
now carries the same CI coverage the C3 and the H2 do.

Two caveats travel with the promotion.

**The profile is unit-specific.** It pins `XX:XX:XX:XX:XX:XX` to break the
`303a:1001` collision with the H2 — the same cost D19 and D21 already recorded,
now paid by a third profile. A descendant cloning the template inherits a
profile pointing at hardware it does not own and must re-measure the serial
before the gate resolves anything.

**This board can leave the bus while cabled, and did.** Between two gate runs
the CoreS3 vanished — no port, nothing in pyserial's view, while the H2 beside
it on the same hub was untouched. It returned some minutes later running `app`,
which is itself a small fact worth having: the board boots the flashed image
after whatever that was, with nothing attending it.

The cause is **not established** and is not recorded as one. What is worth
recording is the asymmetry: unlike the C3 and the H2, this board carries an
AXP2101 PMIC and a power button, so it can cut its own rails with the cable
still in. On those boards a present cable implies a present device and the
bench has never had to think about it. Here it does not, and a harness that
assumes otherwise will read a powered-down board as a broken one.

The gate's refusal was the right shape throughout: it named the missing
descriptor, listed what *was* attached, and exited non-zero rather than hanging
on a port that would never appear. Structured failure earned its keep.

## D24 — edge-efficiency-lab is created from benchseed and keeps its bench as received (2026-11-15)

This repository was created with `gh repo create edge-power-lab --template
jasoneplumb/benchseed --private` from benchseed `c57e56c`, and renamed to
`edge-efficiency-lab` the same day. D1 to D23 above are
benchseed's and are kept verbatim, because the board profiles cite them by
number.

What changed at inception:

- README and CLAUDE.md are re-identified. Left verbatim they would call this
  repository a template, which it is not.
- The documentation set and the workflows follow visual-analytics-toolkit:
  `SPEC.md` with requirement and acceptance IDs, `CHANGELOG.md`,
  `docs/IMPLEMENTATION_PLAN.md`, `docs/VALIDATION.md`, one `ci` job, and the
  label-triggered review with its concurrency group on the job. The dispatch
  path that reviewed a pinned commit is removed; it served a benchloop protocol
  nothing here uses.
- Markdown lint stays in CI. visual-analytics-toolkit has none; removing a
  gate this repository already had was not part of adopting its style.

What did not change: `app/`, `bridge/`, `boards/`, `tools/`, `LICENSE` and
`NOTICE`. The first experiment (issue #1) measures an Arduino UNO Q with a
Pico 2 and uses none of the ESP32 bench. Whether those boards become devices
under test, the tooling is kept as practice, or it is all removed is issue #2
and is **not decided here**. The license is likewise inherited and undecided.

## D25 — one directory per device under test, and the first import is verbatim (2026-11-15)

The first experiment arrived as an archive, `uno-q-power-lab.zip`, revision
0.1 dated 2026-11-14, SHA-256
`e246a32bec5be157dbd0904a567fdcca042b219fcf9a79a41c41abcc8a6d27ae`. Two
things were decided before it landed (issue #1).

**Where it sits.** Under `targets/uno-q/`, not at the root. `targets/` holds
one directory per device under test, so a second device is a sibling and
neither owns the top level. The archive's own layout (`firmware/`, `host/`,
`target/`, `tests/`, `hardware/`) is kept inside that directory.

**How it lands.** Byte for byte, in one commit, before any fix. Two defects
and the test gaps were already known from reading the archive (#3, #4, #5),
and its wiring and cited facts are unchecked (#6). Importing first means each
of those changes is a diff against what was received rather than folded into
the arrival.

The one rename is the archive's `README.md`, which is
`targets/uno-q/PROCEDURE.md`: it is a 24 KB build and test procedure, not a
front page, and a second `README.md` would be rendered by GitHub as the
directory's description. The file's contents are unchanged, and the relative
paths it uses (`hardware/wiring.svg`, `host/capture.py`, ...) still resolve
from `targets/uno-q/`.

Markdown lint accepted the procedure as received under this repository's
configuration, so no exclusion was added. Had it not, the decision was to
exclude that one file rather than edit it.

Not decided here: what the inherited ESP32 bench is for (#2), which is the
other decision that shapes the tree.

## D26 — the inherited ESP32 bench is removed, and `tools/` stays as bench practice (2026-11-15)

Issue #2, left open by D24 and D25, is decided. The issue text calls this
entry D25; that number was taken by the import the same day, so it is D26.

**Removed.** `app/` and `bridge/` (the Zephyr firmware), `boards/` (the five
ESP32 board profiles: `esp32c3_devkitm`, `esp32h2_devkitm`, `esp32s3_devkitm`,
`m5stack_cores3` and `adafruit_feather_esp32s2_tft`), and the sections of
`CLAUDE.md` that existed only for them: the firmware cross-build, the pinned
Zephyr toolchain, board profiles, and per-family serial discipline. The first
experiment's device under test is an Arduino UNO Q and its recorder is a
Pico 2 running MicroPython; none of the removed content was used by it, and
none of it was built, flashed or run in this repository. All of it remains
available in benchseed at `c57e56c`, the commit this repository was created
from.

**Kept.** `tools/smoke.py`, `tools/bench.py`, `tools/Makefile` and
`tools/testdata/`, as practice and not as a gate on this lab's devices. They
are a working example of three rules the lab's own tooling follows: ports
resolved by USB descriptor and never by device name (D12), one
machine-readable JSON verdict, and a gate that proves it can fail before a
pass is trusted (D5). `make -C tools test` stays in CI.

The host tests did not depend on what was removed. `--selftest` and
`--capture` read no profile; each capture's expected board name is passed on
the command line. Only bench mode reads `boards/<profile>/profile.json`. With
no profile in the tree it failed with a generic `FileNotFoundError` payload,
so `load_profile` now refuses with a structured `profile-not-found`, and the
Makefile asserts that refusal. No existing test was changed or removed. No
profile was kept: none was needed to make the host tests honest.

The `"benchseed: "` prefix stays in the harness and the captures, which are
verbatim board output. `tools/bench.py` still carries its ESP32-specific
paths (`esptool`, the S2's identity rule); they are unreachable here without
a profile and are left as received.

**History.** D1 to D24 are kept verbatim, and D25 is untouched. Many of
D1 to D23 describe `boards/`, `app/` or `bridge/` files that are no longer
in this tree, and they are not annotated one by one; D24's "what did not change" list is superseded for
`app/`, `bridge/`, `boards/` and `NOTICE`. Read them against benchseed at
`c57e56c`.

**License.** Apache-2.0 is kept. `LICENSE` is unchanged. `NOTICE` now names
edge-efficiency-lab and states that portions derive from benchseed.

## D27 — every capture ends with a `capture_end` record, and a trace without one is truncated (2026-11-15)

Issue #4. The imported `host/capture.py` handled a serial failure in its
reader thread by setting a flag the main thread tested only after the
operator's next line. Recording had ended and the program sat at its prompt.
The trace it left was indistinguishable from one the operator had ended.

**Decided.** The host recorder writes one final record, `capture_end`, on
every ending it can observe, and not only on failure. `reason` is `quit`,
`stdin_closed` or `interrupted` when the operator ended the capture (exit
status 0), `recorder_lost` when a serial read or write raised pyserial's
`SerialException`, and `internal_error` when either thread died of anything
else (both exit status 1). `detail` carries the exception's type and message.
The record is also the last line on stdout, so the failure is structured and
not a line of prose on stderr.

**Why on every ending.** A record written only on failure cannot mark the
endings the program does not survive: a kill, a power loss, a closed
terminal. With a record on every ending the rule is one-sided and safe: a
trace that does not end with `capture_end` was cut short, whatever cut it.

**How.** The main thread waits on the stop event and no longer on stdin.
Commands are read by a second daemon thread, unbuffered, because a daemon
thread blocked in a buffered read holds a lock the interpreter needs at exit.
Both threads run inside one wrapper that turns any exception into the reason.
The first reason given is the one recorded. Ctrl-C is taken by a signal
handler that records `interrupted`, so a second one during the ending cannot
raise past the write of the last record. The handler appends to a list and
does not set the event, which a handler cannot do safely while the main
thread waits on it. The trace is written under a lock, and the reader writes
nothing after `capture_end`, so the record is last even if a blocked read
outlives the two-second join.

**Not decided here.** `host/analyze.py` does not read the record (#22). On a
clean ending the port is not drained, so a record sent just before `quit`
can be lost (#23). Neither is new behaviour, and both are outside issue #4.

**Evidence and its limit.** A fake serial module in CI, and pyserial 3.5 on a
pseudo-terminal by hand (`docs/VALIDATION.md`). No Pico has been unplugged.

This is the first change to an imported file. It reads as a diff against the
import, as D25 requires; the file's dense style is kept.

## D28 — a trial records to disk and reboots to get its control path back; the trials' records are committed (2026-11-16)

Issue #29. The first trials on the board showed two things a hand-run trial
cannot survive: the USB device port does not return after a suspend attempt
(#27), and `suspend.py` prints its record to stdout, so a record held in
`/tmp` or in a dropped adb session is gone.

`targets/uno-q/target/trial.py` wraps `suspend.py`, which is unchanged. It
writes each step as one JSON line under a new output directory, synced as it
goes; keeps the script's stdout and stderr; restores the `mem_sleep`
selection it found; and ends with one JSON verdict in which every check is
named, so a failure says which condition failed.

**Reboot as the recovery, and only on request.** With `--reboot-if-usb-lost`
the wrapper reboots the board when the USB controller is not `configured` at
the end. Rebinding the gadget, restarting `adbd` and rebinding `dwc3` were
tried on the board and restored nothing, so they are not carried into the
wrapper: recovery steps that do not recover are 70 seconds of noise per trial.
A reboot loses the suspend counters and anything unsynced, which is why the
record is on disk before it happens.

**It runs as its own unit.** Started from an adb shell it lives in `adbd`'s
cgroup and dies with it. `systemd-run` is in the docstring for that reason.

**The trials' compact records are committed** under
`targets/uno-q/trials/`. benchseed kept no evidence directories; this
repository's rule is that no figure is written without the trace that
produced it, and `docs/VALIDATION.md` now cites these. They are small, and
they are records, not code: the review prompt already skips `*.ndjson`. Full
journals stay on the bench host.

**The verdict is deliberately narrow.** It is the part of AC-003 that Linux
can report about itself. A `pass` from it is not a passed trial by AC-003,
which also needs one observed wake pulse and a valid energy window.

**Not decided here.** Whether deep stays in scope (#28), and the supported
control path for trials on header power (#27).

## D29 — how a capture ended is reported, and invalidates only a window that reaches the loss (2026-11-15)

Issue #22. Since D27 every trace says how its capture ended, or is known to
be truncated. `host/analyze.py` did not read that, and reported
`valid_energy` for a window of a trace whose recorder was lost.

**Considered.** Refusing every window of such a trace; reporting the ending
and leaving `valid_energy` alone; and a rule that places the loss.

**Decided.** The verdict carries `capture_end`: the reason in the trace's
last record, or null when that record is not a `capture_end`. An ending by
the operator (`quit`, `stdin_closed`, `interrupted`) costs nothing. Any
other ending, and a truncated trace, is a loss that lies after the last
record with `t_us` in the trace, in file order. A window that ends at that
time or later is not valid, and `capture_lost_in_window` says that this is
why. A window that ends before it is judged on its own records.

**Why not refuse the trace.** A recorder lost in the fortieth minute says
nothing about a window in the fifth. `capture.py` writes records in arrival
order, so a trace is a prefix of the stream, and a window whose records are
all followed by a later timed record is whole. Refusing it would throw away
a sound measurement, and a negative result is a result.

**Why not a field alone.** A window that runs up to the point of loss may be
short of records nobody can count: the coverage rule allows 2% to be
missing, and events have no sequence number. A verdict of `valid_energy`
there would be the silent pass the issue reports.

**Why this placement.** It is the rule REQ-008 already has for a
`parse_error`, which has no `t_us` either: it lies between its timed
neighbours in file order, ends included. A loss at the end of the file has
one neighbour, the last timed record. The same comparison, `<=`, is used.

**An unknown reason is a failure.** The operator's three are named; anything
else, including a reason added to `capture.py` later, invalidates until the
analyzer is taught otherwise.

**Its own field, not `error_records`.** A truncated trace has no record to
count, and the reader of a verdict should see which rule fired.

**`report()` takes `whole`.** The archive's tests, and those of #5 and #3,
call `report()` on bare lists of samples that end where the window ends.
Those are not traces, and reading them as truncated ones would fail the
archive's own `test_analysis.py`, which stays as received. The command line
always passes `whole=True`; without it no claim about the ending is made and
neither field appears.

**Not decided here.** A trace cut in the middle of a line is refused by a
traceback (#24). An undrained port on a clean ending (#23) is still treated
as costing nothing.

**Evidence and its limit.** Synthetic records, and `capture_end` records
written by `capture.py` against the fake serial module
(`docs/VALIDATION.md`). That the recorder emits in time order is read from
`firmware/pico2/main.py` and not measured.

## D30 — what a snapshot holds, what a restore compares, and when each is refused (2026-11-16)

Issue #15, the tooling half. `targets/uno-q/target/snapshot.py` writes the
Linux-side configuration as one JSON file and restores the runtime settings
in it. It follows `trial.py`: a `Target` class the tests stand in for, one
JSON result, and no traceback for a refusal.

**The unit is two serials, and the boot image is two files.** A restore is
refused unless the SoC serial number and the device-tree serial number are
the snapshot's, and `/etc/os-release` and `/proc/version` are too. A value
missing on both sides is not evidence of sameness, so it refuses as well; the
one exception is the device-tree serial, which a board may not have.

**The kernel command line is compared and does not refuse.** It can carry
`mem_sleep_default`, so a change in it matters and is in the report. Whether
this board's command line is the same on every boot is not known, and a
refusal on a field that varies would make the restore unusable. To be
revisited once two boots' command lines have been compared on the bench.

**A snapshot that lacks something is written and fails.** Everything the
issue lists and the script could not read is named in `missing`, the result
is `ok: false` and the exit status is 1. The file is kept, because a partial
record taken before the first change is worth more than none. The exception
is a board that reports no serial number: nothing is written, because a
snapshot that names no unit could never be matched to one.

**Read back, not written, is what counts.** A setting is restored when it
reads as recorded afterwards. A write the kernel accepts and ignores is a
failure. A selection that is no longer offered is not replaced by another.

**The file does not choose where root writes.** A restore writes only to
`power/mem_sleep` and to paths in the snapshot that are `power/wakeup`
attributes under `devices/`. Any other path in the file refuses the whole
restore.

**Attributes that are not in the snapshot are listed and left alone.** A
device that appeared since has no recorded value to put back, so it does not
fail the restore.

**Three exit statuses.** 0 is `ok`. 1 is an incomplete snapshot or a setting
that does not match. 2 is a refusal, and a refusal means nothing was written.

**Not decided here.** Whether `trial.py` should refuse to run on a unit with
no snapshot on file; today that gate is the operator's. Where the boot
firmware and image versions are read on this board, which the first snapshot
taken on the bench will show.

**Evidence and its limit.** A fake `/sys` in CI (`docs/VALIDATION.md`). The
script has not run on a board.

## D31 — an operator's ending is drained, for at most a second; a lost recorder's is not (2026-11-16)

Issue #23. The reader thread of `host/capture.py` stopped reading the moment
the capture was told to end. A record the recorder had sent and the host had
not yet read was not written, and neither were the bytes of a line whose
newline had not arrived. D27 named this and left it.

**Decided.** When the operator ends the capture (`quit`, a closed stdin or
Ctrl-C), the reader goes on until one of two things happens: a read that
began after the ending comes back empty, or `DRAIN_S`, one second, has
passed. Then whatever follows the last newline is written as one
`parse_error` record, and `capture_end` is written after it.

**Why both rules.** A quiet port is the natural end, and costs one read
timeout, 0.2 s. But the Pico 2 firmware is written to send a sample every
10 ms, so in a real capture the port is never quiet, and the bound is what
ends the drain. One rule alone is either slow where it need not be or never
finishes.

**Why one second.** The firmware polls its input on every pass of its loop
and answers a command in the same pass, so its answer to a command sent just
before the ending should arrive within a few sample periods. One second is
far more than that and still short for an operator. It is a **candidate**:
the firmware's latency has not been measured (#8). The join of the reader
thread is the bound plus one second, so the two cannot drift apart.

**Why a cut line is a `parse_error`, even when it parses.** With no newline
the host cannot tell a whole record from the first part of a longer one, and
`{"seq": 1` followed by a lost `2}` would parse as a different record. It
carries no `t_us`, so the analyzer places it after the last timed record
(REQ-008), ends included: it counts against a window that ends on or after
the trace's last timed record, and against no other.

**Why a lost recorder is not drained.** REQ-016 says it ends at once, and
there is nothing to wait for from a port that has failed. When it is a
command write that failed, the port may still be readable; the capture ends
at once all the same, because the reason for the wait, an answer to the last
command, is gone with the command.

**Cost.** Ending a capture from a streaming recorder takes about a second
longer than it did, and the trace gains about a second of samples after the
operator's ending. Those samples are timed and follow the last mark, so a
cut line after them costs no window that ends at a mark.

**A cost that is not removed.** If nothing whole arrives after a window's end
mark and part of a line does, the cut line is placed against that mark and
the window is refused, though the operator ended the capture and REQ-018 says
that costs nothing. That needs a recorder that is quiet after the mark, or an
answer that arrives in the drain's last read. Before this change those bytes
were dropped and the window passed. Found in review; the analyzer's rule is
not changed here (#39).

**Not decided here.** The bytes a lost recorder had sent since its last
newline are still dropped (#36). Whether a cut line should cost a window
that ends on the last timed record (#39).

**Evidence and its limit.** Fakes in CI, and pyserial 3.5 on a
pseudo-terminal by hand (`docs/VALIDATION.md`). On the pseudo-terminal the
imported file did not lose the mark in six runs: a read that is under way
when the ending comes returns what arrives during it. The loss was
reproduced only with the fake serial module, whose idle read does not. No
Pico has been attached.

## D32 — the line an operator's ending cut is marked, and costs no window anything (2026-11-16)

Issue #39. Since D31 the bytes after the last newline are written as a
`parse_error` when the operator ends a capture. It has no `t_us`, so REQ-008
placed it after the trace's last timed record, ends included, and a window
whose end mark was that record was refused. REQ-018 says an operator's
ending costs no window anything. The two were written before this record
existed.

**Decided.** `host/capture.py` marks that record `"cut": true`.
`host/analyze.py` does not count a `parse_error` so marked when it is the
record directly before an operator's `capture_end`, in any window, and the
verdict's `capture_cut_line` says the trace has one. Every other
`parse_error` counts as before.

**Why it costs nothing.** The cut line is the first part of what the ending
left unread. Had the read stopped a few bytes sooner there would be no such
record, the rest of the stream would be unread just the same, and REQ-018
already says that costs nothing. The record is evidence of where the reading
stopped, not of anything lost before that point: `capture.py` writes records
in arrival order, so those bytes were sent after every whole record in the
trace.

**Why a mark, and not the record's position.** A whole line that fails to
parse can also be the last thing received before the ending. That is
corruption inside the stream that was read, and REQ-008 counts it, ends
included, as it does anywhere else in a trace. The two records were
identical but for their text, and the analyzer does not guess from text.
Only `capture.py` knows which it wrote, so it says.

**Why not count it at all, and not only move it past the last record.**
Placing it strictly after the last timed record would excuse the window of
the issue and still refuse one whose end lies later, which an operator's
ending with no cut line leaves valid. Whether a line was cut depends on where
a read happened to stop; a verdict should not.

**Why only directly before an operator's `capture_end`.** That is the one
place `capture.py` writes it. A marked record anywhere else, or before a
failed ending or in a truncated trace, is not what the mark means, and it
counts. `cut` must be the JSON value true.

**Why the verdict says so.** A record that would have counted was not. The
reader of a verdict sees that from `capture_cut_line`, as
`capture_lost_in_window` shows the rule of D29.

**What it rests on.** That the recorder emits in time order, so nothing sent
after the last whole record belongs inside a window that ends at or before
it. D29 rests on the same reading of `firmware/pico2/main.py`, and it is not
measured. Two records with the same `t_us`, one whole and one cut, are not
excluded by that reading: the cut one would be lost from a window ending
there, as it would be had it never been read.

**Not decided here.** A lost recorder writes no cut line (#36). If it comes
to write one, it counts, and the loss already costs that window (D29). A
trace written between D31 and this change has an unmarked cut line, which
counts; no such trace exists outside the tests.

**Evidence and its limit.** Synthetic records, and the record `capture.py`
writes against the fake serial module (`docs/VALIDATION.md`). No Pico has
been attached, and no real trace with a cut line has been seen.

## D33 — a lost recorder's cut line is written, and nothing more is read to get it (2026-11-16)

Issue #36, left open by D31. When a serial read raised, the reader thread of
`host/capture.py` ended with the bytes it had received after the last newline
still in its buffer, and they were not written. When the capture ended for
any other reason that is not the operator's (a command write that failed, the
command thread dying), the reader returned without writing them. Since D31 an
operator's ending writes such bytes as a `parse_error`; these endings did not.

**Decided.** On every ending, the bytes received after the last newline are
written as one `parse_error` record, marked `cut`, before `capture_end`
(REQ-021). On a
failed ending nothing more is read: the record holds what was already in the
host's buffer when the read raised or when the reader saw the ending. D31's
rule that a lost recorder is not drained stands.

**Why write them.** They are the last thing the recorder said, and a cable
pulled mid-line is the likely way to lose one. A trace that drops them and
one from a recorder lost between lines read the same. It is also one rule now
and not two: D31 already writes these bytes for the operator.

**Why it delays nothing.** REQ-016 says a failed capture ends at once. The
record is written from the reader's own buffer, on the reader's way out: when
its read raises, before the failure is reported; and when another thread has
ended the capture, at the point where it used to return. No read and no wait
is added.

**Why a `parse_error`, even when the bytes parse.** D31's reason: with no
newline the host cannot tell a whole record from the first part of a longer
one.

**Why it carries the `cut` mark.** D32 marked the record an operator's ending
cut, and said a lost recorder wrote none. It writes one now, through the same
call, with the same mark. The mark says what the recorder knows: these bytes
had no newline when the reading stopped. What that costs is the analyzer's to
say, and D32 already says it: the mark is excused only directly before an
operator's `capture_end`, and before any other ending it counts. The
contract's line for `cut` in `SPEC.md` is widened to every ending; the
analyzer is not changed.

**What it costs a window.** No window its `valid_energy`. The record has no
`t_us`, so it lies after the trace's last timed record (REQ-008), and counts
against a window that ends at that record or later. REQ-018 already refuses
exactly those windows when the capture was lost. Such a window's
`error_records` is one higher; its `valid_energy` was false and is false.

**An operator's drain that fails.** If the port fails while an operator's
ending is being drained, the reason recorded is still the operator's, the
first given (D27). The bytes the drain had read are now written too, and
being a marked line before an operator's ending, they cost no window anything
(D32).

**Not covered.** A reader thread that dies while writing a record, not while
reading, writes no cut line: whatever stopped the write is in the way of
another. A reader still inside a read when the main thread stops waiting for
it, `DRAIN_S` plus a second after the ending, writes nothing after
`capture_end` (D27).

**Evidence and its limit.** Fakes in CI, and pyserial 3.5 on a pseudo-terminal
closed mid-line by hand (`docs/VALIDATION.md`). What a pulled Pico 2 makes
pyserial raise, and whether a read that fails has already handed over the
bytes that arrived before it, are not established. No Pico has been attached.

## D34 — a refusal is one JSON object with an `error` field, and exit status 2 (2026-11-16)

Issue #24. Three scripts under `targets/uno-q/` refused by raising.
`host/analyze.py` raised `ValueError` for a mark that was missing or repeated
and for a window that was not positive or held fewer than two samples.
`host/capture.py` raised `FileExistsError` for an existing trace. Both ended
in a traceback on stderr with exit status 1. `target/suspend.py` raised
`SystemExit` with a sentence: no traceback, but prose. The inherited
constraint is that a failure is structured, and `SPEC.md` says the
analyzer's verdict is JSON and not prose.

**Decided.** A refusal is one JSON object on stdout with an `error` field
that names the rule in lower-case words joined by hyphens, and the fields
that show what broke it. The exit status is 2. All three scripts follow it,
`suspend.py` included (REQ-022; the names are in the contract in `SPEC.md`).

**Why `error` and status 2.** It is what `tools/smoke.py` does with
`profile-not-found`, the precedent the issue names (D26). `target/snapshot.py`
exits 2 on a refusal too, though it names the rule in a `refused` field of a
result object that every run prints (D30). These three scripts print something
of another shape when they succeed, a verdict or records, so the refusal is an
object of its own, and no verdict and no record has an `error` field. A caller
tells the two apart by that field or by the status.

**Why stdout.** The verdict goes there, and a caller that reads one stream and
parses one object gets the refusal by the same path. Nothing is written to
stderr for a refusal.

**The analyzer's status 0 says a verdict was printed, not that it is valid.**
`valid_energy` false is a verdict. That is unchanged.

**The analyzer refuses more than the issue lists.** A trace that cannot be
opened or decoded is `trace-unreadable`. A line that is not a JSON object is
`trace-malformed`, with its line number: the comment on the issue from #22, a
trace cut in the middle of a line, is this case. It is refused and the cut
line is not dropped. `capture.py` writes every line whole or not at all as far
as it can tell, so a line that does not parse was not written by it, or was
cut by something outside it, and the analyzer does not decide which records of
such a file to believe. An operator who has looked can remove the line and
say so. Anything else that goes wrong, such as a sample with no `p`, is
`internal-error` with the exception's type and message. That name does not
tell a bad record from a defect in the analyzer; the detail does, to a reader.

**The recorder refuses before a capture begins, and only then.** An existing
trace is `trace-exists`; a trace that cannot be created for another reason is
`trace-unwritable`; a port the serial module will not open is
`port-unavailable`. All three were tracebacks from the same line. A refused
capture writes no trace and prints no `capture_end`: REQ-016 is about a
capture, and none began. The port is still opened before the trace is
created, as in the import, so a port that cannot be opened leaves no empty
file behind to refuse the next attempt. The cost is that an existing trace is
found only after the port has been opened and closed again. What opening and
closing the port does to a Pico 2 is not known.

**`suspend.py`: status 2 where it was 1.** `not-root`, `mode-not-offered` and
`mode-not-selected` replace the three sentences, and carry what was read from
`mem_sleep` and `state`. `target/trial.py` tests the status against zero and
picks the before and after records by `phase`, so it reads a refusal as it
read the old one: a failed trial. The refusal is now in the trial's
`suspend.json`, not its `suspend.err`.

**A suspend the kernel refuses is reported, with status 1.** On the board the
write of `mem` to `/sys/power/state` failed with errno 22 for `deep`, four
times of four (#28), and the script ended in a traceback after its
before-record. It now prints `suspend-failed` with the errno. This is not a
refusal by the script: the suspend was asked for. So the status stays 1, as
the traceback gave and as the trial records of 2026-11-16 show, and no
after-record is printed, so `trial.py`'s `after_record` check reads as it did.

**Not decided here.** A wrong command line is still argparse's: usage on
stderr, status 2, nothing on stdout. A write to `mem_sleep` that raises, and
`trial.py`'s own `FileExistsError` for an existing output directory, are
still tracebacks. `capture.py` after a capture has begun is D27's.

**Evidence and its limit.** Fakes and synthetic records in CI, and pyserial
3.5 on a pseudo-terminal by hand for the recorder's three refusals
(`docs/VALIDATION.md`). No Pico and no board was attached. `suspend.py` as
changed has not run on the UNO Q: that the kernel's refusal of `deep` reaches
it as an `OSError` from that write is read from the trial records, not
re-measured.

## D35 — a line json cannot parse for depth is a parse error (2026-11-16)

Issue #42. On Python 3.9 and 3.11, `json.loads` of a deeply nested line raises
`RecursionError`, a `RuntimeError`, not a `ValueError`. `host/capture.py` caught
only the second, so the reader thread died and the capture ended
`internal_error`, losing everything after one corrupt line. On 3.12 and later
the same line raises `JSONDecodeError`.

**Decision.** The lab does not narrow the Python versions it runs on to avoid
this. `put` catches `RecursionError` with `ValueError`, so the line is a
`parse_error` as REQ-005 says, on every version. The test builds the line
itself and does not depend on the interpreter's recursion limit being reached
by a particular depth beyond 2000 levels.

**Not covered.** `analyze.py` reads a trace it wrote itself and is not given
such lines. Other exceptions from `json.loads` or `.decode` are not caught; none
is known.

**Evidence and its limit.** The new test, mutation-checked on 3.11, and the
suite on 3.11 and 3.12 (`docs/VALIDATION.md`). 3.9 was not run here.

## D36 — a trial with no power sensor: a mode the operator sets, and a verdict with no energy in it (2026-11-16)

Issue #31, the code half. The lab's first question, whether the STM32 keeps
running through a suspend and can wake Linux, needs the recorder watching
three pins and driving two. It does not need a power figure. No INA228 is on
the bench (#30). `firmware/pico2/main.py` raised at start when the sensor did
not answer, and `host/analyze.py` refused a window with fewer than two
samples, so neither half could be used without one.

**Decided, the recorder.** `main.py` has a constant, `SENSOR`, true as
committed. Set to false it is the no-sensor mode: the I2C bus is not opened
and GP4 and GP5 are not claimed, the `start` record says `"sensor": false`
and carries the input levels and no shunt, period, offset or gain, and the
loop polls the pins and the input and emits `event`, `mark` and command
records and no `sample` or `acq_error` (REQ-023). With the sensor, `start`
now says `"sensor": true`.

**Why a constant and not a command.** The sensor is identified before the
loop that reads commands, and a `start` record that could change its meaning
after it was written would be worse than none. A constant is also how this
file already takes its address, shunt value and calibration: the operator
edits it for the fixture on the bench, and the trace says which was run.

**Why never a fallback.** REQ-012 has the target script refuse a suspend
state the image does not offer and never substitute another. The same rule
here: a recorder that expects its sensor and does not find it stops before
any record, as the import did. Nothing in the file assigns `SENSOR` but its
one line, and a test holds that. A recorder that quietly went on without its
sensor would produce a trace that looks like a deliberate continuity trial
from a fixture whose wiring is in fact broken.

**Decided, the analyzer.** A window with no sample in it gets a verdict: the
heartbeat, boot-marker and wake fields, `energy_measured` false,
`valid_energy` false, and null for the energy, mean and median power,
minimum voltage and maximum current (REQ-024). `covered_s` and
`coverage_fraction` are 0, which is true of samples and is not an energy
figure. Every verdict carries `energy_measured`.

**Why null and not zero.** Zero joules is a result, and a board that draws
nothing is exactly what an unmeasured one must not be mistaken for (the
invariant that no measurement is fabricated). `valid_energy` is false and
not absent, so a caller that reads that one field is never told yes.

**Why the window decides, and not the `start` record.** The analyzer judges
what lies in the window. A trace from a recorder with its sensor, in a
window where it took no sample, has no energy either, and gets the same
verdict; the `start` record is the operator's evidence of which mode ran,
and AC-006 asks for it. The analyzer does not read it.

**One sample alone is still refused**, as `too-few-samples`. It comes from a
recorder that was sampling, in a window too short to integrate, and the
refusal the import made for it stands. The issue asks about a window with
none.

**`valid_continuity`, on every verdict.** A continuity trial needs something
to stand on as `valid_energy` does for energy. It is true when no
`parse_error` and no `start` record lies in the window and the capture's
ending does not cost it: a line the host could not parse may have been an
edge, a recorder that restarted was not watching, and a capture that was
lost in the window recorded nothing after it. The placement and the cut-line
exception are the ones D29 and D32 already made. An `acq_error` does not
count: it is a sample that failed, and the pins were still polled. So a
window can fail for energy and stand for continuity, which is the partition
a trial with the sensor wants too.

**What `valid_continuity` does not say.** That the device passed: a stopped
heartbeat in a whole record is a whole record of a failure, and the counts
are beside it in the verdict. Nor that every edge was seen: the recorder
polls its pins, an event is stamped when a poll sees the level changed, and
a pulse that begins and ends between two polls leaves no record. The
sketch's shortest feature is its 200 ms wake pulse and the heartbeat's
250 ms half-period; the recorder's poll interval on a Pico 2, in either
mode, is not measured (#8). In the no-sensor mode there are no samples whose
sequence numbers would show a stalled loop, so nothing in such a trace
bounds the interval.

**The loop's 250 µs sleep in no-sensor mode is a candidate.** It is the
sleep the sampling loop already takes between acquisitions.

**Evidence and its limit.** `main.py`'s source executed by CPython against
stand-ins for `machine`, the tick clock, `select` and stdin, in both modes,
and the analyzer on synthetic records (`docs/VALIDATION.md`). **The recorder
has not run under MicroPython or on a Pico 2, in either mode.** What a
Pico 2's I2C bus raises with nothing on it is the stand-in's guess. The
bench half of #31 is open.

## D37 — a host orchestrator for trial cycles: bounded, stopping at the first failure, with no recovery (2026-11-16)

Issue #14, one part of it. Trials on the UNO Q lose the USB port every time
(#27), the wrapper reboots the board to get it back (D28), and the loop
around that was done by hand three times: wait for the serial in
`adb devices`, start the trial, wait for the board to drop, wait for it to
return, pull the directory, read the verdict. Issue #14 asks what a host
wrapper needs before it runs trials on its own. `targets/uno-q/host/cycle.py`
is the part of that which needs no hardware to write.

**Decided, what bounds it.** `--cycles` is required and limited to 1000; there
is no default and no "until stopped". Every trial has `--trial-timeout-s`,
counted from its start command through the pull of its record, default 300 s.
The run stops at the first trial that is not a pass and starts no other: a
verdict whose `pass` is not exactly true, a start command that fails, a record
that cannot be pulled or holds no verdict, and a time limit passed in any
phase. That is #13's rule, that a run does not advance past a failure. Each
wait is bounded twice, by the clock and by a count of polls worked out from
the time left, so the loop ends even if the clock it is given stands still.
Times that are not finite are refused by the parser.

**Decided, the board is named by serial.** `--serial` is what `adb devices`
lists, every adb command after the first carries `-s`, and a value with a `/`
in it is refused: the rule of D12, that a port is resolved by descriptor and
never by a device name. Only a line that reads exactly `<serial> device`
counts as the board being there; `offline` and `unauthorized` do not, and a
failed `adb devices` is neither there nor gone.

**Decided, the password.** `sudo` on the board needs one. It is read from the
environment variable `--password-env` names and written to the stdin of the
`adb shell` process, for `sudo -S -p ''`. It is in no argument, and any output
of a command is stripped of it before it goes into a record. The option's
value is never echoed either, in case a password is typed there by mistake,
and the parser takes no abbreviated options, because `--password X` would
otherwise be read as `--password-env X`. A variable that is unset or empty is
a refusal before anything is run.

**Decided, the settling time.** After a trial that passed, the run waits
`--settle-s`, default 10 s, before the next start command. The wait begins
when the record is in, which is after the board is back on adb, so the time
from the board's return to the next trial is never less than it.

**Decided, the shape of the output.** One `trial` line appended to
`cycles.ndjson` when each trial ends, before the next begins, so a run that is
killed keeps what it had. One summary, on stdout and in `summary.json`. A run
that stopped early is a summary with exit status 1, not a refusal: it carries
no `error` field. A refusal is D34's: one object with `error`, exit status 2.
Anything this script trips on itself is `internal-error` in that form.

**Not decided here, and not provided: recovery.** A board that leaves adb and
does not come back ends the run as `timed_out`, `phase` `wait_return`,
`device_returned` false. Nothing is done to the board. A host that can switch
the supply or pull the power button line, proven on a deliberately hung
board, is the first item of #14 and is still open, so this is a tool for an
operator who is at the bench. `SPEC.md` keeps unattended cycling out of
scope.

**Not covered.** A trial that times out waiting for the board to leave adb is
not pulled, though the board is still reachable and may hold a record. The
health assertions #14 lists beyond `trial.py`'s checks (heartbeat, Wi-Fi,
Arduino Bridge) are not made. A second run on the same board at the same
time is not prevented. The orchestrator does not check that a snapshot is on
file (#15).

**Candidates, none measured.** That `adb shell` passes its stdin to `sudo -S`
on this image and returns the remote command's exit status. That 300 s is
long enough for a trial and the reboot after it: the time the board takes to
return has not been recorded. That 10 s is long enough to settle, and that a
2 s poll is fine for adb. The default remote directory,
`/home/arduino/eel-trials`, is the one `trial.py`'s docstring uses.

**Evidence and its limit.** 46 tests against a fake command runner, a fake
clock and a made-up board, and 61 single mutations of which 60 fail the suite
and one is equivalent (`docs/VALIDATION.md`). **The orchestrator has not run
against a board or against adb.** No adb command was run while it was
written.

## D38 — a write to `/sys/power` is one unbuffered write (2026-11-16)

Issue #52. `target/suspend.py` asked for the suspend with
`(P/'state').write_text('mem\n')`, a buffered write. When the kernel refused
it, the write failed at the flush and Python made it again on closing the
file. Every refused `deep` trial of 2026-11-16 shows two
`PM: suspend entry (deep)` lines and `fail` at 2 (#28); the second request was
the script's, not the kernel's.

**Decision.** The suspend request and the `mem_sleep` selection are each one
`os.open(..., O_WRONLY)` and one `os.write`, with the descriptor closed
whether or not the write raises. One request from the script is one request
to the kernel, so a failure counter counts attempts, and a script that has
reported a refusal cannot then suspend the board on a retry it did not ask
for. This changes an imported file (D25): one four-line function and its two
call sites, in the file's own style.

**The fake.** The fake kernel counts every write it receives and can refuse
either one. Its `write_text` route supplies only the unbuffered file and
leaves Python's buffered objects as they are, so the double write the tests
can fail on is Python's and is not imitated.

**Not covered.** A `mem_sleep` write that raises is still a traceback (D34).
A short write is not checked for. The file is opened without `O_TRUNC`, which
`write_text` passed; that this makes no difference to a sysfs attribute is
assumed, not measured. `target/trial.py` and `target/snapshot.py` write to `/sys` the
same buffered way and are not changed here (#54).

**Evidence and its limit.** Tests written first and seen to fail, six
mutations, and a hand run against a temporary file and a closed pipe on
macOS (`docs/VALIDATION.md`). **The fake only**: the changed script has not
run on the board, and that a refused `deep` then shows one entry and `fail`
rising by 1 is a candidate until a trial shows it. The single shell write
that showed one entry is a report on #28 with no record in this repository.

## D39 — the microcontroller's clock, an arm over the Bridge and the UART wakeup become trial options (2026-11-16)

Issues #55 and #57. On 2026-11-16 two scratch experiments answered the lab's
first question for s2idle with no fixture: the STM32's clock, read through the
debug port and over the Bridge, advanced through every suspend; and with the
router UART's `power/wakeup` enabled, the STM32 woke Linux over the Bridge
with no wiring (`docs/VALIDATION.md`). Both were shell scripts around
`trial.py`. This makes them part of the lab's tools.

**Decided by the operator, not reopened here.** The independent sketch,
`firmware/uno_q_wake`, gains only the probe block and stays free of the
Bridge. The Bridge variant is a separate sketch beside it,
`firmware/uno_q_wake_bridge`, with the same block layout and the calls. Both
the debug-port probe and the probe over RPC are supported; a trial may use
either, both or neither.

**Decided, the block.** Six words: the magic `0xEE1C0DE5`, a layout word
`0x5EED0003`, the variant (1 or 2), `millis()` at the last loop pass, the loop
counter, and wake pulses started (SPEC REQ-026). The scratch block's
complement word is dropped: it was read milliseconds after the tick word and
read `torn` every time. In its place the reader reads the tick word first and
last; a reading is good when the second is not below the first and less than
a second past it. A scan can find more than one copy of the block, so a
candidate counts only if its tick moves between two reads, and two live
copies are refused rather than chosen between.

**Decided, no reset counter.** The issue asks for one that survives a reset.
None is honest for this core with what is known: the sketch is a loadable
extension (`CONFIG_LLEXT` in the core's configuration for the UNO Q, with a
heap of its own), placed in memory the loader allocates at each start, so a
`.noinit` word in it has no address that outlives a reset and nothing is known
to keep the loader from clearing it. A backup register of the RTC domain would
survive, but the domain belongs to the Zephyr core, and writing it from a
sketch is a change to the board whose effect on the core is unknown. That is
by reading, not tested. So a reset is inferred only from the clock: it goes
backwards, or it advances less than Linux's boot-time by more than the
tolerance. Every verdict that reads the block says that in `reset_detection`.
A reset during a suspend that started less than the tolerance after the
microcontroller's own start would not be seen.

**Decided, the calls answer in the loop thread.** `eel_state` and `eel_arm`
are registered with `Bridge.provide_safe`, which the library serves from the
loop thread between passes (`__loopHook`, read in `Arduino_RouterBridge`
0.4.4's `bridge.h`). `eel_state` is therefore one snapshot of the block and
needs no bracketing, and an arm cannot race the loop. The scratch sketch's
calls ran in the Bridge's own thread and set flags the loop read later, which
is how a second `eel_arm` was accepted and fired after the first. Now an arm
while a countdown is counting or firing returns 0 and is not queued.

**Decided, a trial that asked and could not have it fails.** The probes are
read before the UART attribute is set, the arm is made after both, and the
RTC alarm last. Any of them that cannot be had stops the trial before the
alarm is set and before the kernel is asked for anything: the verdict fails,
names the check and carries `stopped_before_suspend`. It is the rule of
REQ-012 and of the recorder's REQ-023, applied here: no trial silently becomes
a smaller one. `wrapper_completed` stays true in that case, because the
wrapper did what it was meant to. The after-readings are taken after the
observation window, as the scratch runs took them. The UART attribute is put
back in the same `finally` as `mem_sleep`, and an attribute that was never
reached counts as restored.

**Decided, the wake checks.** With `--arm-ms`, `woke_before_backstop` passes
when Linux's suspended time is at most the RTC alarm less `--wake-margin-s`
(default 5 s); with `--expect-no-wake`, `slept_to_backstop` passes when it is
at least that. The parser refuses an arm that would fire at or after that
limit, because the two outcomes could not then be told apart. `--arm-ms`
needs `--probe rpc`: `mcu_fired_once` is read over RPC.

**Decided, the router's tty is found, not assumed.** The attribute's path is
`/sys/class/tty/<tty>/power/wakeup`, with `<tty>` the one tty that the
`arduino-router` process holds open; `--uart-wakeup-path` overrides that. No
router, or more than one tty, stops the trial. On the image of 2026-11-16 the
path found would be `ttyHS1`'s, the attribute the scratch script wrote.

**Candidates, none measured.** The 500 ms default tolerance, set from the
largest difference seen on the board (112 ms through the debug port, 70 ms
over RPC); the 5 s margin; one second as the widest good bracket; a 5 s RPC
timeout; that the board's OpenOCD reads the block with `mrw` as the scratch
`probe.sh` did, and that `dump_image` takes about 54 s.

**Not covered.** Which notification of the burst wakes Linux. A wake through
VOL_DOWN. Whether the Bridge UART counts as a wake path: that is an open
decision in `SPEC.md`, and this does not settle it. `millis()` wrapping after
49.7 days reads as going backwards.

**Evidence and its limit.** Tests against a fake router socket, a fake
OpenOCD and the trial's fake `/sys` and `/proc`, and 38 single mutations each
of which fails the suite (`docs/VALIDATION.md`). Both sketches compiled.
**Nothing here has run on the board**: not the sketches, not the scripts, not
the options.

## D40 — a fake's refusal is a new exception each time (2026-11-16)

Issue #59. `test_suspend.py` did not finish on Python 3.9.6. The fake kernel
raised the one `OSError` object a test configured at every write it refused.
Python's buffered writer makes a refused write twice (D38) and chains the
second failure to the first, so that object became its own `__context__`, and
3.9 did not return from the next exception raised while it was handled.

**Decision.** The fake kernel builds a new exception, of the configured type
and arguments, for each refused write, as a kernel gives each failed
`write(2)` its own error. The suite is made to end on 3.9 rather than 3.9
being declared unsupported: the defect was in the fake on every version, and
3.9 was the version that showed it. `target/suspend.py` is not changed.

**Not decided.** Which host Pythons are supported. CI runs one, the hosted
runner's; `PROCEDURE.md` asks for 3.10 or later for the recorder. No CI
matrix is added here.

**Evidence and its limit.** A test written first and seen to fail, and the
suite on 3.9.6, 3.11.15, 3.12.14, 3.14.8 and 3.15.2 on one macOS host, by
hand (`docs/VALIDATION.md`). Why 3.9 loops is recalled from CPython's history
(bpo-25782) and was not checked. **The fake only**: no board.

## D41 — every write to `/sys` from the target scripts is one unbuffered write (2026-11-16)

Issue #54. D38 made `suspend.py`'s two writes one `os.open` and one
`os.write` each. `target/trial.py` and `target/snapshot.py` still wrote the
RTC alarm, the `mem_sleep` selection and the `power/wakeup` attributes with
`Path.write_text`, the buffered write that Python makes a second time when
the kernel refuses it.

**Decision.** D38's rule holds for every write to `/sys` by a script under
`target/`: `os.open(..., O_WRONLY)`, one `os.write`, and the descriptor
closed whether or not the write raises. Each script keeps its own
six-line method. `snapshot.py` is copied to the board alone and `suspend.py`
is an imported file run as a separate process (D25), so there is no module
all three could share without adding a file each of them needs beside it.

**The fakes.** The tests' fake targets overrode the scripts' `write`, so the
line that was wrong ran in no test. Their kernel behaviour is moved under
`os.open`, `os.write` and `os.close` in one shared module,
`tests/fake_sysfs.py`, which counts each write received; the scripts' own
method now runs. `test_suspend.py` keeps the fake kernel #52 gave it.

**Not covered.** A short write is not checked for. No `O_TRUNC` and no
`O_CREAT`, both of which `write_text` passed; that neither matters to a
sysfs attribute is assumed, not measured.

**Evidence and its limit.** Tests written first and seen to fail, 16
mutations, and a hand run against a temporary file and a closed pipe on
macOS (`docs/VALIDATION.md`). **The fake only**: neither changed script has
run on the board, and no record shows the board refusing any write these two
scripts make.

## D42 — the orchestrator gets a second control path, SSH with no reboot, and passes trial options through (2026-11-17)

Issue #61. `host/cycle.py` (D37) started `trial.py` with a fixed set of
options, over adb, and waited for the reboot that restores USB (#27). On
2026-11-16 SSH over Wi-Fi was shown to answer again after a resume, and
`trial.py` gained options for the microcontroller (D39). A run of 100
STM32-initiated wakes on one boot needed both, so it was driven by an ad hoc
loop on the board (`mcuwake-loop.sh` in its record).

**Decided, the path is chosen and never fallen back from.** `--control adb`
is the default and is the path that has run on the board; its commands are
unchanged. `--control ssh` is asked for by name. A run that cannot use the
path it was given is refused before any trial, and a trial that loses it
ends the run `timed_out`. Neither path is tried in place of the other: that
is REQ-012's rule, that nothing is substituted for what was asked.

**Decided, SSH goes through `unoq-ssh.sh`, and the address is held.** The
script already finds the board (`UNOQ_HOST`, adb, the remembered address) and
pins its host key, so `cycle.py` runs it and has no ssh options of its own.
The script's lookup can give a different answer once USB is lost, so it runs
once: the first command asks the board for `$SSH_CONNECTION`, and every later
command is given the address in it as `UNOQ_HOST`, or the operator's
`UNOQ_HOST` when one is set. A board that does not say where it was reached
is refused (`ssh-address-unknown`). `--serial` is optional here and is passed
as `UNOQ_SERIAL`, the name the script keeps the key and the address under.
The script itself is not changed.

**Decided, an SSH trial is started detached and polled.** The start command
is the adb one without `--reboot-if-usb-lost`: `systemd-run` returns at once
and the trial does not depend on the session, which a suspend may end. The
run then asks for `trial.ndjson` every `--poll-s` until it holds a verdict.
An `ssh` that reaches nothing (exit status 255) is the board asleep or gone,
and an answer with no verdict is a trial still running; neither ends the
wait, and the time limit ends both. There is no "left" and "returned" to
time on this path, so those two fields are null and `time_to_verdict_s` is
reported instead. `device_returned` is whether the last poll was answered,
which tells a board that is gone from a trial that hung.

**Decided, the record is copied as a tar stream, and only plain files are
taken.** `scp` would need the script's host-key and user options a second
time. `tar -C <parent> -cf - <name>` goes through the same script and is
unpacked in Python: a member that is not a plain file or a directory inside
the trial's directory fails the copy, with nothing written for it. The verdict is read
from the copy, as over adb, not from the poll that saw it.

**Decided, options after `--` are passed unchanged and checked first.** They
follow the options `cycle.py` sets. `--out`, `--alarm-s`, `--observe-s` and
`--reboot-if-usb-lost`, in any spelling `trial.py`'s parser would take, are
refused among them: `cycle.py`'s time limit and trial names depend on the
values it gave. The rest are put to the parser of the repository's
`target/trial.py`, with the mode, alarm and observation the run will use, so
that a bad option is a line on stderr and not a trial that writes no verdict
and costs its whole time limit. With no options that file is not read, and
the command is the one that has run on the board. The split at `--` is made
by hand because argparse's reading of it differs between Python versions.

**Decided, whether the trials shared a boot is read, not assumed.** Each
trial's boot ID is taken from the before-record in its copied
`suspend.json`. `same_boot` is true when every trial has one and they are
one, false when two differ, and null when it cannot be said, for example
after a trial that stopped before the suspend. `reboot_between_trials` says
only what the trials were told. A boot that changes during an SSH run is
reported and does not stop it; `trial.py`'s own `same_boot` check covers a
reboot inside a trial.

**Not decided here.** Whether SSH becomes the required control path stays an
open decision in `SPEC.md`. The password is still needed on both paths.

**Candidates, none measured.** That `sudo -S` reads the password from an SSH
session with no terminal on this image; that the detached trial survives the
session; that `SSH_CONNECTION` is set as OpenSSH documents it; that the
`arduino` user can read what `trial.py` writes as root; that the board's
`tar` writes nothing but the directory and its files; and the 2 s poll, the
10 s settling time and the 30 s given to one command.

**Evidence and its limit.** 48 tests against a fake command runner and a
stand-in script, and 60 single mutations each of which fails the suite
(`docs/VALIDATION.md`). **Nothing here has run on the board, and no ssh
command was run**: the one unit on the bench was in another session's hands.

## D43 — the clock tolerance is a fixed part plus a rate of the interval, and the verdict records the rate (2026-11-17)

Issue #66. D39 gave `trial.py`'s `*_clock_advanced` check one tolerance, 500
ms, from differences seen over trials of about 23 s. On 2026-11-17 three
longer trials showed the difference growing with the interval: the STM32's
`millis()` advanced less than Linux's `CLOCK_BOOTTIME` by about 0.1% of it,
over 126 s, 606 s and 3606 s alike. A healthy trial longer than about 8.5
minutes failed the fixed tolerance; those three passed because it was widened
by hand.

**Decided, the bound.** The two elapsed times may differ by
`--clock-tolerance-ms` plus `--clock-tolerance-ppm` of Linux's elapsed time.
The first is the allowance for the reads and keeps its name and its default.
The second is new. A rate of 0 is accepted and gives the old check.

**Decided, symmetric, and no expected rate.** The check does not subtract the
rate that was measured and bound what is left. That would build one unit's
figure into every verdict, and would take a side on which clock is off.
**Which of the two is off is not established**: neither was compared with a
reference. The bound is the same in both directions.

**Decided, the default rate is 2000 ppm, from the records of one unit.**
Twice the largest rate over the three committed records of
`trials/long-2026-11-17T060200Z` (996.2 ppm), rounded up to the next 100. A
test computes it from those files and fails if the constant is anything
else. The factor of two is a choice: a second unit, another temperature and
another day are all untried, and a bound at the measured rate would fail on
the first of them that differed. It is a candidate for any other unit.

**Decided, the rate goes in the verdict.** `rate_ppm` is the
microcontroller's elapsed time less Linux's, in ppm of Linux's, beside the
figures it comes from; null when Linux's did not advance. With a bound of
twice the rate seen, the check will not notice the rate moving by half, so
the figure is recorded for a reader or a later tool to compare. `tolerance_ms`
in the verdict is the bound applied, which is what it was in the records made
before this, where the bound was the fixed part; `tolerance_fixed_ms` and
`tolerance_rate_ppm` say how it was made.

**The cost, stated.** D39 said a reset is not seen when the microcontroller's
uptime at the first reading plus the time to its restart is inside the
tolerance. That window was 0.5 s at every length and is now 0.55 s for a
23 s trial and 7.7 s for an hour's. Every other restart loses far more than
0.2% and fails as before. A rate at or above 1000000 ppm is refused, because
it would pass a clock that did not advance at all.

**Candidates.** The 2000 ppm default, for any unit but the one measured. The
500 ms fixed part, still D39's: the RPC records need none of it, and no long
trial has used the debug probe.

**Evidence and its limit.** 19 tests, six of them reading the committed
records, and 18 single mutations each of which fails them
(`docs/VALIDATION.md`). **Nothing here has run on the board**: the one unit
on the bench was in another session's hands, and no trial has been run with
the new tolerance.

## D44 — an address remembered without a serial serves a call that names the board (2026-11-17)

Issue #67. `unoq-ssh.sh` keeps the board's address and host key under
`UNOQ_SERIAL`, or under `default` when it is not set. `cycle.py --control ssh
--serial S` passes the serial (D42), so on 2026-11-17 it looked under `S`,
found nothing, could not ask adb because the USB port was down (#27), and was
refused, while the address sat under `default` from the script's use on its
own. One board had two memories.

**Decided, the entry kept without a serial is the fallback, and only that
one.** With `UNOQ_SERIAL` set, the order is `UNOQ_HOST`, adb, the entry under
the serial, then the entry under `default`. The script says on stderr that it
did so and which address it took. An entry under some other serial is never
used: that is another board by its own name.

**Decided, an entry records the serial it was read from.** A read over adb
writes the address and, on a second line, `UNOQ_SERIAL` or what
`adb get-serialno` answered. With that line the `default` entry is used only
for the serial it names, and a call for another serial is refused and told
why. An entry written before this has one line; it is used, and the script
says that it does not say which board it was read from. That is the case on
the bench today, and refusing it would leave the defect as it was until the
next read over adb. The risk is the one the remembered address always had: a
DHCP address may belong to something else by now.

**Decided, the host key stays under the name asked for.** Only the address is
borrowed. `cycle.py` holds the address for the run by setting `UNOQ_HOST`,
which skips the lookup, so a key name that followed the entry would differ
between a run's first command and the rest. The first contact under a serial
therefore records whichever key answers, as a first contact under any name
does; the key recorded under `default` is not consulted for it.

**Decided, nothing is copied.** The fallback does not write an entry under
the serial. Only a read from the board over adb is remembered, as before.

**Decided, the refusal leads with the variable.** It says to set `UNOQ_HOST`
before anything else, so the 400 characters `cycle.py` keeps of it hold that,
then names the entry it looked for and, when the `default` entry was for
another board, that. Without `UNOQ_SERIAL` it names the serials that have an
entry and does not choose one.

**Decided, `cycle.py` repeats the script's stderr from the lookup.** It
captured and dropped it, so the announcement above, and the older one for a
remembered address, reached nobody in a run. It goes to stderr once, with the
password removed and cut at the same length as a record's detail. It is a
hint: stdout is still the one JSON object, and no record carries it. The
script ends by exec'ing `ssh`, so what that `ssh` writes to stderr on the
same command is in the same stream and is passed on with it, unlabelled:
`cycle.py` does not tell the two apart, and a line beginning `unoq-ssh:` is
the script's.

**Rejected: writing one entry under both names at each adb read.** It serves
only reads made after the change, and leaves two entries to go stale apart.

**Candidates, none measured.** That `adb get-serialno` prints the serial
alone on one line, and `unknown` or an error when it has none; and the
one-line form of `ip -4 -o addr show wlan0` as the stand-in prints it.

**Evidence and its limit.** 25 tests, the script run by `/bin/sh` against
stand-in programs named `adb` and `ssh`, and 29 single mutations
(`docs/VALIDATION.md`). **The changed script has not run against the board, a
real adb or a real ssh**: the one unit on the bench was in another session's
hands.

## D45 — over adb, a verdict read from a board that never left ends the wait (2026-11-18)

Issue #79. Over adb `host/cycle.py` (D37) waited for the board to leave
`adb devices`, because a suspend loses the USB port (#27), and for the
trial's reboot to bring it back. A trial that stops before the suspend
(REQ-028: a probe that cannot be read, an arm that is refused) writes its
verdict, finds the USB controller still `configured` and does not reboot. The
board never leaves, so the run waited the whole time limit and reported
`timed_out` at `wait_drop` with no reason. Seen on 2026-11-17 on image
`20260528-558`: five minutes for a trial that had ended in a second.

**Decided, the signal is the verdict in the record.** While adb lists the
board, each poll also runs `adb -s <serial> shell 'cat <dir>/trial.ndjson'`.
A record that holds a verdict and no `reboot` record is a trial that is over
on a board that is staying: the directory is pulled and the verdict read from
the copy, as for any trial. This is what the SSH path has done since D42,
with the same request.

**Decided, not the unit's state.** The issue offered either. `systemd-run`
picks the unit's name and `cycle.py` does not read it; naming the unit would
change the start command, which is the one that has run on the board, with
no board to try the change on. So a trial whose unit exits with **no**
verdict still waits the limit, as it does over SSH (#81).

**Decided, only a board that adb lists is asked.** When `adb devices` gives
no answer the record is not asked for: that is adb failing, and it is
neither the board leaving nor a reason to believe the next command. A
request that exits non-zero, does not return or holds no verdict is a trial
still running, and is not an error. The time limit still ends a trial that
neither leaves nor gives a verdict, with the same `timed_out` at
`wait_drop`.

**Decided, a `reboot` record means the board is about to leave.** `trial.py`
writes it after the verdict when it is going to reboot. A record that holds
one does not end the wait; the drop and the return are waited for as before.

**Decided, the verdict is the trial's, and is not second-guessed.** A verdict
read this way that passes is a pass, and the run goes on to the next trial
on the same boot. The orchestrator adds no check of its own that the port
was lost: REQ-017's checks are the wrapper's. No such trial has been seen on
this board, where every suspend has lost the port.

**Decided, what the record of such a trial says.** `time_to_verdict_s`, the
field the SSH path already has, and null for `time_to_drop_s` and
`time_to_return_s`. `device_returned` stays null: it did not return, it never
left.

**Decided, the reason goes in `detail`, on both paths.** A trial that stopped
before the suspend fails most of its checks, and the one sentence that says why
is the verdict's `stopped_before_suspend`. `detail` of a `verdict_fail` was
the wrapper's `error` or null; it is now the `error` when there is one and
otherwise that sentence. The verdict is read by one function for both paths,
so the SSH path gains it too.

**Decided, the SSH path's loop is not touched.** It has run on the board and
this issue is not about it. The adb path's two waits now share one bounded
loop, `polls()`, and `wait()` loses its `want` parameter, which had one
value left.

**The cost, stated.** One more adb command per poll until the board leaves.
A drop is therefore seen later than before by the time that command takes,
and by up to the 30 s one command is given if it does not return, so
`time_to_drop_s` is not comparable with the runs of 2026-11-16 to that
extent. What the command costs on the board is not measured.

**Not closed.** `trial.py` writes the verdict, syncs, prints, and only then
writes `reboot`. A request that reads the record in between sees a trial
that is over and staying, and the run would pull from a board about to
reboot. It needs adb to answer while the USB controller reads other than
`configured`, which no record shows.

**Candidates, none measured.** That `adb shell cat` can read a record
`trial.py` wrote as root; that `adb shell` returns `cat`'s exit status and
adds nothing to its output; that a request in flight when the port is lost
ends promptly; and that a stopped trial leaves the controller `configured`,
which is read from `trial.py` and from the one observation on the issue.

**Evidence and its limit.** 21 tests against the fake command runner and 33
single mutations, each of which fails the suite (`docs/VALIDATION.md`).
**Nothing here has run on the board, and no adb command was run**: the one
unit on the bench was in another session's hands.

## D46 — the BugHopper's console and control outputs become two host tools, safe by construction (2026-11-18)

Issue #77. On 2026-11-17/18 a BugHopper on JCTL gave the bench a serial
console and host control of three board lines, through scratch scripts
committed as records (`trials/image-survey-2026-11-18/tools/`): `conlog.py`
recorded the console, `cbus.py` drove the outputs by mask, `eeprom.py` read the
adapter's configuration. They worked, and they are not tools: `cbus.py set 5`
holds the board's power switch off until someone remembers to release it,
`cbus.py pulse 1` drives a line whose effect is not known, the serial number is
a constant in each, and `conlog.py`'s trace ends without a reason when it is
killed, which is how the survey ended it.

**Decided, two tools, not one.** `host/console.py` records; `host/bughopper.py`
drives. A recorder runs for minutes in the background and a control action
lasts two seconds; they share the adapter and nothing else, and the measured
fact that the outputs can be driven while the serial driver is attached is
what lets them run side by side.

**Decided, the adapter is named by its USB serial number, from an option or
`BUGHOPPER_SERIAL`, and never by a device path** (D12's rule). The recorder
finds the port in pyserial's list of the host's ports by that number and
FTDI's FT-X IDs, `0403:6015`; the control tool finds the USB device the same
way through pyusb. Neither opens or sends anything to another device, which on
this bench includes a second USB serial adapter. Two matches are refused, not
chosen between.

**Decided, the recorder opens the port as the scratch recorder did, and keeps
what it has.** 115200, raw, `CLOCAL` and `CREAD` set, `HUPCL` cleared, no
modem-control call of its own. One change: the settings are applied with
`TCSANOW` and not `tty.setraw`'s default `TCSAFLUSH`, which discards input
already received. The trace follows `host/capture.py`'s rules where they
apply: a host monotonic stamp on every record, a reason on every ending
(REQ-016), the operator's endings drained (REQ-020), the cut line kept
(REQ-021), a structured refusal (REQ-022). What differs is what a console is: a
line is text, not a record from a recorder, so there is no `parse_error`; bytes
that are not UTF-8 are kept in hex; and a login prompt never ends in a newline,
so bytes followed by a quiet half-second are written as a `partial` line where
`capture.py` would hold them. A SIGTERM is an ending of its own,
`terminated`, because the survey stopped its recorder with `kill`. What the
recorder sends is written to the trace as typed, so it is not a way to type a
password, and no option makes it one.

**Decided, the control tool has named actions and no masks.** `power-cycle`
pulses CBUS2 for the 1.5 s that was measured, with no option to change it.
`vol-down-pulse` takes `--ms` from 50 to 500, default 200, the length
measured; 500 is a bound, not a length shown safe, since whether a long low on
VOL_DOWN resets the board is #18's question. `forced-boot hold|release`,
`release` and `status` complete the set. CBUS1, expected to be `PM_RESIN_N`,
did nothing visible in three pulses and has no name: `raw-pulse --cbus N --ms
N --unverified` reaches it, or any output, and the flag is required.

**Decided, every action ends released unless it is a hold, on every ending.**
Each write sets all four outputs, so there is no state for one action to leave
behind for another. The last write of an action is made in a `finally` with
SIGINT and SIGTERM ignored while it is made, so Ctrl-C, a SIGTERM, a failed
transfer or a defect during a pulse still releases the line. A release that
itself fails is reported as `released` false and exit status 1. The outputs
are read back after every action and must match what was driven.

**Decided, a held forced boot is never carried into a power cycle by
accident.** While CBUS0 reads back held, every action but a release, a hold
and a power cycle asked for with `--into-flashing-mode` is refused. That flag
holds CBUS0 before the power pulse and leaves it held, which is how the survey
put the board into flashing mode. The tool flashes nothing, and image flashing
stays out of the repository: `survey.sh` is a record.

**Decided, the EEPROM is checked before any write.** All four CBUS pins must
be in I/O mode, because every write drives all four. The bench's adapter's
EEPROM, as `eeprom.py` printed it, is the fixture the tests read their
adapter's from.

**Decided, neither tool needs its USB library to load.** pyusb is new and is
imported only when an action runs; pyserial only when the ports are listed. CI
has neither. A missing one is a refusal.

**Rejected: an output's state remembered in a file between runs.** The
adapter itself holds the outputs between runs and reads them back; a file
could disagree with it.

**Rejected, for now: logging in and running commands over the console.**
`concmd.py` did it with a password from an environment variable. A tool that
types a password into a channel this lab records needs its own decision, and
is filed as a follow-up with a host-driven VOL_DOWN wake in `cycle.py` (#83).

**Candidates, none measured by these tools.** That pyserial lists the
BugHopper once, as `/dev/cu.usbserial-DP040T7C`, on macOS; that pyusb reads
its serial number without privileges; that the pin byte's low nibble reads
back the levels driven (the scratch tools printed `0xf0` released and `0xf1`
held, and `0xe0` once, so the high nibble is not checked); what that byte
reads before any bit mode has been set since the adapter was plugged in; the
half-second quiet time and the 4096-byte line bound; the one-second drain.

**Evidence and its limit.** Tests against a fake FT230X at the level of the
control transfer and a fake port on a fake clock, one class against a
pseudo-terminal, and single mutations (`docs/VALIDATION.md`). **Neither tool
has run against the BugHopper, its driver or the board**: the operator's
session was using them.

## D47 — the Bridge sketch is built to wait for Linux, and the first RPC reading waits for it to register (2026-11-18)

Issue #78. After an upload, `firmware/uno_q_wake_bridge` answered over RPC.
After the next reboot of Linux it answered `method eel_state not available`
and kept doing so, which made every trial after the first in a
`cycle.py --control adb` run fail at its first probe. Measured on 2026-11-18
(`docs/VALIDATION.md`, `trials/bridge-reboot-2026-11-18/`): a Linux reboot and a
power cycle both reset the STM32. The sketch, built with the startup mode the
procedure gives the independent sketch, Immediate, then starts before the
router has opened the UART. By the library's source, its `Bridge.begin()`
sends one `$/reset` and waits for the answer with no limit, so `loop()` never
runs and nothing is registered. Separately, a router restarted on its own
forgets the sketch's calls while the sketch runs on.

**Decided, the Bridge sketch is built "Wait for Linux"
(`wait_linux_boot=yes`), and the independent one stays Immediate.** The core's
loader then holds the sketch until the router's unit raises the line that ends
the boot animation, after the router has started, which is the mechanism
Arduino provides for exactly this. It answered after 8 of 8 consecutive
restarts. Rejected:

- *Uploading after every reboot*, the handoff's instruction until now. It
  works around the cause and needs the USB port, which a suspend loses (#27).
- *Resetting the STM32 after the router is up* (`arduino-reset.sh`). It works
  on `441` and did not on `558`, and it is a step for every caller to remember.
- *Changing the sketch so it does not block in `setup()`.* The library gives
  no time limit on a call and no notice when the router restarts. A sketch
  that registered from a thread of its own, or again and again, would be
  working against the library rather than with the loader.

The Bridge sketch already depends on Linux (REQ-027 says so). Waiting for it
costs the sketch's first seconds after a restart, during which it could not
answer anyway, and the independent sketch of REQ-011 is not touched. The cost
that is not measured: the loader plays its animation on the LED matrix while
it waits, so the board's draw just after a restart differs with the build.

**Decided, the first reading over RPC in `trial.py` waits, bounded, for a sketch
that has not registered yet** (`--rpc-wait-s`, default 30 s, 0 for one try).
With the loader waiting, the sketch first answered 23.08 to 23.97 s into a boot,
and `cycle.py` over adb started the next trial 3.5 s after the latest of
those only because of its settling time. With none, the trial asked at 17.6 s and failed.
The wait is in the trial and not in the orchestrator: the trial is what needs
the call, and it is the same after any restart, whoever started the trial.
Only the two answers a not-yet-registered sketch gives are waited on: no router
socket, and the router's code 2, `ErrCodeMethodNotAvailable`. A sketch that
answers wrongly stops the trial at once, as before, and the wait never becomes
a trial without the probe (REQ-012's rule). The default is a candidate taken
from eight boots of one unit, with about 6 s to spare. The wait is bounded by
the sum of its sleeps, so it ends whatever the clocks do, and it comes before
the RTC alarm is armed, so it cannot use up the backstop.

**Not decided**: what to do about a router restarted on its own. Nothing seen
restarts it except a reboot, and `Restart=always` in its unit would bring it
back without the sketch's calls; `arduino-reset.sh` restores them on `441`.

## D48 — the trial's unit is named, and one that has ended with no verdict ends the wait (2026-11-20)

Issue #81. `host/cycle.py` ends a trial's wait on a verdict in the record:
over SSH since D42, over adb with the board still listed since D45. A trial
whose unit exits without a verdict (`trial.py` not at `--trial-py`, an
option the board's copy refuses, an existing `--out`, a unit that is not
root, a process killed) was seen on neither path, and the run waited the
whole `--trial-timeout-s` and reported `timed_out` with no reason. D45 left
this open on purpose, because either remedy changes or depends on something
not yet measured on the board.

**Decided, the unit is named with `systemd-run --unit`, not read from what
`systemd-run` prints.** The issue offered both. The name is
`eel-trial-NAME.service`, NAME being the trial's directory name, which is
already unique per run and per cycle and uses only characters a unit name
allows. Naming it costs one option in the start command and nothing to
parse. Reading the printed name would depend on the wording of a message
(`Running as unit: run-u123.service`, on stderr in the versions read), which
no record from the board holds and which is not an interface. The start
command, which has run on the board since #14, changes by that one option:
that change has not run there.

**Decided, the question is `systemctl is-active`, and only two answers are
an end.** It is asked after each poll at which the board answered the request
for the record with no verdict in it, or answered that there is no record.
`inactive` and `failed` end the wait. No answer, an error, an empty line,
`active`, `activating`, `deactivating` or any other word is a unit that may
still be running, and the wait goes on to the time limit as before. With
`--collect` an ended unit is unloaded, so the question cannot tell an exit
status from a kill; it does not need to: a unit that `systemd-run` started
and that is now gone has ended. That `systemctl is-active` says `inactive`
for a collected transient unit on the board is a candidate, read from
systemd's documentation, not observed.

**Decided, the record is read once more before an end is reported.** The
trial writes its verdict and then exits: a verdict written between the poll
and the question would otherwise be reported as an end with none. The second
read is `test ! -e REC || cat REC`, which succeeds with nothing when there is
no record, so that a trial that never made its directory is an end, and a
read that fails (the board leaving, an I/O error) is not taken for an empty
record. A verdict in it, or a read that fails, does not end the wait; the
next poll judges the verdict as before.

**Decided, a verdict followed by `reboot` is not asked about.** Over adb such
a board is about to leave, and its unit ends with the reboot. The question is
asked only when the record holds no verdict.

**Decided, what the unit said is the end of its journal, read through sudo.**
`sudo -S -p '' journalctl --unit UNIT --output cat --no-pager --lines 20`,
with the password on stdin as for the start command: the unit runs as root,
and whether the `arduino` user may read the system journal is not known. The
last 400 characters of what it printed go into `detail`, with the password
redacted, after `unit UNIT is STATE and its record holds no verdict`. It is
the reason and does not decide the end: a journal that cannot be read still
ends the trial, with what the read said.

**Decided, the outcome is `unit_ended`, at the phase the wait was in.**
`wait_drop` over adb, `wait_verdict` over SSH, where `device_returned` is
true: the board answered. Nothing is pulled: a trial that ended this way may
have no directory, and a partial record would be judged `no_verdict` anyway.
Each trial line carries its `unit`.

**Not decided**: what the board's `systemd-run`, `systemctl` and
`journalctl` do with these commands. The change has run against the fake
command runner only. Until one provoked case runs on the board with an
operator present (#81 stays open for it), the three commands are candidates.

## D49 — a command over the console: the password from the environment, typed at one prompt, never written (2026-11-20)

Issue #83. The scratch `concmd.py` (`trials/image-survey-2026-11-18/tools/`)
logged in on the board's serial console with a password from an environment
variable and ran one command. D46 left it out of the supported tools on
purpose: `host/console.py` writes everything it sends into its trace, and a
tool that types a password into a channel this lab records needs its own
decision on where the password comes from, how it is kept out of the record,
and how a command's end is recognised. This is that decision. The tool is
`host/concmd.py`. It finds and opens the BugHopper's port with `console.py`'s
own code (REQ-030), and it adds nothing to the board's side. Before the PR
was opened, an Opus review of the first version for every path by which the
password could reach a file, a trace, stdout, stderr, an exception's message,
the process list or the port outside a login found five problems and nine
points of hardening, and a second pass over the fixes found four more and
three points of hardening. The rules below are the version after both.

**Decided, the password comes from an environment variable named by
`--password-env`, and from nowhere else**, as `cycle.py`'s sudo password does
(D37). Rejected:

- *A command-line argument.* It is in the process list for the life of the
  run and in the shell's history after it.
- *A file with restrictive permissions, refused otherwise.* It is a second
  copy at rest on the bench host that someone has to create and remove, and
  it protects against nobody the variable does not: both are readable by the
  operator's own user and by root. It can be added beside the variable later.
- *Asking on the terminal.* The tool is meant to run from scripts as well as
  by hand, with one JSON result; a prompt needs a terminal.

No option takes a password, and the parser takes no abbreviation, so `--pass`
is not read as `--password-env`. Its refusals repeat nothing that was given:
a word it does not recognise is counted, and a message of argparse's own that
quotes a value (an invalid number, `-h` with letters after it) keeps only the
argument's name, so a password typed on the command line by mistake stays off
stderr. The docstring's example reads the variable with `read -rs`, which
keeps it out of the shell's history too.

**Decided, what is refused before any port is looked for, with nothing said
of the password:** the variable unset or empty (`password-env-unset`; the
option's value is not echoed, in case it is the password); a password with a
control character, which the console would act on, one shorter than 4 bytes,
which would mark ordinary text all through the record, or one inside the
marker, or one inside anything else the tool types or writes of its own
(`exit`, the frame the command is typed in, a record's keys and fixed words,
its own messages), where its redaction would show it to anyone who knows the
form (`password-unusable`); and a password that the command, `--user` or
`--hostname` holds (`password-in-argument`), because it would be typed where
the console echoes it and a shell keeps it in its history. A signal before
the port is used is a refusal too, `interrupted`: nothing has been typed, so
there is nothing to end.

**Decided, the password is typed at one place only.** The prompts are matched
whole, on the unfinished line after colour codes and carriage returns are
removed (CSI codes, OSC codes such as the `ESC ] 104` the board's console
printed after a getty restart in `bridge-reboot-2026-11-18`, string codes and
two-byte codes), against the board's host name (`--hostname`, default `uno-q`, as the
console printed it on 2026-11-18), each prompt ending in one space:
`uno-q login:`, then, after the user name is typed, `Password:` only when the line before it is exactly the echo
`uno-q login: arduino`. Any answer must have been followed by 0.2 s of
nothing, measured from the read that brought it, and must begin on a line
that started after what was last typed. What the port held when it was
opened is read and recorded before anything is typed. A shell prompt is
`NAME@uno-q:DIR$` or `#`, and a space, where DIR may hold spaces. A failed login is not tried again. The first
version matched the end of whatever a read returned; the review showed a log
follower on a logged-in console, whose reads ended `pam_unix(login:` and then
`bad password:`, getting the user name and the password typed into the shell
it was running in. With the rules above that console is answered with nothing
but the wake, and so is another host's login (a `telnet` session showing
`rpi login:`).

**Decided, the password is never written: what is written passes one
function.** Every record the tool writes to the trace, the result on stdout
and every refusal go through one function that replaces each occurrence of
the password in every string, keys included, overlapping occurrences as one.
In text it also replaces the forms `repr()` and `ascii()` give it, because an
exception's message quotes a path that way, and the first version's
`trace-unwritable` for a path holding the password left it there. A console
line's bytes are scrubbed before its `hex` is taken. The trace's `sent` record
for the password holds the fixed marker `[redacted]` and `redacted` true, and
not its length, without relying on that function. A console line is written
only when its newline arrives. Bytes that are not a whole line are withheld,
with neither their text nor their length written, and the result has no count
of bytes received, from which the length could be worked out: those left with no newline at the end
(usually the last prompt), and a line past 64 KiB, which ends the run, up to
its newline. The first version marked a tail that could begin the password
instead; the review showed that whether a mark appeared then said what the
password begins with, and the second pass that a withheld echo's length is
the password's. Nothing is copied to stderr, no child process is
started, the trace is created readable by its owner alone, core files are
disabled, and the port is asked for exclusive use (`TIOCEXCL`), so that a
recorder opened after this tool cannot take half of what the board sends.

**The limits, stated.** A password that is a word of the console's own text
(its banner, a prompt, a command's output) or of an operating system's error
message is replaced there too, and its redaction there shows it to a reader
who knows that text; only what this tool writes of its own is refused. The
replacement is of whole occurrences. An echo of
the password that another writer on the console splits (a kernel message in
the middle of it) leaves its pieces unmarked, and a program that already had
the port open when the tool started reads its share of the bytes and records
them by its own rules. The defence against both is that the password is typed
only at a password prompt, where `login` has turned the echo off; the
scrubbing is a second line, not the first. Whether the FT230X's driver
honours `TIOCEXCL` is a candidate: a pseudo-terminal on the macOS bench host
does not.

**Decided, the command's end is a line the shell prints, with a nonce.** The
command is typed as one line,
`echo "EEL-""BEGIN-<nonce>"; COMMAND; echo "EEL-""END-<nonce>:$?"`, with a
nonce of 16 hex digits new to each run, drawn again (up to 8 times) when the
line typed or the END line would hold the password. The shell's echo of the typed line
holds `EEL-""END-`, which the quotes split, and never the line it prints; a
nonce from another run cannot end this one. The output is the lines between
BEGIN and END, the text before END on its line included, and the exit status
is END's number. END is found in the line as it arrived; an occurrence of the
password that runs from the output into the END line is cut off the output
and marked, so a piece of it is not kept and the end is still found. `concmd.py` did the same with
the mark split in two, a nonce from the clock and no exit status. Rejected:
*the next shell prompt*, which a command's own output can print; *a quiet
time*, which a command that pauses would end early. A command that does not
end in `--timeout-s` (default 30 s, a candidate, as the scratch tool's) is
sent one Ctrl-C and the run ends `timed_out`. One that ends in `&`, `;`, `|` or
`\`, holds a control character or is not UTF-8 is the parser's refusal. A
command the shell refuses to parse prints no BEGIN line and is found by the
time limit, not sooner.

**Decided, a login this tool made, or may have made, is ended by it.**
Whatever ended the run but a lost port, `exit` is typed and the login prompt
waited for, so a shell is not left logged in on a console anyone with the
adapter can reach. The login counts as possibly made from the moment before
the password is typed, so a trace that cannot take the record of it, or a
signal just after it, still ends the login. An `exit` at a login prompt, when
the password was wrong after all, is a user name that will time out. A shell
found logged in is left as it was found. SIGINT, SIGTERM and SIGHUP end the
run the same way, as `interrupted`, `terminated` and `hung_up`.

**Decided, the result.** One `command_end` record, the trace's last line and
the one object on stdout: `outcome` (`completed`, `login_failed`, `timed_out`
with the phase, one of the three signals, `line_too_long`, `port_lost` or
`internal_error`), `exit_status`, `output`, whether a login was made and
ended, and what the cleanup did. Exit status 0 only when the command ended
with status 0 and any login made was ended, 1 otherwise, 2 for a refusal
with no trace.

**Candidates, none measured.** That the board's getty and login end their
prompts, `uno-q login:` and `Password:`, with one space and no newline (the
login prompt is in `tools-bughopper-2026-11-18T025457Z`; the password prompt is
not in any record), echo the user name, and print `Login incorrect` about 3 s
after a wrong password; that `login` turns the echo off before its password
prompt is quiet for 0.2 s; that the `arduino` user's prompt is
`arduino@uno-q:DIR$` and a space, after colour codes, and its shell one in which
`"EEL-""END-"` is `EEL-END-` and `$?` is the last command's status; the
0.2 s, 10 s and 30 s limits.

**Evidence and its limit.** Tests against a fake board on a fake port and a
fake clock, which answers as a getty and a shell would, with a leak check
that tests show failing when the scrubbing is removed, and single mutations
(`docs/VALIDATION.md`). **The tool has not run against the BugHopper, its
driver or the board.**

## D50 — a VOL_DOWN pulse timed by the host becomes a cycle option, recorded as host-timed and claiming nothing (2026-11-20)

Issue #83, the second item. On 2026-11-18 a CBUS3 pulse from the BugHopper
woke Linux from s2idle 3 times of 3, timed by hand from the host 22 to 23 s
into each trial (`trials/voldown-wake-2026-11-18T013603Z/`), and the same was
done once more through `bughopper.py` (`tools-bughopper-2026-11-18T025457Z`).
`host/cycle.py` could not drive it: the pulse was a second command typed at
the right moment. `trial.py --arm-ms` does the same for the STM32's countdown
(D39), with the RTC alarm as backstop and a `woke_before_backstop` check.

**Decided, `cycle.py --vol-down-at-s S` runs `bughopper.py vol-down-pulse`
S seconds after each trial's start command, from the host.** The run sleeps
until then after the start command returns, runs the tool beside it with
`--serial` from `--bughopper-serial` or `BUGHOPPER_SERIAL` and `--ms` from
`--vol-down-ms` (default 200, the length measured; bounded 50 to 500 as the
tool bounds it), and only then waits for the verdict as before. The pulse
comes before the wait rather than inside its polls, so that both control
paths share one rule and neither loop is changed; the cost is that over adb
the board's leaving is first looked for after the pulse, and `time_to_drop_s`
is at least S. Rejected: *a pulse from `trial.py`*, which runs on the board and
cannot reach the adapter on the host; *a second process beside the run*, which
would put the pulse's timing and its failure out of the run's record.

**Decided, the RTC alarm stays the backstop, and three checks are the
script's own.** `trial.py`'s verdict is the trial's, and is not changed: no
option is passed to it, since its `woke_before_backstop` needs `--arm-ms`. To
a trial whose verdict passed, the run adds `vol_down_pulsed` (the tool exited
0 and its result says `ok`; one without the other is not believed),
`vol_down_on_time` (it was started and it returned before the backstop) and
`woke_before_backstop` (the verdict's suspended time is no more than
`--alarm-s` less `--vol-down-margin-s`, default 5, as `trial.py`'s margin). A
failure of any is `wake_fail`, phase `wake`, which stops the run like any
failure; the record has been copied first, because the board, if the pulse
did not wake it, wakes at its alarm. A trial whose verdict failed is
`verdict_fail` as before, with the pulse still in its line. The parser refuses
a pulse that, with LATE_S added, would not fall before the backstop, as
`trial.py` refuses an arm that cannot be told from it.

**Decided, a late pulse is not sent.** One that cannot be started within
LATE_S (1 s, a candidate) of its time, because the start command returned
late, is not sent: it could not be told from the backstop, and it would press
a key on a board in a state nobody knows. The line says how late it was and
that it was not sent, and the trial fails `vol_down_on_time` and
`vol_down_pulsed`. A tool that does not return in PULSE_CAP_S (15 s, above
its worst case of about eight 1 s transfers and the pulse) is killed and
reported with the line's state unknown, because a kill does not run its
release; it has no return time, and fails `vol_down_on_time` as well.

**Decided, the adapter is asked before the first trial.** `bughopper.py
status` must exit 0 with `ok`, all four outputs in I/O mode and none held, or
the run is refused `bughopper-unavailable` before any trial starts, so that a
missing adapter or a held forced boot costs nothing on the board.

**Not decided, and kept open: whether a host-timed pulse counts toward
AC-003.** That is the operator's question in SPEC.md (the BugHopper as lab
equipment): REQ-010 has the wake pulse from the recorder or the
microcontroller, and AC-003 needs a valid energy window, with the pulse timed
by the recorder, not by the host. This change makes the trial possible to run
and to record; it does not answer the question. The summary's `wake` names
the source, `host_timed_vol_down`, carries `ac_003_claimed`, always false,
and a sentence saying the question is open. Nothing in a verdict or a summary
says AC-003, AC-004 or AC-006 is met.

**Candidates, none measured.** That the time from the start command to the
suspend is short enough that a pulse at S lands in the suspend (22 to 23 s
did on 2026-11-18, with a 60 s alarm); LATE_S; PULSE_CAP_S; that
`bughopper.py`'s exit status and `ok` agree, which its contract says and its
tests show against a fake adapter.

**Evidence and its limit.** Tests against the fake command runner and fake
clock on both control paths, with a stand-in for `bughopper.py`'s results, and
single mutations (`docs/VALIDATION.md`). **Nothing here has run on the board or
the BugHopper**: the operator runs it on the bench (#83 stays open for it).

## D51 — the operator approves D49 as written (2026-11-20)

Issue #94. D49 (the console command tool's password handling, `host/concmd.py`,
REQ-032, PR #92) was the lab's decision, written with the change that made the
tool. **Decided by the operator, the repository's owner, on 2026-11-20: D49 is
approved as written.** D49 is not edited; it stands as the rule.

What this changes: D49 is now the operator's decision as well as the lab's, so
a change to where the password comes from, where it is typed or how it is kept
out of every record needs a new entry that supersedes D49, not a revision of
the tool alone.

What it does not change: no code, no requirement and no record. Approval of the
rules is not evidence that the tool keeps them on the bench: `host/concmd.py`
has run against fakes only, not against the BugHopper, its driver or the board,
and its first run with the operator is still open in #83.

## D52 — a VOL_DOWN pulse timed by the host is a wake source of the lab and counts toward AC-003 (2026-11-20)

Issue #94. D50 made `host/cycle.py --vol-down-at-s` pulse the BugHopper's
CBUS3 (VOL_DOWN) a set time after each trial's start, and left open the
operator's question in `SPEC.md` (the BugHopper as lab equipment): whether such
a pulse is a wake source of the lab, which REQ-010's selector between the
recorder and the microcontroller does not describe, and whether a trial woken
by it can count toward AC-003, whose pulse the procedure has timed by the
recorder. **Decided by the operator on 2026-11-20: a VOL_DOWN pulse timed by the
host through the adapter's control tool (REQ-031) is a wake source of the lab,
beside REQ-010's selector, and a trial woken by it counts toward AC-003 as an
external wake.** D50 is not edited.

What this changes: `SPEC.md` names the host-timed pulse in REQ-010 and AC-003,
and REQ-025 no longer says the question is open. The sentence `ac_003` in
`cycle.py`'s summary says the wake counts toward AC-003 and that the run does
not meet it. The part of the BugHopper item in `SPEC.md` that asked this is
resolved.

What it does not change:

- **AC-003's other conditions.** The same boot ID, a positive suspended
  duration, exactly one wake pulse, no rise in the failed-suspend count and a
  valid energy window are all still required. `cycle.py` measures no energy,
  so no trial it drives meets AC-003, and no trial meets AC-003 until the
  INA228 is on the bench (#30). The summary's `ac_003_claimed` stays false;
  nothing in a verdict or a summary says AC-003, AC-004 or AC-006 is met.
- **REQ-010.** The recorder's and the microcontroller's outputs stay selected
  in hardware and never connected to each other. The host's pulse is not a
  third position of that selector.
- **The rest of the BugHopper item.** Whether its console becomes a control
  path for trials beside adb and SSH, and whether CBUS2 is the recovery
  control of #14 (which needs a deliberately hung board first), were not
  decided and stay open in `SPEC.md`.
- **What has been shown.** `cycle.py`'s pulse has run against fakes only; the
  3 of 3 wakes of 2026-11-18 were timed by hand with scratch tools
  (`trials/voldown-wake-2026-11-18T013603Z/`). The time from the start command
  to the suspend, LATE_S and PULSE_CAP_S remain candidates (D50).

## D53 — the Bridge router's UART is a supported wake path (2026-11-20)

Issue #94, for #57. With `ttyHS1`'s `power/wakeup` attribute enabled, traffic
from the Bridge sketch on the router's UART woke Linux from s2idle: 4 of 4 with
a scratch sketch and 0 of 3 with the attribute disabled (2026-11-16,
`trials/bridge-2026-11-16T205136Z/` and `bridge-2026-11-16T205559Z-repeat/`), then 100 of 100 on one boot through
`uno_q_wake_bridge` and `trial.py --probe rpc --arm-ms N --uart-wakeup enabled`
(`trials/mcuwake-x100-2026-11-16T221933Z/`). `SPEC.md` left open whether that
is a wake path of the lab or only a trial, since REQ-010 speaks of a pulse
selected in hardware and the procedure wires that pulse to VOL_DOWN. **Decided
by the operator on 2026-11-20: a wake initiated by the STM32 over the Bridge
(MessagePack-RPC through the router, with the router UART's `power/wakeup`
enabled, REQ-027 to REQ-029) is a supported wake path of the lab, beside the
VOL_DOWN pin.**

What this changes: the open decision in `SPEC.md` is removed, and REQ-010 names
the path. A trial that uses it is a trial of a supported path, not an
experiment.

What it does not change:

- **The independent sketch.** `firmware/uno_q_wake` keeps no Bridge
  dependency (REQ-011), so that a Linux-side failure cannot be confused with
  the microcontroller stopping. The Bridge path is `firmware/uno_q_wake_bridge`
  only, and it depends on the router running and on its start order: a router
  restarted on its own forgets the calls until the STM32 is reset (REQ-027,
  D47, #87).
- **The VOL_DOWN pin.** The procedure's wake through VOL_DOWN stays the
  path the fixture is built for; this one is beside it, not in place of it.
- **Acceptance.** Whether a trial woken over the Bridge meets AC-004 was not
  decided. AC-004 is AC-003 plus heartbeat edges, and AC-003's "exactly one
  wake pulse" is an edge on the wake line the recorder observes, which a wake
  over the UART does not make. It is listed as open in `SPEC.md`. No trial
  meets AC-003 or AC-004 without a valid energy window in any case.
- **What is not known.** Which notification wakes Linux, and how long after
  its first byte, is still not established, and nothing has run on header
  power (#57, #73). All the wakes above were on a USB-powered board with no
  fixture.

## D54 — the number of wake notifications is a parameter of a third call, not a build constant (2026-11-26)

Issue #98, from #72 item 4. When its countdown fires, `uno_q_wake_bridge`
sends 20 notifications 50 ms apart over the Bridge UART, and every
STM32-initiated wake on record was made with the 20. Which of them wakes
Linux, and whether fewer would, is not known. To find out, a trial must be
able to ask for fewer.

**Decided: a third call, `eel_arm_burst(delay_ms, burst)`, with `burst` from 1
to 20, and `trial.py --arm-burst N`, which needs `--arm-ms`. `eel_arm` and the
D4 line keep sending 20.**

- **Against a build constant.** A constant needs one upload per count, and
  with it the two counts are compared across uploads and STM32 starts, not
  trial by trial on one boot. A count chosen at the arm lets one run of
  trials alternate them, and each trial's record says which it asked for.
- **Against a second parameter of `eel_arm`.** Arduino_RPClite 0.3.1 refuses
  a call whose parameters do not match the function's in number
  (`wrapper.h`), so a second parameter would make every `eel_arm 20000`
  already written, `trial.py`'s and the records' included, a failed call.
  A third call leaves those as they are.
- **The fewest bytes.** One notification is the smallest unit the router
  takes as a message. Fewer bytes than that would be a fragment the router
  does not parse, and whether such bytes wake Linux is a question about the
  UART, not about the sketch; it is not asked here.
- **What it does not say.** Nothing here has run on the board. A sketch
  uploaded before this change has no `eel_arm_burst`; the router answers
  that the method is not available, the arm fails and the trial stops
  before the suspend (REQ-028), so an old upload cannot pass as the new one.

## D55 — `cycle.py` holds a sleep assertion and ends a trial the host slept through (2026-11-26)

Issue #100. On 2026-11-21 the bench host, a Mac on battery, slept through
most of two `cycle.py` runs, and the summary of an hour's trial gave
`time_to_verdict_s` 390.0 s (`trials/bench-2026-11-20T2337Z/`). Every time
`cycle.py` keeps is by `time.monotonic()`, which on this host's Python is
`mach_absolute_time()` (`time.get_clock_info`), documented by Apple as not
advancing in sleep: upstream, not measured here. Both fixes the issue offered
are taken.

- **A sleep assertion, on macOS only**: `caffeinate -i -w PID` on
  `cycle.py`'s own process, from just before the first trial to the summary,
  released at the end and ended by `-w` with the process however it ends.
  `caffeinate` is found on `PATH`. The summary's `sleep_assertion` says
  whether one was held, by what command, and why not. One not held is a
  warning in the summary, not a refusal, because the check below is what
  makes a sleep visible and it does not depend on the assertion. `-i`
  prevents idle sleep only: a sleep the operator asks for or a closed lid on
  battery still happens, and is then caught by the check. On other systems no
  assertion is taken (`systemd-inhibit` was not added; no Linux bench host is
  in use).
- **A jump check, on every system**: the wall clock, `time.time()`, against
  `time.monotonic()`, from a reset at each trial's start and each settling
  time's. The wall clock was chosen over `CLOCK_MONOTONIC` or
  `mach_continuous_time()` because it certainly counts sleep on both systems;
  its cost is that a wall clock set by hand or stepped by NTP also parts the
  two, which ends the trial in the same way, a failure that is safe and says
  what it may be. The bound, `HOST_SLEPT_S`, is 5 s, a candidate: below the
  shortest sleep in `host-sleep.txt`, 7 s, and above what an NTP slew of at most
  500 ppm (its documented limit, upstream) would part the clocks by over an
  hour's trial, 1.8 s. It is checked after the start command, before a host-timed
  pulse, before every poll, after the copy and after the settling time.
- **A parting ends the trial**, outcome `host_slept`, with the phase it was
  seen in and `host_slept_s`; the run stops, as at any other failure. The
  record is not copied, because the time limit itself is void; it stays on the
  board under its name. Marking the host-side figures and carrying on was the
  other choice the issue named; it was not taken because the trial's limit,
  the pulse's timing and the board's state at the next start all rest on the
  same clock. A sleep in a settling time stops the run with no trial record
  (`host_slept.phase` `settle`): the trial before it keeps its pass.
- **A pulse whose time is reached after a sleep is not sent**, whatever
  `late_s` says, and its trial ends `host_slept` at phase `pulse`.

Not changed: the board-side records and every figure in them, and the time
limit's own clock, which is still `time.monotonic()`. Tested against the fake
command runner and the fake clock; the assertion was taken and released on
the bench host once by hand. No sleep of a host has been through it and no
run on the board.

## D56 — the append-only documents merge by union, and a check guards the numbers (2026-11-29)

Issue #106. Parallel PRs each add an entry at the end of `CHANGELOG.md`,
`docs/VALIDATION.md`, `docs/IMPLEMENTATION_PLAN.md` and this file, and every
rebase onto a mainline that had taken another's met a conflict at the same
place, resolved by hand each time. The next D-, REQ- or AC- number was then
found by reading the file and, when a sibling had taken it first, changed by
hand, with the risk of missing a citation of the old number in `SPEC.md`,
`CLAUDE.md` or the PR's text. The counts are the issue's, from an audit of
clone transcripts, not measured here.

- **`merge=union` for the four documents**, in `.gitattributes`. Two entries
  appended at one place are both kept, ours first, with no conflict. Tried
  in a scratch repository on 2026-11-29: a rebase of a branch that appended
  `## D2` onto one that appended another `## D2` finished with both and no
  conflict, and the blank line between the two blocks was lost. Its costs:
  two branches that change the same existing line both keep their version,
  silently; and two numbers alike merge silently. `SPEC.md` is not merged
  this way, because its requirements are edited in place. GitHub's own
  conflict check does not read the attribute, so a PR may still show as
  conflicting there; a local `git rebase` resolves it.
- **`tools/check_ids.py`**, run by `make -C tools test` and so by the `ci`
  job, is what makes the union safe for numbered entries. It fails on a
  number defined twice, a number missing from 1..N, a decision heading out
  of order (requirements and acceptance criteria are grouped by topic and
  are not), and a citation in a tracked `.md` or `.py` file of a number not
  defined. It follows the bench practice of D26: one JSON verdict, a
  structured refusal, and a self-test that plants each fault, a union merge
  of two `## D<n>` headings included, before the real tree is trusted. A D
  citation is `D` and one to three digits standing alone, so a pin name such
  as `D4` is read as one and never dangles, being below the highest decision;
  a part number such as `D26001` is not.
- **`check_ids.py --next D|REQ|AC`** prints the highest number held in the
  working tree, `origin/mainline` and each open PR's head, plus one. It
  refuses rather than answer when `gh` or the fetch fails. It names a free
  number, not a reserved one: two sessions asking before either opens a PR
  get the same answer, and the check fails on whichever merges second.
- **Not done here**: the same for benchseed, which has its own decisions
  file; that is a change to the template, made there.

## D57 — the validation record names the commit that passed, not the number of tests (2026-11-29)

Issue #109. Entries in `docs/VALIDATION.md` stated the UNO Q suite's total
("PASS, N tests"), and the total changed on every rebase that brought a
sibling's tests in. Sessions wrote placeholders and filled them in by hand,
or edited the number after each rebase, and each edit cost a review and a CI
cycle. The counts are the issue's, from an audit of clone transcripts, not
measured here.

- **From the section headed `## Test counts in this record (issue #109)`
  on**, an entry records the suite as PASS on a named commit, or as the pull
  request's `ci` checks, and states no total. A count of new or changed tests
  is still written: a rebase does not change it. The entries above keep the
  counts they had, as the append-only record they are.
- **`tools/testcount.py --check`**, run by `make -C tools test` and so by
  `make gate` and the `ci` job, fails on a number of tests stated after that
  heading. A regular expression over prose: a number spelled out passes it,
  and so would a total written as "749 new tests". It keeps the habit from
  returning by accident; it does not prove a line true.
- **`make testcount`** prints the total and the per-file counts for the
  tree, as one JSON line, when one is wanted, by the same discovery as the
  gate's `unittest discover`. A file that does not import is a refusal, not a
  count.
- **Not chosen**: having CI compare a count in the prose with the tree's.
  The prose would still have to be edited after each rebase, which is the
  cost the issue is about; the check would only make the edit mandatory.

## D58 — D5's mutation checks run through `tools/mutate.py`, in a copy of the tree (2026-11-29)

Issue #107. Sessions showed a new test could fail (D5) with mutation scripts
written for the occasion and not kept, and several mutated the working tree
and put it back from a backup; one left a mutation in `analyze.py`, one a
half-restored file, and one crashed on its own stale list. The counts are the
issue's, from an audit of clone transcripts, not measured here.

- **`tools/mutate.py --spec FILE`** takes a JSON list of
  `{file, old, new, label}`. Before anything is copied or run, each `old`
  must occur exactly once in its file, which must not be under a directory
  the copy leaves out, and each label be unique; then the
  command must pass on an unmutated copy. A mutation is killed when the
  command exits non-zero or does not end inside `--timeout-s` (600 s, a
  hang being a failure the test caught; the command's whole process group
  is killed, so a child of `make` or a shell cannot keep it running);
  survived when it exits 0.
- **The working tree is never written.** The tree is copied to a temporary
  directory without `.git`, `clones/`, `node_modules/`, `logs/`, `.claude/`
  and any `__pycache__/`, each mutation is applied to the copy and undone
  there, and the copy is removed at the end, on a failure too. The command
  runs with `PYTHONDONTWRITEBYTECODE`: bytecode cached by one run can hide
  a mutation of the same length made in the same second. A command that
  needs git does not work in the copy.
- **Output**: one JSON line per mutation, then a summary with a `record`
  sentence naming the command as it ran (the interpreter's path in place
  of `python3`), the kill count and the survivors, to be put
  into `docs/VALIDATION.md` with what each survivor means (an equivalent
  mutant, or a missing test). Exit 0 when all are killed, 1 when one
  survives, 2 with one refusal; a copy that cannot be made, written or
  removed is the refusal `copy-failed`.
- **`--selftest`** runs in `make -C tools test`: a planted scratch tree, a
  killed, a survived, a same-length and a hung mutation, the refusals, and a
  test inside the scratch tree that fails if the source tree is written to
  while the command runs or if bytecode is written.
- **Not chosen**: keeping spec files in the repository. A spec names lines of
  code as they were at one commit and goes stale with the next change; the
  `record` sentence and the labels are what the validation record keeps.
  Parallel runs, and mutations generated automatically, are left out: a
  hand-written mutation says which rule it breaks.

## D59 — the INA228 runs on its wide shunt range, and the recorder may be a Pico W (2026-12-02)

Issues #119 and #118, code halves in one change. Nothing here has run on a
board or with a sensor.

- **Wide range (#119).** The operator decided on 2026-12-01 (comment on #119,
  option 2): `ADCRANGE = 0`, `CONFIG = 0x0000`, ±163.84 mV full scale, 312.5 nV
  per shunt LSB (datasheet values, candidates until #7 measures). The bench
  module is marked `R015`, read by the operator: 15 mΩ nominal. At that value
  full scale is about 10.9 A and one LSB about 20.8 µA, which keeps the 3 A
  headroom #7 asks for. The narrow range (0x0010, 78.125 nV, ±40.96 mV) would
  clip above 2.73 A at 15 mΩ. The supply still gets a current limit of 3 A or
  below, now to protect the board and not the sensor's range.
- **`SHUNT_OHM = 0.015` is a marking, not a measurement.** It is labelled so in
  `main.py` and `PROCEDURE.md`; #7 replaces it with the measured value.
- **The start record says what its codes mean.** It carries `shunt_lsb_v` (the
  range's LSB) and, for the Pico W, `board` and `micropython`, from
  `os.uname().machine` and `.version`, so a trace names its recorder and range
  and cannot be misattributed. The no-sensor start carries the board too.
- **Over-range codes are flagged, not passed.** The recorder already set
  `saturated` for `|raw_s| >= 524000`; that was untested and its threshold
  unnamed. It is now the constant `SHUNT_OVER`, tested at both signs and at the
  edges of its margin. The check is on the code, so it holds on either range.
  The analyzer already refuses energy over a saturated sample; its verdict now
  also reports `saturated_samples`, so the refusal says why.
- **Pico W substitution (#118).** The bench has a Pico W (RP2040), not a Pico 2.
  `PROCEDURE.md` section 4 allows either, with MicroPython's `RPI_PICO_W` UF2
  for the Pico W. The physical pins are unchanged. `firmware/pico2/` is not
  renamed and past records say "Pico 2" and are not edited; new entries say
  "Pico W (RP2040)".
- **Imported files changed under these issues**: `PROCEDURE.md` (section 4, the
  parts list and the 10 mΩ mentions) and `hardware/connections.csv` (the board's
  name, the shunt note). `hardware/wiring.svg` still says "Pico 2" and "10 mΩ" in its
  labels; it is left as received for now.
- **Left open**: that an RP2040 holds the 10 ms period (#8); the shunt's
  measured resistance (#7); the sensor's behaviour on the wide range, including
  its offset at low current, which the lab has not measured.


## D60 — the recorder picks its pins and I²C bus from its board's identity, and runs on a Feather RP2040 (2026-12-02)

Issue #125, code half. The bench half (flash, wire, read the strings) stays open
on the issue. Nothing here has run on a board.

- **A table, not an edit.** `main.py`'s `BOARD_PINS` maps `os.uname().machine`
  to a pin map. The Pico, Pico 2 and Pico W keep `I2C(0)` on GP4/GP5, arm GP14,
  external wake GP15, heartbeat/wake/boot GP16/GP17/GP18. The Adafruit Feather
  RP2040 gets `I2C(1)` on GP2/GP3 (its STEMMA QT connector), arm GP6, external
  wake GP7, heartbeat/wake/boot GP8/GP9/GP10 (labels D4, D5, D6, D9, D10).
  These are from Adafruit's pinout and MicroPython's pin names, not checked
  against the board.
- **An unknown board is refused, never given another's pins.** Before any pin
  is claimed and before any record, the script raises `RuntimeError` whose text
  is one JSON object: `refused` `unknown_board`, `board`, `known`. Driving a
  Pico's pins on a Feather would drive unrelated pads, so there is no default.
- **The start record names the pin map**: `pin_map` (`pico` or
  `feather-rp2040`), `pins` and `i2c`, in both modes. `SPEC.md`'s contract for
  `start` gains them.
- **Identity strings, candidates.** MicroPython's rp2 port sets the machine
  string to `MICROPY_HW_BOARD_NAME " with " MICROPY_HW_MCU_NAME`
  (`py/mpconfig.h`, `MICROPY_BANNER_MACHINE`), read from its master source on
  2026-12-02: `Raspberry Pi Pico with RP2040`, `Raspberry Pi Pico2 with
  RP2350` (no space before the 2), `Raspberry Pi Pico W with RP2040`,
  `Adafruit Feather RP2040 with RP2040`. They are **candidates until each is
  read on its board**, and a released build may differ from master. A Pico 2 W
  build (`Raspberry Pi Pico2 W`) is not in the table, so it is refused until
  someone adds it. If the Feather's string differs on the bench, the recorder
  refuses to start and the fix is one table key.
- **Imported files changed under #125**: `PROCEDURE.md` (the parts row, section
  4's heading and the Feather paragraph, the reference list) and
  `hardware/connections.csv` (the Feather's rows appended beside the Pico's,
  with header labels because the Feather has no Pico-style physical pin
  numbers). `hardware/wiring.svg` is left as received.
- **Left open**: the strings and pins on the board; that the INA228 module
  answers on the STEMMA QT bus (#8's identity check); whether the RP2040 holds
  the period (#8). `firmware/pico2/` is not renamed.

## D61 — the repository is public (#124) (2026-12-02)

- **Fact.** `gh repo view --json visibility` reported `PUBLIC` on 2026-12-02,
  the date it was first observed public. `CLAUDE.md` had said "Private" since
  inception; both lines now say "Public".
- **The change was made outside the repository.** Nothing in the history
  records when or why visibility changed. The operator supplies the date and
  the reason; until then neither is stated here.
- **Consequence.** Everything committed, and all issue and pull-request text, is
  public. The audit of the full history and of that text is in
  `docs/VALIDATION.md` (#124); what it found is the operator's decision. This
  entry rewrites nothing and changes no visibility.

## D62 — private again, and the history rewritten before it is public again (#124) (2026-12-02)

- **Decision (operator, 2026-12-02).** The repository is made private, its
  history is rewritten, and the rewritten history is what is made public.
  This replaces D61's "Public" lines in `CLAUDE.md`; D61 stays as the record
  of what was observed.
- **What the rewrite removed, from every commit of `mainline`.** The four MAC
  addresses of real ESP32 boards that #124's audit found (in `docs/DECISIONS.md`
  and in benchseed's removed `boards/` files), each replaced by
  `XX:XX:XX:XX:XX:XX` with its own separator; the macOS home directory that
  `cycle.py` and a flasher wrote into seven trial records, replaced by `~`; and
  the operator's e-mail address as commit author, mapped to the GitHub
  `noreply` address. The made-up values in `tools/scan_trials.py`'s self-test
  are kept. The trial records so changed are no longer byte for byte what the
  bench wrote, in that one path prefix only; `scan_trials.py`'s `ACCEPTED`
  list, which listed them, is empty.
- **Only `mainline` is carried.** Every pull request was squash-merged, so its
  branch commits are not in `mainline`; they are not in the rewritten history.
  Commit hashes changed: the three of `mainline` that `docs/VALIDATION.md` cites
  are rewritten to their new values, and the two branch commits it cites are
  marked as not carried.
- **Why a new repository, not a force-push.** GitHub keeps every pull
  request's commits under `refs/pull/*`, which a push cannot remove, so the old
  commits would stay readable from each pull request page. The rewritten history
  goes to a new repository; the original stays private.
- **Not changed.** The board account's password (#124's third item) is a
  separate decision.

## D63 — public, with the rewritten history; the board password changed (#128) (2026-12-02)

- **Decision (operator, 2026-12-02).** `jasoneplumb/edge-efficiency-lab`,
  which holds the history rewritten under D62, is public.
  `jasoneplumb/edge-efficiency-lab-archive`, the original with its pull
  requests and the commits from before the rewrite, stays private.
  `CLAUDE.md` says public again.
- **Issue and pull-request numbers.** All 66 issues were transferred from the
  archive with their numbers. Each pull request's number is held by a closed
  issue titled `PR #N (archived): ...`, so every `#N` in these documents points
  where it did. Commit hashes quoted in issue comments from before the rewrite
  do not resolve here.
- **The board password (#124's third item): changed.** The shipped account
  had no password (`passwd -S`: `NP`, #15); the lab set it to the user name,
  the value community guides give as the default, and issue #15 states it.
  Publishing added little to that; the risk is a guessable root password on a
  board that takes SSH over Wi-Fi and holds the Wi-Fi password in its saved
  profile, and D49 refuses it, which blocked `concmd.py` (#83). On 2026-12-02
  the operator decided to change it to 32 random letters and digits. The
  password is kept in the bench host's login Keychain (service `unoq-sudo`)
  and reaches the lab's tools only through `UNOQ_SUDO`:
  `export UNOQ_SUDO=$(security find-generic-password -s unoq-sudo -w)`. It is
  in no file of this repository, record or issue. A reflash wipes it; set it
  again from the Keychain. The value stated in issue text no longer works.
  This settles D62's "Not changed" item and #76's prerequisite of a password
  that is not the user name.

## D64 — the console's rate and log level are set on the board, not in the tools (#130, #131) (2026-12-03)

- **Decision (operator, 2026-12-03).** The two console faults that #83's first
  bench run met are settled by recorded changes to the lab's unit, not by
  `console.py` or `concmd.py` working around them.
- **The changes.** `/etc/systemd/system/serial-getty@ttyMSM0.service.d/eel-115200.conf`
  runs the serial getty at `115200` alone instead of
  `--keep-baud 115200,57600,38400,9600`, so a break cannot move it to another
  rate (#130); `/etc/sysctl.d/90-eel-console-quiet.conf` sets
  `kernel.printk = 3 4 1 7`, so kernel messages at `err` and below, which
  include the login-time `q6asm-dai` lines, stay off the console (#131). Both
  files are kept byte for byte in
  `targets/uno-q/trials/console-fixes-130-131-2026-12-03T0506Z/`, each naming
  its undo.
- **Consequences.** The tools still assume a console at 115200 that prints only
  what the getty and the shell print; on another unit, or after a reflash,
  which removes both files, they must be installed again. Kernel messages
  below `crit` are read with `dmesg`, not on the console. A break still arms
  Magic SysRq (#133), which this decision does not change.

## D65 — Magic SysRq off on the lab's unit (#133) (2026-12-03)

- **Decision (operator, 2026-12-03).** `kernel.sysrq = 0` on the lab's unit,
  by `/etc/sysctl.d/91-eel-sysrq-off.conf`, a recorded change to the board as
  D64's are. Debian's default, `0x01b6` (438), let a serial break followed by
  `b` reboot the board, `o` power it off, and a digit change the console log
  level that D64 sets.
- **Why not keep SysRq reboot as #14's recovery control.** It needs a running
  kernel that services the console's UART, so it would not reach the hung
  kernel or failed resume #14 is about (a reading of how SysRq works, not
  shown on this board). The BugHopper's `power-cycle` (CBUS2) does not depend
  on the kernel; whether it is #14's control stays open. 438 allowed none of
  SysRq's diagnostic dumps, so nothing of that is lost.
- **What remains.** Root can still trigger any SysRq action through
  `/proc/sysrq-trigger`, which `kernel.sysrq` does not gate. A break on the
  console now leaves the next character to the getty or shell as typed input.
  A reflash removes the file, as it removes D64's.

## D66 — the recorder sends raw codes; the host computes volts, amperes and watts (#8) (2026-12-03)

- **Decision (operator, 2026-12-03).** A `sample` record carries the INA228's
  codes (`raw_s`, `raw_b`) and its counters, and no `v`, `i` or `p`. The
  `start` record adds `bus_lsb_v`, so that every constant the conversion needs
  is in the trace. `host/analyze.py` computes the values for each sample with
  the constants of the last `start` record before it in file order, and refuses
  a sample in the window that has none (`sample-constants-missing`).
- **Why.** On the Feather RP2040, which has no floating-point unit, turning one
  float into text took about 2.2 ms; the three in each sample took most of the
  10 ms period, and the recorder kept about 59 % of its samples (#8). Formatting
  the record by hand instead of `json.dumps` alone did not help (5.78 ms against
  5.74 ms): the floats were the cost. A sample of integers only, formatted by
  hand, took 0.29 ms to build. The sample record is formatted by hand as well,
  about 0.9 ms less than `json.dumps` for the same fields.
- **Old traces.** A sample that carries `p` is used as it is, so the traces
  from before this decision analyze as they did. The verdict's `sample_values`
  says which kind a window used.
- **Not decided here.** The bus LSB, 195.3125 µV, is the datasheet's and a
  candidate, as the shunt LSB is. The recorder's inputs must not float for the
  period to hold (#137).

## D67 — the recorder samples every 10 ms with 1052 µs conversions (#8) (2026-12-03)

- **Decision (operator, 2026-12-03).** `main.py` keeps `PERIOD_US = 10000` and
  the INA228's bus and shunt conversions at 1052 µs each, no averaging: the
  settings it had, now chosen on evidence.
- **Why.** On the Feather RP2040 after D66, with its inputs quiet, the 10 ms
  period held (6001 of 6001 samples in 60 s). Free-running at these
  conversion times the loop took a median 8.17 ms (122 Hz), so 10 ms has
  margin. The fastest the board reached was about 155 Hz at 150 µs, set by the
  loop and not the sensor, and shorter conversions only raised the shunt
  code's spread (6.2 LSB at 1052 µs to 28.4 LSB at 50 µs, no load, candidates).
- **Not decided here.** Averaging, and whether a load or the wired inputs change
  the margin (#7, #31). The occasional conversion timeout is #141.

## D68 — the recorder's inputs use the board's internal pull-downs as well (#137) (2026-12-03)

- **Decision (operator, 2026-12-03).** `main.py` configures heartbeat, wake and
  boot with `Pin.PULL_DOWN`, in addition to the external 100 kΩ pull-downs of
  `hardware/connections.csv`.
- **Why.** With nothing on them the inputs floated and became thousands of
  `event` records, each a `json.dumps` and a print; on the Feather that cost
  the 10 ms period (4830 of 6001 samples with them floating against 6001 with
  them pulled down) and the trace's legibility.
- **With the circuit.** Each input is driven through 4.7 kΩ and has 100 kΩ to
  ground. The RP2040's internal pull-down, about 50 kΩ by its datasheet (a
  candidate), makes about 33 kΩ to ground in parallel, so a 3.3 V signal
  reaches the pin at about 2.9 V, above the 2.0 V input-high threshold
  (datasheet, a candidate). Not measured with the circuit built.
- **The Pico 2.** On an RP2350, erratum E9 may let an undriven pin with only
  the internal pull-down sit at an intermediate level (a candidate from the
  erratum, not shown on a board; no Pico 2 is on the bench).

## D69 — every suspend trial reads the sleep counters, judges none of them, and loads nothing unasked (#153) (2026-12-08)

- **Decision.** `target/trial.py` reads the RPM's sleep records, the cpuidle
  counters and the power domains' summary around every suspend, with no option
  to turn it off. The readings are in the record and their rise in the verdict;
  none is a check. `modprobe qcom_stats` is run only with `--load-qcom-stats`,
  and the module is left loaded: unlike the sleep selection and the UART's
  wakeup attribute, it changes nothing about how the board suspends as far as
  its source shows (a candidate).
- **Why.** The reads write nothing, and a power figure taken later has to say
  which sleep state it describes. What a suspend on this board should raise is
  not known, so a pass or fail on it would be invented. A trial asked to load
  the module and unable to stops before the suspend, as for any other thing
  asked for (REQ-012).
- **Not decided here.** Reading them around an `awake` interval, as a control.

## D70 — an uncalibrated figure is marked and carries a datasheet worst case (#154) (2026-12-08)

- **Decision.** The analyzer marks a window `uncalibrated` unless every sample in
  it is under a `start` record that both names a calibration record
  (`calibration`, new, `None` in the committed recorder) and has a current scale
  (shunt resistance or gain) other than the nominal one. For nominal constants it
  gives a worst-case sum of five maximum values; for any other constants, and for
  a calibrated window, it gives no bound and says why (SPEC REQ-035).
- **Why not tell from the numbers.** An edited `GAIN` or a typed-in shunt value
  would drop the marking with nothing calibrated behind it. A name alone does not
  drop it either: a name over the nominal scale is a mistake. A zero offset does
  not mark a named calibration, because zero can be what was measured.
- **Why no bound for other constants.** The 0.1 % tolerance is the nominal
  shunt's, and the datasheet's offset and gain errors are what a correction of
  unknown quality is meant to remove. Neither says anything about the result.
- **Why a linear sum of maxima.** It is a worst case of the terms listed and
  needs no assumption about how they are distributed or correlated. Typical
  values are recorded in `docs/VALIDATION.md` and not summed.
- **Not decided here.** Whether a figure bounded this way meets AC-002: that is
  the operator's. The uncertainty a calibration sets (#7), and what a calibrated
  verdict reports as its bound, are open.
## D71 — a conversion found ready late is a sample, and the recorder collects its garbage every 100 slots (#155) (2026-12-08)

- **Decision.** Past its 6000 µs deadline `main.py` looks at the
  conversion-ready flag once more. Found ready, the slot is a sample marked
  `late_us`. The analyzer counts such samples as `late_samples`, and they do
  not void `valid_energy`. With its sensor the recorder runs `gc.collect()`
  every 100 slots, after a slot's work and before the next trigger.
- **Why it voids nothing.** The codes are those of the conversion triggered at
  `conversion_start_us`: a single shot's registers hold until the next trigger
  (datasheet, a candidate). Only the sample's `t_us` is later, as it already
  is for a sample whose stall fell after a poll found it ready, and the
  analyzer's rules for sequence and spacing still apply to it.
- **Why not before each trigger, as #155 asked.** In the committed #141 trace
  a stall is about 5.7 ms and a slot has about 1 ms to spare. A collection of
  that length in every slot would not fit the 10 ms period. What a collection
  with little garbage costs on the board is not measured. Every 100 slots,
  against stalls about every 235 to 281, one that overruns delays one trigger
  a second and misses no slot unless it overruns by a whole period.
- **Not decided here.** That the stall is a collection: the traces fit it and
  no run on the board has shown it. Whether `GC_EVERY` can be 1, which waits
  on `dur_us` from the board.

## D72 — the refusal of `deep` is closed as not fixable here, and a trial's verdict names it (#28) (2026-12-16)

- **Decision.** #28 is closed without `deep` having been entered. `target/trial.py`
  puts the object `target/suspend.py` refused with into its verdict as
  `suspend_refusal`, `host/cycle.py` reports it as a failed trial's `detail`,
  and `PROCEDURE.md` says that a listed `deep` may still be refused.
- **Why closed.** What the issue asked for has been done: the refusal repeated,
  the console read with consoles kept on, and newer images tried (#74). Every
  image whose files were compared carries the same secure firmware
  (`docs/VALIDATION.md`), and nothing in this repository builds or changes it.
  That the firmware refuses the call is likely and not shown.
- **Why the board's default selection is left as `deep`.** Selecting `s2idle`
  at boot (`mem_sleep_default=s2idle` on the kernel command line, or a write at
  boot; neither tried) is a change to the unit, and the lab's scripts name the
  state themselves. `host/bench.py postflight` expects the default as found.
- **Not decided here.** Whether `deep` stays in scope, which is the operator's
  (`SPEC.md`, #157). Still open and not run: the firmware's reply to the
  system-suspend call, the live device tree's effect on s2idle's depth, and a
  trial on a later kernel (#157, #74).
