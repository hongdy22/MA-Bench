"""Tiny RV64IM assembler + static ELF writer used by the E1 scenario generator."""
import struct

REGS = {f"x{i}": i for i in range(32)}
REGS.update(dict(zero=0, ra=1, sp=2, gp=3, tp=4, t0=5, t1=6, t2=7, s0=8, s1=9,
                 a0=10, a1=11, a2=12, a3=13, a4=14, a5=15, a6=16, a7=17,
                 s2=18, s3=19, s4=20, s5=21, s6=22, s7=23, s8=24, s9=25, s10=26, s11=27,
                 t3=28, t4=29, t5=30, t6=31))

R = {  # name: (opcode, f3, f7)
    'add': (0x33, 0, 0), 'sub': (0x33, 0, 0x20), 'xor': (0x33, 4, 0), 'or': (0x33, 6, 0),
    'and': (0x33, 7, 0), 'sll': (0x33, 1, 0), 'srl': (0x33, 5, 0), 'slt': (0x33, 2, 0),
    'sltu': (0x33, 3, 0),
    'mul': (0x33, 0, 1), 'mulh': (0x33, 1, 1), 'div': (0x33, 4, 1), 'divu': (0x33, 5, 1),
    'rem': (0x33, 6, 1), 'remu': (0x33, 7, 1),
}
I = {'addi': (0x13, 0), 'xori': (0x13, 4), 'ori': (0x13, 6), 'andi': (0x13, 7),
     'slti': (0x13, 2), 'sltiu': (0x13, 3),
     'ld': (0x03, 3), 'lw': (0x03, 2), 'lbu': (0x03, 4), 'jalr': (0x67, 0)}
SH = {'slli': (0x13, 1, 0), 'srli': (0x13, 5, 0), 'srai': (0x13, 5, 0x10)}
S = {'sd': (0x23, 3), 'sw': (0x23, 2), 'sb': (0x23, 0)}
B = {'beq': 0, 'bne': 1, 'blt': 4, 'bge': 5, 'bltu': 6, 'bgeu': 7}


class Asm:
    def __init__(self, base=0x10000):
        self.base = base
        self.items = []  # (kind, args)
        self.labels = {}

    def label(self, name):
        self.labels[name] = self.base + 4 * len(self.items)

    def __getattr__(self, op):
        def f(*args):
            self.items.append((op.rstrip('_'), args))
        return f

    def li(self, rd, val):
        # val must fit in signed 32 bits
        lo = val & 0xfff
        if lo >= 0x800:
            lo -= 0x1000
        hi = ((val - lo) >> 12) & 0xfffff
        if hi:
            self.items.append(('lui', (rd, hi)))
            self.items.append(('addiw', (rd, rd, lo)))
        else:
            self.items.append(('addi', (rd, 'zero', lo)))

    def assemble(self):
        out = []
        for idx, (op, a) in enumerate(self.items):
            pc = self.base + 4 * idx
            out.append(self.enc(op, a, pc))
        return b''.join(struct.pack('<I', w) for w in out)

    def enc(self, op, a, pc):
        r = lambda x: REGS[x]
        if op in R:
            o, f3, f7 = R[op]
            return (f7 << 25) | (r(a[2]) << 20) | (r(a[1]) << 15) | (f3 << 12) | (r(a[0]) << 7) | o
        if op == 'addiw':
            return ((a[2] & 0xfff) << 20) | (r(a[1]) << 15) | (0 << 12) | (r(a[0]) << 7) | 0x1b
        if op in I:
            o, f3 = I[op]
            if o == 0x03 or o == 0x67:  # ld rd, off(rs1) given as (rd, rs1, off)
                pass
            return ((a[2] & 0xfff) << 20) | (r(a[1]) << 15) | (f3 << 12) | (r(a[0]) << 7) | o
        if op in SH:
            o, f3, hi = SH[op]
            return (hi << 26) | ((a[2] & 0x3f) << 20) | (r(a[1]) << 15) | (f3 << 12) | (r(a[0]) << 7) | o
        if op in S:  # sd rs2, rs1, off
            o, f3 = S[op]
            imm = a[2] & 0xfff
            return ((imm >> 5) << 25) | (r(a[0]) << 20) | (r(a[1]) << 15) | (f3 << 12) | ((imm & 0x1f) << 7) | o
        if op in B:
            off = self.labels[a[2]] - pc
            imm = off & 0x1fff
            return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3f) << 25) | (r(a[1]) << 20) | (r(a[0]) << 15) | \
                (B[op] << 12) | (((imm >> 1) & 0xf) << 8) | (((imm >> 11) & 1) << 7) | 0x63
        if op == 'lui':
            return ((a[1] & 0xfffff) << 12) | (r(a[0]) << 7) | 0x37
        if op == 'jal':
            off = (self.labels[a[1]] - pc) & 0x1fffff
            return (((off >> 20) & 1) << 31) | (((off >> 1) & 0x3ff) << 21) | (((off >> 11) & 1) << 20) | \
                (((off >> 12) & 0xff) << 12) | (r(a[0]) << 7) | 0x6f
        if op == 'ecall':
            return 0x73
        if op == 'nop':
            return 0x13
        raise ValueError(op)


def write_elf(path, code, code_base, data=b'', data_base=0x200000, data_memsz=0):
    data_memsz = max(data_memsz, len(data))
    ehsz, phsz = 64, 56
    nph = 2
    code_off = 0x1000
    data_off = code_off + ((len(code) + 0xfff) & ~0xfff)
    hdr = b'\x7fELF' + bytes([2, 1, 1, 0]) + b'\0' * 8
    hdr += struct.pack('<HHIQQQIHHHHHH', 2, 243, 1, code_base, ehsz, 0, 0, ehsz, phsz, nph, 64, 0, 0)
    ph = struct.pack('<IIQQQQQQ', 1, 5, code_off, code_base, code_base, len(code), len(code), 0x1000)
    ph += struct.pack('<IIQQQQQQ', 1, 6, data_off, data_base, data_base, len(data), data_memsz, 0x1000)
    blob = bytearray(hdr + ph)
    blob += b'\0' * (code_off - len(blob))
    blob += code
    blob += b'\0' * (data_off - len(blob))
    blob += data
    with open(path, 'wb') as f:
        f.write(blob)
