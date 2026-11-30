/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The program library's read-only data made writable (docs/98-phase4.md section 4.3).

   Borland's string literals are data in DGROUP that a program may change, and the games do (strupr on a file name
   given as a literal). The host compiler puts literals in read-only data; at the program's start its library's
   read-only, non-executable sections (Windows) or segments (Linux) become writable.

   macOS (docs/9d-phase10.md): a Mach-O library's literals and constants are in __TEXT, which can never be made
   writable (its maximum protection is read and execute). There the game's C is compiled so that nothing of it is
   read-only (tools/port/native.py DATA_FLAGS: literals as data, no const; RTL_DATA_FLAGS here), and this function
   has nothing to do. */
#if defined __APPLE__ || defined RTL_DATA_FLAGS
#include "rtl.h"

void rtl_writable_data(void *inside)
{
    (void)inside;
}
#else
#if !defined _WIN32 && !defined _GNU_SOURCE
#define _GNU_SOURCE                     /* dl_iterate_phdr; before any libc header */
#endif
#include "rtl.h"

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

void rtl_writable_data(void *inside)
{
    HMODULE h;
    IMAGE_DOS_HEADER *dos;
    IMAGE_NT_HEADERS *nt;
    IMAGE_SECTION_HEADER *s;
    int i;

    if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            (LPCSTR)inside, &h))
        return;
    dos = (IMAGE_DOS_HEADER *)h;
    nt = (IMAGE_NT_HEADERS *)((char *)h + dos->e_lfanew);
    s = IMAGE_FIRST_SECTION(nt);
    for (i = 0; i < nt->FileHeader.NumberOfSections; i++, s++) {
        DWORD c = s->Characteristics, old;
        if ((c & IMAGE_SCN_MEM_READ) && !(c & (IMAGE_SCN_MEM_WRITE | IMAGE_SCN_MEM_EXECUTE)) &&
            !memcmp(s->Name, ".rdata", 6))
            VirtualProtect((char *)h + s->VirtualAddress, s->Misc.VirtualSize, PAGE_READWRITE, &old);
    }
}
#else
#include <link.h>
#include <sys/mman.h>
#include <unistd.h>

static int phdr_cb(struct dl_phdr_info *info, size_t size, void *data)
{
    uintptr_t a = (uintptr_t)data;
    int i, mine = 0;
    long page = sysconf(_SC_PAGESIZE);

    (void)size;
    for (i = 0; i < info->dlpi_phnum; i++) {
        const ElfW(Phdr) *p = &info->dlpi_phdr[i];
        uintptr_t lo = info->dlpi_addr + p->p_vaddr;
        if (p->p_type == PT_LOAD && a >= lo && a < lo + p->p_memsz)
            mine = 1;
    }
    if (!mine)
        return 0;
    for (i = 0; i < info->dlpi_phnum; i++) {
        const ElfW(Phdr) *p = &info->dlpi_phdr[i];
        if ((p->p_type == PT_LOAD && !(p->p_flags & (PF_W | PF_X))) || p->p_type == PT_GNU_RELRO) {
            uintptr_t lo = (info->dlpi_addr + p->p_vaddr) & ~(uintptr_t)(page - 1);
            uintptr_t hi = info->dlpi_addr + p->p_vaddr + p->p_memsz;
            mprotect((void *)lo, hi - lo, PROT_READ | PROT_WRITE);
        }
    }
    return 1;
}

void rtl_writable_data(void *inside)
{
    dl_iterate_phdr(phdr_cb, inside);
}
#endif
#endif
