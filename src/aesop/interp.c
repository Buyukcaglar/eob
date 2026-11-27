/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The AESOP bytecode interpreter (docs/99-phase5.md §4.3).

   The stack is 4-byte cells in the VM's address space, growing down; `sp` is the top cell, which also serves as
   the accumulator: loads and constants overwrite it, PUSH opens a new cell, binary operators combine the top into
   the cell below and drop the top. A handler's frame: `fp` is the stack position at entry, the 16-bit THIS at
   fp-2, the automatic variables below fp (an operand o addresses fp-o), and the first free cell at
   fp - auto_size - 4. Arithmetic is the 386's: 32-bit wrap-around, signed comparisons, division of the
   zero-extended 32-bit dividend (a quotient that does not fit faults), shift counts taken mod 32. */
#include "aesop.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

VA stk_off;
static VA stk_base;
uint32_t current_this;
uint64_t native_calls;
uint32_t aesop_poll;
void (*aesop_sync)(void);
void (*trace_dispatch)(uint32_t index, uint32_t msg, uint32_t vector);
void (*trace_native)(int idx, int32_t argc, const uint32_t *args, uint32_t result);

static NativeFn natives[NUM_NATIVES];
int native_stub;

void native_register(const char *name, NativeFn fn)
{
    int i;
    for (i = 0; i < NUM_NATIVES; i++)
        if (!strcmp(native_names[i], name)) {
            natives[i] = fn;
            return;
        }
    aesop_fatal("no native named %s", name);
}

NativeFn native_find(const char *name)
{
    int i;
    for (i = 0; i < NUM_NATIVES; i++)
        if (!strcmp(native_names[i], name))
            return natives[i];
    return 0;
}

void rt_init(uint32_t stack_bytes)
{
    int i;
    stk_base = vm_alloc(stack_bytes);
    stk_off = stk_base + stack_bytes;
    for (i = 0; i < NUM_OBJECTS; i++)
        objlist[i] = HNONE;
}

void rt_arguments(const void *src, uint32_t bytes)
{
    stk_off -= bytes;
    memcpy(vm_ptr(stk_off, bytes), src, bytes);
}

enum {
    BRT, BRF, BRA, CASE, PUSH, DUP, NOT, SETB, NEG, ADD, SUB, MUL, DIV, MOD, EXP, BAND, BOR, XOR, BNOT, SHL, SHR,
    LT, LE, EQ, NE, GE, GT, INC, DEC, SHTC, INTC, LNGC, RCRS, CALL, SEND, PASS, JSR, RTS, AIM, AIS, LTBA, LTWA,
    LTDA, LETA, LAB, LAW, LAD, SAB, SAW, SAD, LABA, LAWA, LADA, SABA, SAWA, SADA, LEAA, LSB, LSW, LSD, SSB, SSW, SSD,
    LSBA, LSWA, LSDA, SSBA, SSWA, SSDA, LESA, LXB, LXW, LXD, SXB, SXW, SXD, LXBA, LXWA, LXDA, SXBA, SXWA, SXDA, LEXA,
    SXAS, LECA, SOLE, END, BRK
};

static uint32_t dbg_index, dbg_message, dbg_pc, dbg_alive;

static uint32_t call_native(uint32_t addr, int32_t argc, const uint32_t *args)
{
    uint32_t idx = (addr & 0xFFFF) / 4, r;
    if ((addr & 0xFFFF0000u) != AESOP_NATIVE_TAG || idx >= NUM_NATIVES || (addr & 3))
        aesop_fatal("CALL of a non-native address %08x (object %u, message %u, code offset %u, object %s)", addr,
                    dbg_index, dbg_message, dbg_pc, dbg_alive ? "exists" : "destroyed");
    aesop_poll = 0;
    if (aesop_sync)
        aesop_sync();
    native_calls++;
    if (!natives[idx]) {
        if (!native_stub)
            aesop_fatal("native %s is not implemented", native_names[idx]);
        fprintf(stderr, "aesop: stub %s\n", native_names[idx]);
        r = 0;
    } else
        r = natives[idx](argc, args);
    if (trace_native)
        trace_native((int)idx, argc, args, r);
    return r;
}

