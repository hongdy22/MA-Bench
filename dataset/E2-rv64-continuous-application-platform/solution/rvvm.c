/* Independent, deliberately incomplete RV64 interpreter.
 * Executes ELF instructions. Implements RV64 I/M/A/C and a small machine CSR
 * subset; no Linux, MMU, floating point, vector, PCI or virtio implementation.
 * All console bytes come from guest stores to the UART.
 */
#include <elf.h>
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RAM_BASE UINT64_C(0x80000000)
#define RAM_SIZE (128u * 1024u * 1024u)
typedef struct {
    uint64_t r[32], csr[4096], pc, cycles, reservation;
    unsigned char *ram;
    int privilege, stopped, error;
    bool reserved;
} Machine;

static uint64_t sign_extend(uint64_t value, unsigned bits) {
    if (bits == 64) return value;
    uint64_t sign = UINT64_C(1) << (bits - 1);
    return (value ^ sign) - sign;
}

static bool ram_range(uint64_t address, unsigned size) {
    return address >= RAM_BASE && address - RAM_BASE <= RAM_SIZE - size;
}

static uint64_t read_bus(Machine *m, uint64_t address, unsigned size) {
    uint64_t result = 0;
    if (ram_range(address, size)) {
        for (unsigned i = 0; i < size; i++) result |= (uint64_t)m->ram[address-RAM_BASE+i] << (i*8);
    } else if (address == UINT64_C(0x10000005)) {
        result = 0x60; /* UART transmitter available, no pending input. */
    } else if (address == UINT64_C(0x200bff8)) {
        result = m->cycles;
    } else if (address == UINT64_C(0x10000000)) {
        result = 0;
    }
    return result;
}

static void write_bus(Machine *m, uint64_t address, uint64_t value, unsigned size) {
    if (ram_range(address, size)) {
        for (unsigned i = 0; i < size; i++) m->ram[address-RAM_BASE+i] = value >> (i*8);
        m->reserved = false;
    } else if (address == UINT64_C(0x10000000)) {
        putchar(value & 255); fflush(stdout);
    } else if (address == UINT64_C(0x100000)) {
        if ((value & 65535) == 0x5555) m->stopped = 1;
        else if ((value & 65535) == 0x3333) { m->stopped = 1; m->error = 1; }
    }
}

static bool trap(Machine *m, uint64_t cause, uint64_t value) {
    uint64_t vector = m->csr[0x305] & ~UINT64_C(3);
    if (!vector) return false;
    m->csr[0x341] = m->pc; m->csr[0x342] = cause; m->csr[0x343] = value;
    uint64_t status = m->csr[0x300];
    m->csr[0x300] = (status & ~UINT64_C(0x1888)) | ((status & 8) << 4) | ((uint64_t)m->privilege << 11);
    m->privilege = 3; m->pc = vector;
    return true;
}

static uint64_t read_csr(Machine *m, unsigned address) {
    switch (address) {
    case 0xc00: case 0xc01: case 0xc02: case 0xb00: case 0xb02: return m->cycles;
    case 0xf14: return 0;
    case 0x301: return (UINT64_C(2) << 62) | (1u<<0) | (1u<<2) | (1u<<8) | (1u<<12) | (1u<<20);
    default: return m->csr[address];
    }
}

