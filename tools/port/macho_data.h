/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Forced into every game file of a macOS build (tools/port/native.py DATA_FLAGS).
   -fwritable-strings makes the string literals data, and clang writes each one into __DATA,__data where its
   function stands, between the variables around it. The games read and write past the ends of their tables into
   the neighbours (docs/9d-phase10.md section 4.4), so the variables get a section of their own, in which they
   keep the original's order and neighbours; the literals stay in __data. */
#pragma clang section data = "__DATA,__gdata"
