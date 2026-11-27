# HLE specification: the machine the oracle harness provides

The oracle harness (`tools/oracle/`) runs the original 16-bit programs unmodified on a Unicorn 8086 core. Everything
around the CPU (DOS, BIOS, mouse driver, the hardware the games touch) is **high-level emulation (HLE)**: it is
written from what the games use (`docs/data/dosapi_*.tsv`, [`20`](20-eob1-eob2-westwood-engine.md) §9) rather than
from a full PC. This file specifies that machine so it can be re-implemented (the C interpreter planned for Phase 1/2
shares it with `src/platform/`) and so a divergence can be traced to a rule. Plan: [`91-phase0.md`](91-phase0.md) WP8.
Section numbers are cited from the code.

## 1. Memory and CPU

* 1 MB real-mode address space, 640 KB conventional memory (top of memory A000h). No EMS, no XMS, no UMBs, no HMA:
  INT 67h is not installed and INT 2Fh 4300h reports no XMS driver, so the overlay managers take their
  conventional-memory paths.
* Interrupt vector table at 0000h. Every vector that has an HLE handler points at a stub in the BIOS segment F000h
  (`F000:0100 + 4n`: `NOP; IRET`). Executing the stub's first byte enters the Python handler; the IRET returns to the
  caller. A program that installs its own handler and chains to the old vector reaches the stub the same way.
* BIOS data area (0040h) filled like a VGA machine with 640 KB: equipment word, memory size, video mode and columns,
  cursor, keyboard buffer pointers, tick count (from the replay clock).
* Programs are loaded at PSP 0800h (environment block in the first MCB at 0700h). Memory is a real MCB chain.
* The CPU is Unicorn's x86 core in 16-bit mode. Only 8086 instructions occur in the games.
* Host writes to memory (file reads into code areas, overlay loads) invalidate Unicorn's translated code for that
  range, so self-modifying and overlaid code runs the current bytes.

## 2. Time and interrupts

* **Virtual time** is the count of executed instructions; `cpu ips` (4,000,000 by default) converts it to seconds.
* The machine runs in slices that end at the next event: the next PIT channel-0 period (IRQ0), the next vertical
  retrace (70 Hz) or the end of the retrace window, or at most 2,048 instructions.
* **Tick**: one PIT channel-0 period since power-on (§3.2). Replay events are injected at the start of their tick.
* At each slice boundary: elapsed PIT periods raise IRQ0; a due vertical retrace runs the frame sampler; a waiting
  scan code raises IRQ1; if IF is set, the highest-priority unmasked pending IRQ is delivered through the vector
  `base + n` (the vector the game installed, or the BIOS stub). With no IRQ pending, a queued mouse callback is entered
  (§4.6).
* **Idle skip.** When a program polls a port that cannot change before the next event (3DAh, 3BAh, 40h–42h, 60h, 64h)
  eight times with the same result, or blocks in INT 16h / INT 21h waiting for input, the harness jumps the instruction
  counter to the end of the slice. The skipped instructions count as executed, so virtual time and every hash are the
  same as without the skip; only the host does less work.
* The BIOS INT 8 handler is real 8086 code at `F000:0610` (increments the tick count at 0040:006C, calls INT 1Ch,
  sends EOI). INT 1Ch has no handler unless a game installs one; the report counts those calls as `int1C/00` under
  "unhandled", which is expected.

## 3. Hardware

### 3.1 PIC (ports 20h/21h)

One 8259: initialisation words accepted and logged, mask register (default B8h), IRR/ISR, specific and non-specific
EOI. Vector base 08h.

### 3.2 PIT (ports 40h–43h)

Three channels with mode, access mode (LSB, MSB, both) and latch commands. Channel 0 drives IRQ0; a new divisor takes
effect at the end of the current period. Counter reads return the value derived from virtual time, so delay loops that
read the counter are deterministic. EOB1 and EOB2 set the divisor by sound driver: 1365 (about 874 Hz) with AdLib, 4096
(about 291 Hz) with the PC speaker; EOB1 without sound keeps 65536 (18.2 Hz).

### 3.3 Keyboard controller (ports 60h, 61h, 64h)

A queue of set-1 scan codes fed by the replay. A code is presented on port 60h with status bit 0 on port 64h and
raises IRQ1; the next code is presented after the previous one has been read. Port 61h echoes the last write and
toggles the refresh bit (4) on every read. The games install their own INT 9 handler, which reads port 60h; the BIOS
INT 9 (§4.3) runs when a game chains to it.

### 3.4 VGA

* A000:0000 is plain memory (mode 13h is chain-4 linear). Leaving chain-4 mode (planar memory) is detected and logged
  as a warning; it is not emulated, and no supported program does it in the replays so far.
* DAC: ports 3C7h/3C8h/3C9h with read/write index and the 3-byte cycle; 6-bit values. Sequencer, graphics controller,
  CRTC and attribute ports keep their registers and log writes.
* Port 3DAh (and 3BAh): bit 3 is set during the retrace window after each 70 Hz vertical retrace; bit 0 toggles on
  every read outside it.
* Frames are sampled at each vertical retrace (`docs/92` §5).

