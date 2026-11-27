# Replay format (EOBREPLAY 1) and hash sidecar (EOBHASHES 1)

A **replay** records the input of one run of a game, stamped with virtual time. Played back against a target (the
original program in the oracle harness now; the rebuilt programs from Phase 2 on), it must produce the same
**hash sidecar**: the frame hashes, the OPL register-write hashes and the named checkpoints. This file is the
normative description; the reference implementation is `tools/oracle/replay.py`. Plan: [`91-phase0.md`](91-phase0.md)
WP7.

Replays are UTF-8 text, one statement per line, so they diff well and can be written by hand. `#` starts a comment
(outside double quotes). A replay contains no game data; it lives in `tests/replays/`, its expected sidecar in
`tests/golden/<name>.hashes`. Most replays are generated: `tools/oracle/autoplay.py` plays a scripted scenario
(`tools/oracle/scenarios/<name>.py`) in the harness and writes the replay it played (`94` §6).

## 1. Example

```
EOBREPLAY 1
# EOB1 1.7: answer START's questions, skip the intro, start a new party
game   eob1-1.7-cd
run    START.EXE
config driver=MCGA sound=adlib mouse=yes
clock  1992-01-01T12:00:00
cpu    ips=4000000
pit0   divisor-at-start=65536
start  tick=0
@20    type "4"
@40    type "1"
@60    type "y"
@200   press esc
@1900  mark menu
@2000  click 130 178
end    @28300
```

## 2. Header

| Statement | Meaning |
|---|---|
| `EOBREPLAY 1` | first line, format and version |
| `game <variant>` | variant id from `tests/golden/versions.tsv` (e.g. `eob1-1.7-cd`, `eob2-1.1-gog-en`). The runner finds the user's installation for the game (`eob1`, `eob2` in `tests/local.cfg`) and materialises this exact variant with `tools/gamedir.py` |
| `run <program> [args]` | program started at power-on, with its command tail. Default `START.EXE` |
| `exe <sha1>` | optional, repeatable: the SHA-1 of every program file allowed to run (EXEC and load-overlay are refused for others). Absent: any file of the identified variant |
| `seed <file> <hex>` | optional, repeatable: a file written into the writable overlay before power-on, for what the game's setup program would have produced (EOB2's `EOSPREFS.DAT`) |
| `seed <file> sha1=<sha1>` | the same for a file the user's installation keeps beside the game, found there by name and SHA-1 (`oracle.install_file`): the GOG release's DOSBox save folder `__support/save` holds EOB2's `LEVELS.TMP` (saving needs it) and the sample save `EOBDATA0.SAV`. The replay names the file by hash and never carries game data |
| `seed <dir>/<file> sha1=<sha1> patch=<off>:<hex>[,<off>:<hex>…]` | the same, in a folder of the game's directory (`/` in the replay, since words are split as by a POSIX shell; looked up in the installation by its base name), with bytes written over it at hex offsets: a save prepared from one the installation has (`eob3-ending`: GOG's EOB3 Quick Start Party moved to the last level) |
| `config k=v ...` | the game's own setup choices. Informational, except `mouse=no`, which removes the mouse driver (INT 33h returns without effect) |
| `clock <YYYY-MM-DDThh:mm:ss>` | DOS date and time at power-on; the BIOS tick count starts from it |
| `cpu ips=<n>` | virtual instructions per second: the definition of time (§3) |
| `pit0 divisor-at-start=<n>` | PIT channel-0 divisor at power-on (65536 = 18.2 Hz) |
| `start tick=0` | the only start point defined in version 1 (power-on) |
| `end @<tick>` | the run stops when this tick is reached |

## 3. Time

* **Virtual time is the instruction count.** One second is `ips` executed instructions (an `INT` counts as one); the
  host clock is never read.
* A **tick** is one period of PIT channel 0 since power-on. Its length follows the divisor the program programs: 18.2
  Hz at first; EOB1 and EOB2 then set 1365 (about 874 Hz) with AdLib or 4096 (about 291 Hz) with the PC speaker, and
  EOB1 without sound stays at 18.2 Hz (`93` §3.2). Each tick raises IRQ0. Event times (`@<tick>`) and hash records are
  in ticks.