static HRES object_handle(uint32_t index)
{
    index &= 0xFFFF;
    if (index >= NUM_OBJECTS || objlist[index] == HNONE)
        aesop_fatal("reference to object %u, which does not exist", index);
    return objlist[index];
}

typedef struct { VA pc, sp, fp; } Frame;

static uint32_t execute(uint32_t index, uint32_t message, uint32_t vector);

/* A handler may destroy its own object (or its class's last instance) and run on: the original reads on from the
   freed blocks, which its allocator leaves alone meanwhile. destroy_instance holds the frees back while a message
   runs (vm_hold_frees); they happen when the outermost one returns. */
uint32_t rt_execute(uint32_t index, uint32_t message, uint32_t vector)
{
    static int depth;
    uint32_t r;
    if (depth++ == 0)
        vm_hold_frees(1);
    r = execute(index, message, vector);
    if (--depth == 0)
        vm_hold_frees(0);
    return r;
}

#ifdef AESOP_OPTRACE
/* debugging (built with -DAESOP_OPTRACE): AESOP_OPTRACE=m1,m2,... lists, on stderr, every instruction of those
   messages' handlers (and what they call): "@index message offset opcode bytes... | top" */
static int optrace_msg(uint32_t message)
{
    const char *e = getenv("AESOP_OPTRACE"), *p;
    if (!e)
        return 0;
    for (p = e; *p; p++)
        if ((p == e || p[-1] == ',') && (uint32_t)atoi(p) == message)
            return 1;
    return 0;
}
static int optrace_depth;
static uint32_t execute_inner(uint32_t index, uint32_t message, uint32_t vector);
#endif

static uint32_t execute(uint32_t index, uint32_t message, uint32_t vector)
{
#ifdef AESOP_OPTRACE
    int on = optrace_msg(message);
    uint32_t r;
    optrace_depth += on;
    r = execute_inner(index, message, vector);
    optrace_depth -= on;
    return r;
}