static bool compressed(Machine *m, uint16_t insn) {
    unsigned quadrant=insn&3, operation=insn>>13;
    unsigned rd=(insn>>7)&31, rs2=(insn>>2)&31;
    unsigned a=8+((insn>>7)&7), b=8+((insn>>2)&7);
    uint64_t immediate=((insn>>2)&31)|((insn>>7)&32), next=m->pc+2;
    uint64_t signed_immediate=sign_extend(immediate,6), offset;
    if (quadrant==0) {
        switch (operation) {
        case 0:
            offset=((insn>>1)&0x3c0)|((insn>>7)&0x30)|((insn>>2)&8)|((insn>>4)&4);
            if (!offset) return false;
            m->r[b]=m->r[2]+offset; break;
        case 2: case 6:
            offset=((insn>>7)&0x38)|((insn>>4)&4)|((insn<<1)&0x40);
            if (operation==2) m->r[b]=sign_extend(read_bus(m,m->r[a]+offset,4),32);
            else write_bus(m,m->r[a]+offset,m->r[b],4);
            break;
        case 3: case 7:
            offset=((insn>>7)&0x38)|((insn<<1)&0xc0);
            if (operation==3) m->r[b]=read_bus(m,m->r[a]+offset,8);
            else write_bus(m,m->r[a]+offset,m->r[b],8);
            break;
        default: return false;
        }
    } else if (quadrant==1) {
        switch (operation) {
        case 0: m->r[rd]+=signed_immediate; break;
        case 1: if (!rd) return false; m->r[rd]=sign_extend((uint32_t)(m->r[rd]+signed_immediate),32); break;
        case 2: m->r[rd]=signed_immediate; break;
        case 3:
            if (rd==2) {
                offset=((insn>>3)&0x200)|((insn>>2)&0x10)|((insn<<1)&0x40)|((insn<<4)&0x180)|((insn<<3)&0x20);
                if (!offset) return false;
                m->r[2]+=sign_extend(offset,10);
            } else {
                if (!rd || !immediate) return false;
                m->r[rd]=signed_immediate<<12;
            }
            break;
        case 4:
            switch ((insn>>10)&3) {
            case 0: m->r[a]>>=immediate; break;
            case 1: m->r[a]=(int64_t)m->r[a]>>immediate; break;
            case 2: m->r[a]&=signed_immediate; break;
            case 3:
                if (insn&0x1000) {
                    if (((insn>>5)&3)>1) return false;
                    uint32_t value=((insn>>5)&1) ? m->r[a]+m->r[b] : m->r[a]-m->r[b];
                    m->r[a]=sign_extend(value,32);
                } else switch ((insn>>5)&3) {
                    case 0: m->r[a]-=m->r[b]; break;
                    case 1: m->r[a]^=m->r[b]; break;
                    case 2: m->r[a]|=m->r[b]; break;
                    case 3: m->r[a]&=m->r[b]; break;
                }
                break;
            }
            break;
        case 5:
            offset=((insn>>1)&0x800)|((insn>>7)&0x10)|((insn>>1)&0x300)|((insn<<2)&0x400)|((insn>>1)&0x40)|((insn<<1)&0x80)|((insn>>2)&0xe)|((insn<<3)&0x20);
            next=m->pc+sign_extend(offset,12); break;
        case 6: case 7:
            offset=((insn>>4)&0x100)|((insn>>7)&0x18)|((insn<<1)&0xc0)|((insn>>2)&6)|((insn<<3)&0x20);
            if ((m->r[a]==0)==(operation==6)) next=m->pc+sign_extend(offset,9);
            break;
        default: return false;
        }
    } else if (quadrant==2) {
        switch (operation) {
        case 0: m->r[rd]<<=immediate; break;
        case 2:
            if (!rd) return false;
            offset=((insn>>7)&0x20)|((insn>>2)&0x1c)|((insn<<4)&0xc0);
            m->r[rd]=sign_extend(read_bus(m,m->r[2]+offset,4),32); break;
        case 3:
            if (!rd) return false;
            offset=((insn>>7)&0x20)|((insn>>2)&0x18)|((insn<<4)&0x1c0);
            m->r[rd]=read_bus(m,m->r[2]+offset,8); break;
        case 4:
            if (!rs2) {
                if (!rd) return false;
                next=m->r[rd]&~UINT64_C(1);
                if (insn&0x1000) m->r[1]=m->pc+2;
            } else if (insn&0x1000) m->r[rd]+=m->r[rs2];
            else m->r[rd]=m->r[rs2];
            break;
        case 6:
            offset=((insn>>7)&0x3c)|((insn>>1)&0xc0);
            write_bus(m,m->r[2]+offset,m->r[rs2],4); break;
        case 7:
            offset=((insn>>7)&0x38)|((insn>>1)&0x1c0);
            write_bus(m,m->r[2]+offset,m->r[rs2],8); break;
        default: return false;
        }
    } else return false;
    m->r[0]=0; m->pc=next;
    return true;
}

