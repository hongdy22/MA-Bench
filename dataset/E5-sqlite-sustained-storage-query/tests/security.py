"""Linux seccomp defense in depth. An unavailable filter is an infrastructure error."""
import ctypes as C
import errno
import os
import resource
import socket

# AF_UNIX socketpair is used by Rust's process-spawn error channel. It creates
# two already-connected local descriptors and cannot reach a network endpoint.
NETWORK = ("socket", "connect", "accept", "accept4", "bind", "listen",
           "io_uring_setup", "io_uring_enter", "io_uring_register")


def deny(names):
    s = C.CDLL("libseccomp.so.2", use_errno=True)
    s.seccomp_init.argtypes, s.seccomp_init.restype = [C.c_uint32], C.c_void_p
    s.seccomp_syscall_resolve_name.argtypes, s.seccomp_syscall_resolve_name.restype = [C.c_char_p], C.c_int
    s.seccomp_rule_add.argtypes = [C.c_void_p, C.c_uint32, C.c_int, C.c_uint]
    s.seccomp_load.argtypes = [C.c_void_p]
    s.seccomp_release.argtypes = [C.c_void_p]
    context = s.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not context:
        raise RuntimeError("seccomp_init failed")
    try:
        for name in names:
            nr = s.seccomp_syscall_resolve_name(name.encode())
            if nr >= 0 and s.seccomp_rule_add(context, 0x50000 | errno.EPERM, nr, 0):
                raise RuntimeError("seccomp rule failed: " + name)
        if s.seccomp_load(context):
            raise RuntimeError("seccomp_load failed")
    finally:
        s.seccomp_release(context)


def offline():
    deny(NETWORK)
    try:
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    except OSError as exc:
        if exc.errno != errno.EPERM:
            raise RuntimeError("wrong network denial") from exc
    else:
        raise RuntimeError("network filter did not block sockets")


def limits(cpu=5, memory=1024*1024*1024):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu+1))
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_FSIZE, (128*1024*1024,128*1024*1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (256,256))


def drop(uid):
    os.setgroups([])
    os.setgid(uid)
    os.setuid(uid)