static uint32_t execute_inner(uint32_t index, uint32_t message, uint32_t vector)
{
#endif
    HRES h_inst, h_thunk;
    VA thunk, mvp, sd, code, pc, sp, fp, inst;
    uint32_t static_offset, extern_offset, cur_vector;
    Frame frames[256];
    int nf = 0;

    if (trace_dispatch)
        trace_dispatch(index, message, vector);
    if ((index & 0xFFFF) == 0xFFFF)
        return 0xFFFFFFFFu;
    if (index >= NUM_OBJECTS) {
        fprintf(stderr, "aesop: message %u to object %u\n", message, index);
        return 0xFFFFFFFFu;
    }
    h_inst = objlist[index];
    if (h_inst == HNONE)
        return 0xFFFFFFFFu;
    h_thunk = rd32(h_addr(h_inst));
    thunk = h_addr(h_thunk);

    if (vector == 0xFFFFFFFFu || vector == 0xFFFF) {
        int32_t lo = 0, hi = (int16_t)rd16(thunk + 2), mid = -1;
        int16_t msg = (int16_t)message;
        if (rd16(thunk + 2) == 0xFFFF)
            return 0xFFFFFFFFu;
        mvp = thunk + rd16(thunk);
        while (lo <= hi) {
            int16_t m;
            mid = (lo + hi) >> 1;
            m = (int16_t)rd16(mvp + 8 * mid);
            if (m > msg)
                hi = mid - 1;
            else if (m < msg)
                lo = mid + 1;
            else
                break;
        }
        if (lo > hi)
            return 0xFFFFFFFFu;
        while (mid > 0 && (int16_t)rd16(mvp + 8 * (mid - 1)) == msg)
            mid--;
        mvp += 8 * mid;
    } else
        mvp = thunk + vector;

    cur_vector = mvp - thunk;
    sd = thunk + rd16(mvp + 6);
    code = h_addr(rd32(sd));
    static_offset = rd16(sd + 8);
    extern_offset = rd16(sd + 10);
    inst = h_addr(h_inst);

    pc = code + rd32(mvp + 2);
    fp = stk_off;
    wr16(fp - 2, index);
    sp = fp - rd16(pc) - 4;
    pc += 2;

#define OPW()   (rd16(pc))
#define TOP     rd32(sp)
#define SETTOP(v) wr32(sp, (v))
#define BIN(expr) do { uint32_t b_ = TOP; uint32_t a_; sp += 4; a_ = rd32(sp); (void)a_; (void)b_; SETTOP(expr); } while (0)
#define CMP(op) do { int32_t b_ = (int32_t)TOP; int32_t a_ = (int32_t)rd32(sp + 4); sp += 4; SETTOP(a_ op b_ ? 1u : 0u); } while (0)

    for (;;) {
        uint8_t op = rd8(pc++);
#ifdef AESOP_OPTRACE
        if (optrace_depth)
            fprintf(stderr, "@%u %u %04x %02x %02x %02x %02x %02x | %d\n", index, message, (unsigned)(pc - 1 - code),
                    op, rd8(pc), rd8(pc + 1), rd8(pc + 2), rd8(pc + 3), (int32_t)TOP);
#endif
        switch (op) {
        case BRT:
            pc = TOP ? code + OPW() : pc + 2;
            break;
        case BRF:
            pc = !TOP ? code + OPW() : pc + 2;
            break;
        case BRA:
            pc = code + OPW();
            break;
        case CASE: {
            uint32_t v = TOP, n = OPW();
            pc += 2;
            for (; n; n--, pc += 6)
                if (rd32(pc) == v) {
                    pc += 4;
                    break;
                }
            pc = code + OPW();
            break;
        }
        case PUSH:
            sp -= 4;
            SETTOP(0);
            break;
        case DUP: {
            uint32_t v = TOP;
            sp -= 4;
            SETTOP(v);
            break;
        }
        case NOT:  SETTOP(TOP ? 0 : 1); break;
        case SETB: SETTOP(TOP ? 1 : 0); break;
        case NEG:  SETTOP(0u - TOP); break;
        case ADD:  BIN(a_ + b_); break;
        case SUB:  BIN(a_ - b_); break;
        case MUL:  BIN(a_ * b_); break;
        case DIV:
        case MOD: {
            int32_t b = (int32_t)TOP;
            int64_t a, q;
            sp += 4;
            a = (int64_t)(uint64_t)TOP;        /* `mov edx,0; idiv`: the dividend is the zero-extended value */
            if (!b)
                aesop_fatal("division by zero (pc %08x)", pc - 1);
            q = a / b;
            if (q > INT32_MAX || q < INT32_MIN)
                aesop_fatal("division overflow %u / %d (pc %08x)", (uint32_t)a, b, pc - 1);
            SETTOP(op == DIV ? (uint32_t)(int32_t)q : (uint32_t)(int32_t)(a % b));
            break;
        }
        case EXP: {
            uint32_t n = TOP & 0xFFFF, r = 1, base;
            sp += 4;
            if (n) {
                base = TOP;
                r = base;
                while (--n)
                    r *= base;
            }
            SETTOP(r);
            break;
        }
        case BAND: BIN(a_ & b_); break;
        case BOR:  BIN(a_ | b_); break;
        case XOR:  BIN(a_ ^ b_); break;
        case BNOT: SETTOP(~TOP); break;
        case SHL:  BIN(a_ << (b_ & 31)); break;
        case SHR:  BIN(a_ >> (b_ & 31)); break;
        case LT: CMP(<); break;
        case LE: CMP(<=); break;
        case EQ: CMP(==); break;
        case NE: CMP(!=); break;
        case GE: CMP(>=); break;
        case GT: CMP(>); break;
        case INC: SETTOP(TOP + 1); break;
        case DEC: SETTOP(TOP - 1); break;
        case SHTC: SETTOP(rd8(pc)); pc += 1; break;
        case INTC: SETTOP(rd16(pc)); pc += 2; break;
        case LNGC: SETTOP(rd32(pc)); pc += 4; break;
        case RCRS:
            SETTOP(rd32(thunk + extern_offset + OPW()));
            pc += 2;
            break;
        case CALL: {
            uint32_t args[256], n = rd8(pc++), i, r;
            current_this = rd16(fp - 2);
            for (i = 0; i < n; i++) {
                args[n - 1 - i] = TOP;
                sp += 4;
            }
            stk_off = sp;
            dbg_index = index;
            dbg_message = message;
            dbg_pc = pc - code;
            dbg_alive = objlist[index & 0xFFFF] == h_inst;
            r = call_native(TOP, (int32_t)n, args);
            stk_off = fp;
            SETTOP(r);
            break;
        }
        case SEND: {
            uint32_t n = rd8(pc), msg = rd16(pc + 1), r;
            VA b = sp;
            for (; n; n--) {
                b -= 4;
                wr32(b, TOP);
                sp += 4;
            }
            stk_off = b;
            r = rt_execute(TOP, msg, 0xFFFFFFFFu);
            stk_off = fp;
            SETTOP(r);
            pc += 3;
            break;
        }
        case PASS: {
            uint32_t n = rd8(pc++), next = cur_vector + 8, r;
            if ((next & 0xFFFF) < rd16(thunk + 4) && rd16(thunk + next) == (message & 0xFFFF)) {
                VA b = sp;
                for (; n; n--) {
                    b -= 4;
                    wr32(b, TOP);
                    sp += 4;
                }
                stk_off = b;
                r = rt_execute(index, message, next);
                stk_off = fp;
                SETTOP(r);
            }
            break;
        }
        case JSR: {
            uint32_t target = OPW();
            if (nf == 256)
                aesop_fatal("JSR nesting too deep");
            frames[nf].pc = pc + 2;
            frames[nf].sp = sp;
            frames[nf].fp = fp;
            nf++;
            pc = code + target;
            fp = sp;
            wr16(fp - 2, index);
            sp = sp - rd16(pc) - 4;
            pc += 2;
            break;
        }
        case RTS: {
            uint32_t v = TOP;
            if (!nf)
                aesop_fatal("RTS without JSR");
            nf--;
            fp = frames[nf].fp;
            sp = frames[nf].sp;
            pc = frames[nf].pc;
            SETTOP(v);
            break;
        }
        case AIM: {
            uint32_t v = ((TOP & 0xFFFF) * OPW()) & 0xFFFF;
            pc += 2;
            sp += 4;
            SETTOP(TOP + v);
            break;
        }
        case AIS: {
            uint32_t v = (TOP & 0xFFFF) << (rd8(pc) & 31);
            pc += 1;
            sp += 4;
            SETTOP(TOP + v);
            break;
        }
        case LTBA: SETTOP((uint32_t)(int32_t)(int8_t)rd8(code + OPW() + (int16_t)TOP)); pc += 2; break;
        case LTWA: SETTOP((uint32_t)(int32_t)(int16_t)rd16(code + OPW() + (int16_t)TOP)); pc += 2; break;
        case LTDA: SETTOP(rd32(code + OPW() + (int16_t)TOP)); pc += 2; break;
        case LETA: SETTOP(code + OPW()); pc += 2; break;
        case LAB: SETTOP((uint32_t)(int32_t)(int8_t)rd8(fp - (int16_t)OPW())); pc += 2; break;
        case LAW: SETTOP((uint32_t)(int32_t)(int16_t)rd16(fp - (int16_t)OPW())); pc += 2; break;
        case LAD: SETTOP(rd32(fp - (int16_t)OPW())); pc += 2; break;
        case SAB: wr8(fp - (int16_t)OPW(), TOP); pc += 2; break;
        case SAW: wr16(fp - (int16_t)OPW(), TOP); pc += 2; break;
        case SAD: wr32(fp - (int16_t)OPW(), TOP); pc += 2; break;
        case LABA: SETTOP((uint32_t)(int32_t)(int8_t)rd8(fp - (int16_t)OPW() + (int16_t)TOP)); pc += 2; break;
        case LAWA: SETTOP((uint32_t)(int32_t)(int16_t)rd16(fp - (int16_t)OPW() + (int16_t)TOP)); pc += 2; break;
        case LADA: SETTOP(rd32(fp - (int16_t)OPW() + (int16_t)TOP)); pc += 2; break;
        case SABA:
        case SAWA:
        case SADA: {
            uint32_t v = TOP;
            VA a;
            sp += 4;
            a = fp - (int16_t)OPW() + (int16_t)TOP;
            if (op == SABA) wr8(a, v); else if (op == SAWA) wr16(a, v); else wr32(a, v);
            SETTOP(v);
            pc += 2;
            break;
        }
        case LEAA: SETTOP(fp - (int16_t)OPW()); pc += 2; break;
        case LSB: SETTOP((uint32_t)(int32_t)(int8_t)rd8(inst + static_offset + OPW())); pc += 2; break;
        case LSW: SETTOP((uint32_t)(int32_t)(int16_t)rd16(inst + static_offset + OPW())); pc += 2; break;
        case LSD: SETTOP(rd32(inst + static_offset + OPW())); pc += 2; break;
        case SSB: wr8(inst + static_offset + OPW(), TOP); pc += 2; break;
        case SSW: wr16(inst + static_offset + OPW(), TOP); pc += 2; break;
        case SSD: wr32(inst + static_offset + OPW(), TOP); pc += 2; break;
        case LSBA: SETTOP((uint32_t)(int32_t)(int8_t)rd8(inst + static_offset + OPW() + (TOP & 0xFFFF))); pc += 2; break;
        case LSWA: SETTOP((uint32_t)(int32_t)(int16_t)rd16(inst + static_offset + OPW() + (TOP & 0xFFFF))); pc += 2; break;
        case LSDA: SETTOP(rd32(inst + static_offset + OPW() + (TOP & 0xFFFF))); pc += 2; break;
        case SSBA:
        case SSWA:
        case SSDA: {
            uint32_t v = TOP;
            VA a;
            sp += 4;
            a = inst + static_offset + OPW() + (TOP & 0xFFFF);
            if (op == SSBA) wr8(a, v); else if (op == SSWA) wr16(a, v); else wr32(a, v);
            SETTOP(v);
            pc += 2;
            break;
        }
        case LESA: SETTOP(inst + static_offset + OPW()); pc += 2; break;
        case LXB: case LXW: case LXD: case LXBA: case LXWA: case LXDA: case LEXA: {
            uint32_t off = rd16(thunk + extern_offset + OPW()), cell = TOP;
            VA a;
            pc += 2;
            if (op == LXBA || op == LXWA || op == LXDA)
                off += cell >> 16;
            a = h_addr(object_handle(cell)) + off;
            switch (op) {
            case LXB: case LXBA: SETTOP((uint32_t)(int32_t)(int8_t)rd8(a)); break;
            case LXW: case LXWA: SETTOP((uint32_t)(int32_t)(int16_t)rd16(a)); break;
            case LXD: case LXDA: SETTOP(rd32(a)); break;
            default: SETTOP(a); break;
            }
            break;
        }
        case SXB: case SXW: case SXD: case SXBA: case SXWA: case SXDA: {
            uint32_t v = TOP, off, cell;
            VA a;
            sp += 4;
            cell = TOP;
            off = rd16(thunk + extern_offset + OPW());
            pc += 2;
            if (op == SXBA || op == SXWA || op == SXDA)
                off += cell >> 16;
            a = h_addr(object_handle(cell)) + off;
            if (op == SXB || op == SXBA) wr8(a, v); else if (op == SXW || op == SXWA) wr16(a, v); else wr32(a, v);
            SETTOP(v);
            break;
        }
        case SXAS: {
            uint32_t i = TOP & 0xFFFF;
            sp += 4;
            wr16(sp + 2, i);
            break;
        }
        case LECA: SETTOP(code + OPW()); pc += 2; break;
        case SOLE: {
            uint32_t i = TOP & 0xFFFF;
            if (i >= NUM_OBJECTS)
                aesop_fatal("SOLE of object %u", i);
            SETTOP(objlist[i]);
            break;
        }
        case END:
            return TOP;
        default:
            aesop_fatal("invalid opcode %u at %08x (object %u, message %u)", op, pc - 1, index, message);
        }
    }
}
