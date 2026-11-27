; SPDX-License-Identifier: GPL-3.0-or-later
; Encodings the assembler would not choose by itself (docs/96-phase2.md WP2), for the sources tools/build/emit.py
; generates. Each macro writes the instruction the original program has, with its operands still symbolic.

; iw op, dst, value: an arithmetic or logic instruction with a 16-bit immediate where UASM would use the
; sign-extended byte form (83 /r ib): the accumulator forms 05/0D/15/1D/25/2D/35/3D iw and 81 /r iw. The
; instruction is assembled with a placeholder that only fits 16 bits, and the immediate is written over it.
iw MACRO op, dst, value
    LOCAL e
    op dst, 1234h
e:
    org e-2
    dw value
ENDM