### 3.5 Other ports

Reads of ports with no model return FFh and are counted under "unknown ports" in the report; writes are logged. The
replays so far touch none.

### 3.6 OPL2 (ports 388h/389h, also 220h/228h)

Writes set the register index and value; every register write is logged with its tick and folded into the running OPL
hash. The two timers report "expired" as soon as they are started (status bits 7 and 6/5), and a write of 80h to
register 4 clears the status. This satisfies the AdLib detection sequence without depending on how long the
program's delay loop takes. No sound is produced.

## 4. BIOS

### 4.1 INT 10h (video)

00h set mode (03h text, 13h graphics; mode 13h clears A000 unless bit 7 is set, and resets the DAC to the VGA
default palette), 01h/02h/03h cursor, 05h page, 06h/07h scroll, 08h/09h/0Ah character and attribute (text modes),
0Bh, 0Eh teletype, 0Fh get mode, 10h DAC functions (set/get one or a block of registers), 11h/30h font information
(no ROM fonts), 12h/10h EGA information, 1Ah display combination (VGA, colour). Teletype output in mode 13h moves the
cursor but draws nothing (no game prints in graphics mode). The other drivers' modes are set the same way (04h/05h
CGA, 09h Tandy, 0Dh EGA, 0Eh EOB2's "256K EGA"): video memory is plain RAM, and EGA planes, latches and the Tandy
and EGA palette registers are not emulated, so the frame hash covers the bytes the CPU wrote (`92` frame kinds).
That is enough to run those drivers' code paths (X3), not to compare their pictures.

### 4.2 INT 11h, 12h, 13h, 15h, 29h

Equipment word; 640 KB; disk reset succeeds; 15h/88h reports no extended memory; INT 29h is fast console output.

### 4.3 INT 9 and INT 16h (keyboard)

INT 9 reads port 60h, tracks the shift states at 0040:0017, translates make codes into scan/ASCII words in the BDA
buffer, and sends EOI. INT 16h 00h/10h read (blocking: the call is retried until a key arrives, with an idle skip),
01h/11h peek (ZF), 02h/12h shift states, 05h store a key.

### 4.4 INT 1Ah (clock)

00h returns the tick count at 0040:006C, which starts from the replay clock and is incremented by the BIOS INT 8 at
the PIT's own rate. 01h sets it.

### 4.5 INT 33h (mouse)

Present unless the replay says `mouse=no` (then the stub is a bare IRET and the games see no driver). Functions 00h
reset (returns FFFFh, 2 buttons), 01h/02h show/hide (counted only: the games draw their own cursor), 03h position and
buttons, 04h set position, 05h/06h press and release counts, 07h/08h ranges, 0Bh motion counters, 0Ch user callback,
14h swap callback, 21h software reset, 24h version. The default range is 0–639 × 0–199; replay x (0–319) is reported
doubled, as a real driver does in mode 13h.

### 4.6 Mouse callback

A replay mouse event that matches the callback's event mask queues a call. At the next point where interrupts are
enabled and no IRQ is pending, the CPU enters a trampoline at `F000:0800`, which loads AX (event mask), BX (buttons),
CX/DX (position) and SI/DI (motion), makes a far call to the user routine, and returns to the interrupted code. One
callback runs at a time.

## 5. DOS (INT 20h, INT 21h)

