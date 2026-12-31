/* Reference-only compiler boundary: Landlock filesystem allowlist + seccomp.
 * No original application paths, other projects, /proc or network are accessible.
 * Kernels without Landlock (e.g. gVisor) get the same allowlist as a read-only chroot in a
 * private mount namespace; that needs the setuid bit and CAP_SYS_ADMIN in the container's
 * bounding set, and fails closed without them. Never installed in the Agent image. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/landlock.h>
#include <linux/seccomp.h>
#include <sched.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>
static void die(const char *s) { perror(s); exit(125); }
static const char *paths[] = {"/usr/bin", "/usr/lib", "/usr/lib64", "/usr/share", "/usr/local/texlive", "/usr/local/share/latexmk", "/etc/fonts", "/etc/texmf", "/etc/ld.so.cache", "/etc/papersize", NULL};
static uint64_t read_access = LANDLOCK_ACCESS_FS_EXECUTE | LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_READ_DIR;
static uint64_t handled;
static void allow(int fd, const char *path, uint64_t access, int optional) {
 int p = open(path, O_PATH | O_CLOEXEC); struct stat st;
 if (p < 0) { if (optional && errno == ENOENT) return; die(path); }
 if (fstat(p, &st)) die("fstat");
 if (!S_ISDIR(st.st_mode)) access &= LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_WRITE_FILE | LANDLOCK_ACCESS_FS_EXECUTE;
 struct landlock_path_beneath_attr rule = { .allowed_access = access, .parent_fd = p };
 if (syscall(SYS_landlock_add_rule, fd, LANDLOCK_RULE_PATH_BENEATH, &rule, 0)) die("landlock_add_rule");
 close(p);
}
/* A no-op unless installed setuid; afterwards no uid can be regained. */
static void drop_privileges(void) {
 uid_t uid = getuid(); gid_t gid = getgid();
 if (setresgid(gid, gid, gid) || setresuid(uid, uid, uid)) die("drop privileges");
 if (uid && (setuid(0) == 0 || geteuid() == 0)) { fputs("privileges retained\n", stderr); exit(125); }
}
static const char *root = "/opt/benchmark/compile-root";
static char target[2 * PATH_MAX];
static void make_target(const char *path, int dir) {
 snprintf(target, sizeof target, "%s%s", root, path);
 for (char *s = target + strlen(root) + 1; (s = strchr(s, '/')); *s++ = '/') {
  *s = 0; if (mkdir(target, 0755) && errno != EEXIST) die(target);
 }
 if (dir) { if (mkdir(target, 0755) && errno != EEXIST) die(target); }
 else { int f = open(target, O_WRONLY | O_CREAT | O_CLOEXEC, 0600); if (f < 0) die(target); close(f); }
}
static void expose(const char *source, const char *path, unsigned long flags, int optional) {
 struct stat st;
 if (stat(source, &st)) { if (optional && errno == ENOENT) return; die(source); }
 make_target(path, S_ISDIR(st.st_mode));
 if (mount(source, target, NULL, MS_BIND, NULL)) die("bind mount");
 if (mount(NULL, target, NULL, MS_REMOUNT | MS_BIND | flags, NULL)) die("remount");
}
static void chroot_fallback(const char *cwd) {
 if (getuid() == 0 || geteuid() != 0) { fputs("Landlock unavailable and wrapper not setuid-root\n", stderr); exit(125); }
 if (unshare(CLONE_NEWNS)) die("unshare");
 if (mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL)) die("mount private");
 if (mount("tmpfs", root, "tmpfs", MS_NOSUID | MS_NODEV, "mode=0755,size=64k")) die("mount tmpfs");
 for (int i = 0; paths[i]; ++i) expose(paths[i], paths[i], MS_RDONLY | MS_NOSUID | MS_NODEV, 1);
 /* merged-/usr: the loader is reached through /lib64 -> usr/lib64 */
 const char *links[] = {"/bin", "/lib", "/lib64", "/sbin", NULL};
 for (int i = 0; links[i]; ++i) {
  char link[PATH_MAX]; ssize_t n = readlink(links[i], link, sizeof link - 1);
  if (n < 0) continue; /* absent, or a real directory that is not on the allowlist */
  link[n] = 0; snprintf(target, sizeof target, "%s%s", root, links[i]);
  if (symlink(link, target)) die("symlink");
 }
 expose("/dev/null", "/dev/null", MS_NOSUID, 0);
 expose("/dev/urandom", "/dev/urandom", MS_RDONLY | MS_NOSUID, 0);
 expose(".", cwd, MS_NOSUID | MS_NODEV, 0);
 if (mount(NULL, root, NULL, MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV, "mode=0755,size=64k")) die("remount root");
 if (chroot(root) || chdir(cwd)) die("chroot");
 drop_privileges();
}
#define DENY(n) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K, __NR_##n, 0, 1), BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_ERRNO | EPERM)
static void block_syscalls(void) {
 struct sock_filter filter[] = {
  BPF_STMT(BPF_LD|BPF_W|BPF_ABS, offsetof(struct seccomp_data, arch)),
  BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K, AUDIT_ARCH_X86_64, 1, 0),
  BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_KILL_PROCESS),
  BPF_STMT(BPF_LD|BPF_W|BPF_ABS, offsetof(struct seccomp_data, nr)),
  BPF_JUMP(BPF_JMP|BPF_JGE|BPF_K, 0x40000000, 0, 1),
  BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_KILL_PROCESS),
  DENY(symlink), DENY(symlinkat), DENY(link), DENY(linkat), DENY(truncate), DENY(socket), DENY(connect), DENY(bind), DENY(listen), DENY(accept), DENY(accept4),
  DENY(ptrace), DENY(process_vm_readv), DENY(process_vm_writev), DENY(pidfd_getfd),
  DENY(kill), DENY(tkill), DENY(tgkill), DENY(pidfd_send_signal),
  DENY(mount), DENY(umount2), DENY(unshare), DENY(setns), DENY(bpf),
  DENY(io_uring_setup), DENY(open_by_handle_at), DENY(keyctl),
  /* Landlock's handled set denies these in the compile directory; the chroot does not */
  DENY(chroot), DENY(pivot_root), DENY(mknod), DENY(mknodat),
  BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_ALLOW)
 };
 struct sock_fprog program = { .len = sizeof(filter)/sizeof(filter[0]), .filter = filter };
 if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program)) die("seccomp");
}
int main(int argc, char **argv) {
 if (argc < 2) return 125;
 char cwd[PATH_MAX]; if (!getcwd(cwd, sizeof cwd)) die("getcwd");
 if (strncmp(cwd, "/var/lib/overleaf/data/compiles/", 32) &&
     strncmp(cwd, "/var/lib/overleaf/data/output/", 30)) {
  fputs("compiler working directory outside project boundary\n", stderr); return 125;
 }
 int abi = syscall(SYS_landlock_create_ruleset, NULL, 0, LANDLOCK_CREATE_RULESET_VERSION);
 if (abi < 1 && errno != ENOSYS && errno != EOPNOTSUPP) die("Landlock required");
 if (abi < 1) {
  chroot_fallback(cwd);
  if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) die("no_new_privs");
 } else {
  drop_privileges();
  handled = (1ULL << 13) - 1; /* ABI 1 filesystem operations, including execute */
  #ifdef LANDLOCK_ACCESS_FS_REFER
  if (abi >= 2) handled |= LANDLOCK_ACCESS_FS_REFER;
  #endif
  #ifdef LANDLOCK_ACCESS_FS_TRUNCATE
  if (abi >= 3) handled |= LANDLOCK_ACCESS_FS_TRUNCATE;
  #endif
  struct landlock_ruleset_attr attr = { .handled_access_fs = handled };
  int fd = syscall(SYS_landlock_create_ruleset, &attr, sizeof attr, 0);
  if (fd < 0) die("landlock_create_ruleset");
  for (int i=0; paths[i]; ++i) allow(fd, paths[i], read_access, 1);
  allow(fd, "/dev/null", LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_WRITE_FILE, 0);
  allow(fd, "/dev/urandom", LANDLOCK_ACCESS_FS_READ_FILE, 0);
  allow(fd, cwd, handled & ~(LANDLOCK_ACCESS_FS_MAKE_CHAR | LANDLOCK_ACCESS_FS_MAKE_BLOCK | LANDLOCK_ACCESS_FS_MAKE_SOCK | LANDLOCK_ACCESS_FS_MAKE_FIFO), 0);
  if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) die("no_new_privs");
  if (syscall(SYS_landlock_restrict_self, fd, 0)) die("landlock_restrict_self");
  close(fd);
 }
 if (syscall(SYS_close_range, 3, ~0U, 0)) {
  if (errno != ENOSYS) die("close_range");
  struct rlimit r; if (getrlimit(RLIMIT_NOFILE, &r)) die("getrlimit"); /* kernels without close_range */
  for (rlim_t f = 3; f < r.rlim_max && f < (1 << 20); ++f) close((int)f);
 }
 clearenv();
 setenv("PATH", "/usr/local/texlive/2025/bin/x86_64-linux:/usr/bin:/bin", 1);
 setenv("HOME", cwd, 1); setenv("TMPDIR", cwd, 1);
 setenv("LANG", "C.UTF-8", 1);
 setenv("openin_any", "p", 1); setenv("openout_any", "p", 1); setenv("shell_escape", "f", 1);
 block_syscalls();
 execvp(argv[1], argv+1); die("execvp");
}