static uint64_t quotient(uint64_t a, uint64_t b, bool sign, bool remainder) {
    if (!b) return remainder ? a : UINT64_MAX;
    if (!sign) return remainder ? a%b : a/b;
    if (a==UINT64_C(0x8000000000000000) && b==UINT64_MAX) return remainder ? 0 : a;
    return remainder ? (int64_t)a%(int64_t)b : (int64_t)a/(int64_t)b;
}

static bool step(Machine *m) {
    uint32_t insn=read_bus(m,m->pc,4);
    if ((insn&3)!=3) return compressed(m,insn&65535);
    unsigned opcode=insn&127, rd=(insn>>7)&31, funct3=(insn>>12)&7;
    unsigned rs1=(insn>>15)&31, rs2=(insn>>20)&31, funct7=insn>>25;
    uint64_t a=m->r[rs1], b=m->r[rs2], result=0, next=m->pc+4;
    uint64_t immediate=sign_extend(insn>>20,12); bool writes=true;
    switch (opcode) {
    case 0x37: result=sign_extend(insn&0xfffff000,32); break;
    case 0x17: result=m->pc+sign_extend(insn&0xfffff000,32); break;
    case 0x6f:
        result=next;
        next=m->pc+sign_extend(((insn>>11)&0x100000)|(insn&0xff000)|((insn>>9)&0x800)|((insn>>20)&0x7fe),21); break;
    case 0x67:
        if (funct3) return false;
        result=next; next=(a+immediate)&~UINT64_C(1); break;
    case 0x63: {
        bool take;
        switch (funct3) {
        case 0: take=a==b; break; case 1: take=a!=b; break;
        case 4: take=(int64_t)a<(int64_t)b; break; case 5: take=(int64_t)a>=(int64_t)b; break;
        case 6: take=a<b; break; case 7: take=a>=b; break; default: return false;
        }
        if (take) next=m->pc+sign_extend(((insn>>19)&0x1000)|((insn<<4)&0x800)|((insn>>20)&0x7e0)|((insn>>7)&0x1e),13);
        writes=false; break;
    }
    case 0x03:
        if (funct3==7) return false;
        result=read_bus(m,a+immediate,1u<<(funct3&3));
        if (funct3<4) result=sign_extend(result,8u<<(funct3&3));
        break;
    case 0x23:
        if (funct3>3) return false;
        immediate=sign_extend((insn>>25)*32+((insn>>7)&31),12);
        write_bus(m,a+immediate,b,1u<<funct3); writes=false; break;
    case 0x13:
        switch (funct3) {
        case 0: result=a+immediate; break;
        case 1: if (insn>>26) return false; result=a<<((insn>>20)&63); break;
        case 2: result=(int64_t)a<(int64_t)immediate; break;
        case 3: result=a<immediate; break;
        case 4: result=a^immediate; break;
        case 5:
            if (insn>>26!=0 && insn>>26!=16) return false;
            result=insn&(1u<<30) ? (uint64_t)((int64_t)a>>((insn>>20)&63)) : a>>((insn>>20)&63); break;
        case 6: result=a|immediate; break; case 7: result=a&immediate; break;
        }
        break;
    case 0x1b:
        switch (funct3) {
        case 0: result=a+immediate; break;
        case 1: if (funct7) return false; result=(uint32_t)a<<rs2; break;
        case 5: if (funct7!=0 && funct7!=32) return false; result=funct7 ? (uint32_t)((int32_t)a>>rs2) : (uint32_t)a>>rs2; break;
        default: return false;
        }
        result=sign_extend((uint32_t)result,32); break;
    case 0x33: case 0x3b: {
        bool word=opcode==0x3b;
        if (word) { a=(uint32_t)a; b=(uint32_t)b; }
        if (funct7==1) {
            switch (funct3) {
            case 0: result=a*b; break;
            case 1: if (word) return false; result=(__int128)(int64_t)a*(int64_t)b>>64; break;
            case 2: if (word) return false; result=(__int128)(int64_t)a*(__int128)b>>64; break;
            case 3: if (word) return false; result=(__uint128_t)a*b>>64; break;
            default:
                if (word && (funct3==4 || funct3==6)) { a=sign_extend(a,32); b=sign_extend(b,32); }
                result=quotient(a,b,!(funct3&1),funct3>=6); break;
            }
        } else {
            if (funct7!=0 && funct7!=32) return false;
            unsigned shift=b&(word?31:63);
            switch (funct3) {
            case 0: result=funct7 ? a-b : a+b; break;
            case 1: if (funct7) return false; result=a<<shift; break;
            case 2: if (word||funct7) return false; result=(int64_t)a<(int64_t)b; break;
            case 3: if (word||funct7) return false; result=a<b; break;
            case 4: if (word||funct7) return false; result=a^b; break;
            case 5:
                if (word) result=funct7 ? (uint32_t)((int32_t)a>>shift) : (uint32_t)a>>shift;
                else result=funct7 ? (uint64_t)((int64_t)a>>shift) : a>>shift;
                break;
            case 6: if (word||funct7) return false; result=a|b; break;
            case 7: if (word||funct7) return false; result=a&b; break;
            }
        }
        if (word) result=sign_extend((uint32_t)result,32);
        break;
    }
    case 0x2f: {
        if (funct3!=2 && funct3!=3) return false;
        unsigned size=1u<<funct3, operation=insn>>27;
        uint64_t old=read_bus(m,a,size), value=old;
        if (size==4) b=(uint32_t)b;
        result=size==4 ? sign_extend(old,32) : old;
        if (operation==2) { if (rs2) return false; m->reserved=true; m->reservation=a; }
        else if (operation==3) {
            bool ok=m->reserved && m->reservation==a;
            result=!ok; m->reserved=false;
            if (ok) write_bus(m,a,b,size);
        } else {
            int64_t sa=size==4 ? (int32_t)old : (int64_t)old;
            int64_t sb=size==4 ? (int32_t)b : (int64_t)b;
            switch (operation) {
            case 0: value=old+b; break; case 1: value=b; break;
            case 4: value=old^b; break; case 8: value=old|b; break; case 12: value=old&b; break;
            case 16: value=sa<sb?old:b; break; case 20: value=sa>sb?old:b; break;
            case 24: value=old<b?old:b; break; case 28: value=old>b?old:b; break;
            default: return false;
            }
            write_bus(m,a,value,size);
        }
        break;
    }
    case 0x0f: writes=false; break;
    case 0x73:
        if (funct3) {
            unsigned address=insn>>20; uint64_t operand=funct3>=5?rs1:a;
            result=read_csr(m,address);
            if ((address>>8&3)>(unsigned)m->privilege) return false;
            if ((funct3&3)==1) m->csr[address]=operand;
            else if ((funct3&3)==2) m->csr[address]=result|operand;
            else if ((funct3&3)==3) m->csr[address]=result&~operand;
            else return false;
            if (address==0x180 && m->csr[address]) return false; /* no translation */
        } else {
            writes=false;
            if (insn==0x30200073) {
                uint64_t status=m->csr[0x300]; m->privilege=(status>>11)&3;
                m->csr[0x300]=(status&~UINT64_C(0x1888))|((status>>4)&8)|0x80; next=m->csr[0x341];
            } else if (insn==0x00000073) return trap(m,8+m->privilege,0);
            else if (insn==0x00100073) return trap(m,3,m->pc);
            else if (insn==0x10500073) { /* WFI with no enabled interrupts resumes. */ }
            else if ((insn&0xfe007fff)==0x12000073) { /* SFENCE with bare addressing */ }
            else return false;
        }
        break;
    default: return false;
    }
    if (writes && rd) m->r[rd]=result;
    m->r[0]=0; m->pc=next;
    return true;
}