* Vertical retrace happens at 70 Hz of virtual time; port 3DAh bit 3 is set for a short window after each one.
* Input for a tick is delivered at the start of that tick, before its IRQ0: keys go into the keyboard controller
  (IRQ1, port 60h), mouse events into the INT 33h driver (and its user callback, entered at the next point where
  interrupts are enabled).
* The harness skips idle time (a program polling a port that cannot change before the next event, or waiting in
  INT 16h/21h for input), which changes nothing observable: the skipped instructions are counted as executed.

## 4. Events

`@<tick> <event> <arguments>`; events with the same tick happen in file order.

| Event | Meaning |
|---|---|
| `key down <codes>` / `key up <codes>` | scan-code set 1, hex, or a name (`esc`, `enter`, `space`, `tab`, `bksp`, `lshift`, `rshift`, `ctrl`, `alt`, `up`, `down`, `left`, `right` (keypad codes, no E0), `f1`–`f10`, `home`, `end`, `pgup`, `pgdn`, `ins`, `del`, `kp5`). `E0 50` is an extended key (the cursor-pad Down). `up` sends the break codes (code + 80h; the E0 prefix is kept) |
| `press <code> [hold]` | `key down`, then `key up` after `hold` ticks (default 2). An `E0` prefix takes the next code with it: `press E0 50 20` |
| `type "<text>"` | US layout; one key every 4 ticks, held 2 ticks; capitals and shifted symbols wrap the key in left Shift. `\n` is Enter |
| `mouse <x> <y> [L\|R\|LR\|-]` | absolute position in mode-13h pixels (0–319, 0–199) and the buttons held. The driver reports x doubled (0–638), like a real driver in mode 13h |
| `click <x> <y> [L\|R] [gap]` | move there with no button, press after `gap` ticks (default 10), release after another `gap` |
| `mark <name>` | named checkpoint: the current frame hash is recorded (§5) |

Long waits matter: the games swallow keys pressed during a fade or a skippable delay (EOB2's main menu, for one,
takes input only after the wait that follows its fade-in). When a replay seems to ignore a key, look at the frames
around it first.

## 5. Hash sidecar

Written by `oracle.py run` as `<name>.hashes`, compared byte for byte by `tests/run.py`:

```
EOBHASHES 1
replay <sha1 of the replay file's text>
@0 frame 5b0f59e1212a4e1eb417d901bf75816bad783807
@164 opl 0b4c...
@1900 mark menu 9a1b...
end @28300 insns=144957973
```

* `frame <sha1>`: at every virtual vertical retrace the screen is hashed; a record is written when the hash changed.
  Mode 13h: SHA-1 over the 64,000-byte index buffer followed by the 768-byte DAC (6-bit values). Text mode: SHA-1
  over `T` plus the 4,000 bytes at B800:0000. The other graphics drivers' modes hash a letter and video memory as
  the CPU wrote it: `C` + 16 KB at B800:0000 (CGA, modes 4/5), `J` + 32 KB at B800:0000 (Tandy, mode 9), `E` + 64 KB
  at A000:0000 (EGA 320x200, mode 0Dh) and `H` + 64 KB at A000:0000 (EGA 640x200, mode 0Eh, EOB2's "256K EGA").
  The EGA planes and the Tandy palette register (port 3DEh) are not emulated, so these hashes pin down what the
  program wrote, not what a screen would show; the harness's PNG frames of them are rough previews.
* `opl <sha1>`: for each tick with OPL register writes, the (register, value) pairs of that tick are appended to one
  running SHA-1 of the whole run, and its digest is written. Equal digests at a tick mean equal music up to there.
* `mark <name> <frame sha1>`: the frame hash when the mark was reached (taken at that moment, not at the next
  retrace).
* `end @<tick> insns=<n>`: the tick and the instruction count where the run stopped.

The sidecar holds hashes only and is committed. Frames as PNG (`--frames`) and logs are written next to it under
`build/`, never committed.

## 6. Comparing with DOSBox-X

DOSBox-X cannot replay tick-stamped input, so the cross-check (exit criterion E3) compares content, not timing:
`tools/oracle/dosbox_ref.py` runs the game with typed keys and reduces the AVI capture to its distinct frames;
`tools/oracle/compare_frames.py` converts the harness frames to RGB the way the DAC does (`v << 2 | v >> 4`) and
requires every stable frame (shown at least 0.2 s) of either run to appear in the other, in order. Frames taken while
the game is still drawing depend on timing and are only counted for information.