* **Version** 5.0. InDOS flag at a fixed address.
* **Files**: a read-only view of the materialised game directory plus a writable overlay directory (per run, under
  `build/`). Reads see the overlay first; writes, creates, renames and deletes go only to the overlay, which is
  flushed on close. File times are fixed (1991-01-01 12:00:00), so directory listings never show host times. Drive
  C:, current directory `\`.
* **Functions**: 00h, 01h, 02h, 06h, 07h, 08h, 09h, 0Bh, 0Ch, 0Eh, 19h, 1Ah, 25h, 29h, 2Ah–2Dh, 2Fh, 30h, 33h–37h,
  39h, 3Bh–4Fh (including 44h IOCTL for handles 0–4 and files, 4Bh EXEC 00h and load-overlay 03h, 4Ch, 4Dh), 50h, 51h,
  54h, 56h–59h, 5Bh, 67h. Any other function returns error 1 (invalid function) with CF set, and is logged and
  counted under "unhandled" in the report, so a gap shows up in every run that hits it. Inconsistent states (a
  corrupt MCB chain, a non-MZ program, a program not listed in the replay) stop the run as fatal.
* **Date and time** (2Ah/2Ch) come from the replay clock plus elapsed virtual time.
* **Memory** (48h/49h/4Ah) works on the MCB chain with first-fit allocation; errors return the DOS codes and the
  largest free block.
* **EXEC** (4B00h) loads the child MZ program at the next free memory, builds its PSP and environment, and runs it;
  at exit (4Ch) the parent resumes with CF clear. **Load overlay** (4B03h) loads an MZ image at the caller's segment
  with relocations and returns. EOB1's START → INTRO → EOB chain uses 4B03h over itself, and the graphics drivers
  (`*.OVL`) are loaded the same way. When the replay lists `exe` hashes, a program file outside the list is refused.

## 6. Observed surface (dynamic counts)

Calls made by the committed replays (`tests/run.py`, report.json of each run):

| Replay | Programs | INT 21h | Other |
|---|---|---|---|
| `eob1-intro` (49 virtual s) | START, INTRO, MCGA.OVL | 06 429, 0E, 19, 1A, 25, 29, 2A, 2C, 2F, 30, 35, 3D/3E 50, 3F 5895, 42, 43, 44, 47, 4A, 4B 2, 4E | 10h 00/0F/10/1A, 16h 00, 1Ah 00, 33h 00/03/04/0C |
| `eob1-newparty` (36 s) | START, INTRO, MCGA.OVL, EOB, MCGA.OVL | as above, plus 3F 11082, 42 735, 4A 198 | as above |
| `eob2-newparty` (37 s) | START, MGA.OVL | 0E, 19, 25, 2A, 2C, 30, 35, 3D/3E 138, 3F 732, 42, 44, 47, 4A 156, 4B | 10h 00/0F, 15h 88, 1Ah 00, 2Fh 4300, 33h 00/03/04/0C |

No unknown ports, no unhandled DOS functions, no fatal stops (the only "unhandled" entry is INT 1Ch, §2). EOB2 runs its menu, character generation and game in `START.EXE` with overlays
read through INT 21h; EOB1 changes program twice through 4B03h.

## 7. The 32-bit machine (Phase 5, EOB3's `INTERP.EXE`)

`tools/oracle/le32.py`, `dpmi.py`, `oracle32.py` (`docs/99-phase5.md` §4.1). The same model as above, in protected mode:

* **Loader**: `INTERP.EXE` is an LE executable for DOS/4GW. The oracle loads it itself (objects at linear 0x200000 and
  0x220000, 3,657 internal fixups; no imports) and does not run `DOS4GW.EXE`.
* **CPU**: Unicorn `UC_MODE_32`, CR0.PE set, ring 0, flat code/data selectors 08h/10h in a GDT at 0x110000, PSP and
  environment selectors 18h/20h, DOS/4GW's fixed BIOS-data selector 40h (base 400h, the sound DLLs load it), DPMI
  descriptors from slot 10h up. 32 MB of linear memory; DPMI blocks (INT 31h/0501h) from 0x400000 up.
* **Interrupts**: protected-mode vectors start at NOP/IRETD stubs at F000:1000+4n whose code hook runs the Python
  handler; a vector the program installs (INT 31h/0205h, INT 21h/25h) is entered with a 32-bit frame. IRQ 0–7 arrive
  at vectors 08h–0Fh as under DOS/4GW. INT 10h/16h/33h and the keyboard IRQ are passed to the 16-bit BIOS handlers
  (§4) through a register view; INT 31h/0300h runs them on the caller's real-mode register structure. Nothing runs
  in real mode: the one real-mode routine AESOP installs, its 5-instruction mouse event stub (`MOUSE.C`, stores BX,
  CX, DX at 0:04F4h), is emulated, and any other real-mode callback stops the run.
* **DOS**: INT 21h from protected mode uses §5's file layer with DOS/4GW's 32-bit offsets (DS:EDX, ES:EDI) and
  counts (ECX/EAX for 3Fh/40h), plus 25h/35h on protected-mode vectors and the DOS/4G check FF00h/DX=0078h.
* **Sound Blaster** (`hw.Sb`, `hw.Dma8`): a DSP 2.01 at 220h, IRQ 7, DMA 1 — reset, version, speaker, time constant,
  single-cycle and auto-init 8-bit DMA, forced IRQ. A block "plays" for its length at the programmed rate in virtual
  time and then raises IRQ 7; the DMA count registers report the progress. Every block start is logged with the
  SHA-1 of its samples. `A32SBDG.DLL` detects and uses it as configured by the game's `SOUND.CFG`.
* **Time**: as §2, plus device timers (the DSP's end-of-block interrupts) in the slice planning. The retrace poll skip
  ignores bit 0 of 3DAh (it toggles on every read while VFX waits for bit 3), and a VM-level idle skip ends the
  slice when the bytecode's main loop calls `dispatch_event` four times in a row with nothing to dispatch
  (`aesop_trace.py`).
* **Programs**: `run AESOP.EXE eye start` models the 16-bit launcher (`AESOP.C`): a `{prg, arg1, arg2}` block in DOS
  memory published at 0:04FAh, then `INTERP.EXE eye start`. Exit code 127 runs the named helper and then INTERP
  again in the same machine (DOS/4GW's exit cleanup: files, DOS memory, descriptors, blocks, vectors). Helper mode
  `skip` (the default for now) treats `CINE.EXE` as having run; the BIOS intra-application area survives, which the
  bootstrap uses (it stores `INTR` at 0:04F0h before launching the intro and reads it back).
* **Observed surface** (`AESOP.EXE eye start` to the main menu): INT 21h 25 30 35 3B 3D 3E 3F 42 44 4C 57 FF;
  INT 31h 0100 0300 0500 0501; INT 10h 00 02; INT 33h 00 03 04 07 08 0C 0F; no unhandled call, no unknown port.