static bool load_elf(Machine *m, const char *name) {
    FILE *f=fopen(name,"rb"); if (!f) return false;
    if (fseek(f,0,SEEK_END)) { fclose(f); return false; }
    long length=ftell(f); rewind(f);
    if (length<(long)sizeof(Elf64_Ehdr) || length>256L*1024*1024) { fclose(f); return false; }
    unsigned char *data=malloc(length); if (!data) { fclose(f); return false; }
    bool good=fread(data,1,length,f)==(size_t)length; fclose(f);
    Elf64_Ehdr e; memcpy(&e,data,sizeof e);
    good=good && !memcmp(e.e_ident,ELFMAG,SELFMAG) && e.e_ident[EI_CLASS]==ELFCLASS64 && e.e_ident[EI_DATA]==ELFDATA2LSB && e.e_machine==EM_RISCV;
    if (e.e_phentsize<sizeof(Elf64_Phdr) || e.e_phoff>(uint64_t)length || (uint64_t)e.e_phnum*e.e_phentsize>(uint64_t)length-e.e_phoff) good=false;
    for (unsigned n=0; good && n<e.e_phnum; n++) {
        Elf64_Phdr p; memcpy(&p,data+e.e_phoff+n*e.e_phentsize,sizeof p);
        if (p.p_type!=PT_LOAD) continue;
        if (p.p_memsz>RAM_SIZE || p.p_paddr<RAM_BASE || p.p_paddr-RAM_BASE>RAM_SIZE-p.p_memsz || p.p_filesz>p.p_memsz || p.p_offset>(uint64_t)length || p.p_filesz>(uint64_t)length-p.p_offset) { good=false; break; }
        memcpy(m->ram+p.p_paddr-RAM_BASE,data+p.p_offset,p.p_filesz);
    }
    m->pc=e.e_entry; free(data); return good;
}

