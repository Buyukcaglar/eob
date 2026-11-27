# src/dualtarget/host/ — Borland's run-time library, declared for host mode

The game's C (`derived/dec/`) includes Borland's headers by their names (`<conio.h>`, `<dos.h>`, `<bios.h>`, `<io.h>`,
`<fcntl.h>`, `<sys/stat.h>`, `<process.h>`, `<alloc.h>`, `<dir.h>`, `<mem.h>`). Under Borland's compilers those are the compiler's own. In host mode
(`dt.h`, `DT_HOST`) these files stand in for them: the declarations of the functions, types and constants the game
uses, with Borland's signatures and values (from the compilers' documentation and headers; written here, not
copied). They grow as more of the game's C is written. Phase 4's platform layer implements them. `stdlib.h`,
`string.h` and `ctype.h` hold only Borland's extensions (`itoa`, `ltoa`; `strupr`, the `_fstr` functions; `_ftolower`) and include the ISO header with `#include_next`.

`../check/` holds a minimal set of ISO C headers for `tools/dec/lint.py --host`, so that the syntax check (Z5) needs
no C library on the machine. A real host build uses the platform's own C library instead.