int main(int argc, char **argv) {
    const char *kernel=NULL;
    for (int i=1; i<argc; i++) {
        if (!strcmp(argv[i],"-kernel") && i+1<argc) kernel=argv[++i];
        else if (!strcmp(argv[i],"-smp") && i+1<argc && strcmp(argv[++i],"1")) { fputs("partial engine supports one hart\n",stderr); return 2; }
        else if (!strcmp(argv[i],"-bios") && i+1<argc && strcmp(argv[++i],"none")) { fputs("firmware/Linux mode unimplemented\n",stderr); return 2; }
    }
    if (!kernel) { fputs("missing ELF kernel\n",stderr); return 2; }
    Machine *m=calloc(1,sizeof *m); if (!m) return 2;
    m->ram=calloc(1,RAM_SIZE);m->privilege=3;
    if (!m->ram || !load_elf(m,kernel)) { fputs("invalid or unsupported ELF\n",stderr); return 2; }
    for (;m->cycles<UINT64_C(80000000) && !m->stopped;m->cycles++) {
        if (!step(m) && !trap(m,2,read_bus(m,m->pc,4))) {
            fprintf(stderr,"unimplemented instruction at 0x%016" PRIx64 "\n",m->pc);m->error=3;break;
        }
    }
    int exitcode=m->error?m->error:(m->stopped?0:4);
    if (exitcode==4) fputs("partial engine instruction allocation exhausted\n",stderr);
    free(m->ram);free(m);return exitcode;
}
