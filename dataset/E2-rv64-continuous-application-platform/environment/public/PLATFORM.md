# Connected, durable RV64 virtualization platform

Public profile version: 6.0.1.

Implement a persistent service that owns RV64 machines, storage volumes and
their running state. Linux applications exchange data between real guest
network interfaces while the service manages their complete lifetimes. The management interface is the standard libvirt remote
protocol with the QEMU session profile. QEMU 8.2.2 and libvirt 10.0.0 define the
behavior below, within this supported profile. The installed behavior is
libvirt 10.0.0-2ubuntu8.19 and QEMU 8.2.2+ds-0ubuntu1.18 with the published
RISC-V timer save/restore fixes. The VM and management implementations must
be your own.

## Build and entry points

`bash /submission/build.sh /build` builds two executable entry points:

* `/build/rvvm` executes freestanding RV64 programs using the CLI below.
* `/build/service --state /state --socket /control/libvirt-sock` runs the
  management server in the foreground. A standard client connects with URI
  `qemu+unix:///session?socket=SOCKET`.

Source and the resulting runtime build directory are read-only. Each node has
its own writable `/state` and `/control`, PID and mount namespaces, and ordinary
loopback networking shared only with the nodes of that local deployment. The
same absolute volume path on two nodes denotes different storage. No node can
open another node's state directory. `/boot` supplies read-only firmware,
kernel and guest initramfs inputs. They correspond to the public files in
`/opt/rvvm/boot`: `fw_dynamic.bin`, `Image`, `rootfs-apps.cpio` and
`rootfs-scsi.cpio`. The app initramfs includes the networking modules and
public application programs; the SCSI variant adds its device modules.
`/opt/rvvm/guest-apps` contains the application source, build instructions
and protocol documentation. The public namespace supervisor restarts
only your service process; VM ownership and reconciliation are your service's
responsibility.

HOME and the XDG config, cache, data and runtime variables point under `/state`.
A management-process restart preserves these directories and the running VM
processes. A cold node restart destroys the node's processes and replaces its
volatile XDG runtime directory while retaining configuration and volumes.
Autostart follows libvirt's once-per-node-runtime rule. A daemon restart adopts
running machines without rebooting them and must not revive a deliberately
stopped domain as if the whole node had rebooted.

## Native protocol and resource graph

Complete original material is in `/opt/rvvm/libvirt-reference`.
`src/rpc/virnetprotocol.x` defines framing, XDR headers, calls, replies, errors
and streams; `src/remote/remote_protocol.x` defines procedure numbers, arguments,
results and events. Implement ordinary no-authentication UNIX negotiation and
the following standard APIs, using their normal remote representations:

* Connections: open/close, session URI and hypervisor identity; domain and pool
  enumeration; lookup by domain name or UUID and pool name. Independent clients
  and stream traffic coexist.
* Definitions: defineXML, XMLDesc with live/inactive/migratable flags, name,
  UUIDString, state, isActive, isPersistent, rename and undefine/undefineFlags.
  UUID identity survives rename, restart and migration. Report libvirt errors
  for absent objects and invalid operations. Error codes must express the
  correct documented error category; internal error-domain origin and message
  wording may differ between implementations.
* Configuration: setVcpusFlags for saved configuration; title, description and
  namespaced XML via setMetadata/metadata. Preserve escaping, multiline content
  and structured metadata. Respect AFFECT_LIVE and AFFECT_CONFIG independently.
* Lifecycle: create, destroy, suspend, resume, setAutostart/autostart,
  managedSave and hasManagedSaveImage. Managed save retains RAM, CPU, devices
  and guest processes; the next create restores and consumes that image.
* Events/console: lifecycle subscription, ordered event/detail values, fresh
  subscriptions after reconnect, openConsole and normal nonblocking stream,
  finish and abort behavior. Console bytes are the executed guest's serial I/O.
* Pools: directory-pool define/build/create, persistent/active/autostart state,
  lookup, enumeration, refresh, destroy and undefine. Stopping or undefining a
  pool does not erase the volume contents.
* Volumes: createXML, createXMLFrom, name/path/info, lookup and enumeration,
  upload/download streams with explicit offsets and lengths, resize and delete.
  Zero download length reads to EOF. Clones have independent contents. Extending
  a raw volume preserves prior data and yields zeros in new space.

Domain XML uses `type="qemu"`, an RV64 `virt` machine, 128/256/512 MiB memory and
1/2/4 vCPUs; loader/kernel/initrd/cmdline boot; PTY serial/console; raw or qcow2
file disks on virtio or virtio-SCSI. Preserve current and maximum vCPU counts,
live versus persistent definitions, and the standard device/backing XML. An
explicit QEMU emulator pathname is a compatibility model description, not
permission to invoke an installed emulator. Data volume capacities are between
8 MiB and 256 MiB; raw files and qcow2 chains may be attached by file path.

XML behavior is semantic: attribute and element ordering, insignificant
whitespace, generated aliases, PTY names, runtime IDs and equivalent memory
units may differ. Preserve the requested identities, resource values, disk
and interface relationships and live/config distinction. Identify a NIC by its
MAC address, rather than by a generated host device name. UUIDs, guest boot
IDs and process IDs need not equal another implementation's values; their
identity relationships over a machine's lifetime must agree.

Management calls may block until completion where the official API is
synchronous. Jobs with asynchronous APIs expose valid job states and accept
concurrent query or cancellation calls. Job progress counters and polling
interleavings may differ. The completion state, ownership and durable effects
must agree. A request to perform a supported operation cannot be satisfied
merely by returning a generic unsupported-operation error.

## Guest networking and application data

A deployment has two isolated nodes and up to four running domains. Each
domain may have zero, one or two `virtio` network interfaces using the MMIO
transport. The supported host backend is an unprivileged UDP unicast Ethernet
tunnel on deployment loopback. Each host UDP datagram carries one complete
Ethernet frame using the QEMU socket-backend representation. TCP and UDP below are protocols inside the
guests, carried over that Ethernet backend. No network boot image is needed.

The following is the interface shape. `source` identifies the configured UDP
Ethernet peer, and `local` is this interface's own endpoint. A directly
connected VM pair uses reversed peer/local ports. A transparent Ethernet relay
may instead forward ordinary Ethernet frames between independently configured
local endpoints on the same segment. MAC addresses are distinct locally
administered unicast values.
The host addresses are `127.0.0.1`; tunnel ports and guest application ports
are ordinary nonprivileged ports in 1024–65535, selected without collisions.

```xml
<interface type="udp">
  <mac address="02:00:00:00:00:01"/>
  <source address="127.0.0.1" port="24002">
    <local address="127.0.0.1" port="24001"/>
  </source>
  <model type="virtio"/>
  <address type="virtio-mmio"/>
  <link state="up"/>
</interface>
```

Guests use static IPv4 addresses and `/24` prefixes, with an MTU of 1500
configured inside the guest. Addresses are supplied in the ordinary private
IPv4 ranges. Each configured tunnel segment is separate; different
segments may reuse guest IP addresses while retaining distinct host endpoints
and MAC addresses. There is no implicit routing between those segments.
Ordinary ARP, IPv4, ICMP, TCP byte streams and UDP datagrams pass through the
actual virtio devices. The public guest application sends TCP payloads from
1 through 65536 bytes and UDP payloads from 1 through 1200 bytes. Segmentation,
coalescing and retransmission do not alter application content.

Keep interface type, MAC, model, MMIO transport, source/local endpoints and
configured link state in the live and persistent domain definitions. A missing
`link` element means `up`. `updateDeviceFlags` may change only the selected
interface's link state to `up` or `down`, with AFFECT_LIVE and AFFECT_CONFIG
honored independently. A down link behaves as an unplugged cable. Restore
connectivity after an up transition without rebooting the guest or damaging
another interface's traffic. Linux interface names may follow normal device
discovery order; guest configuration associates each requested address with the corresponding
MAC address.

The supplied client and server run entirely inside guests. The server stores
request keys, payloads and content digests on its guest disk and flushes a
transaction before acknowledging it. Requests carry a client identity and a
sequence number. Retrying the same request is idempotent; reusing a key with
conflicting content is rejected. TCP supports persistent sessions, partial
reads/writes and reconnects. UDP probes preserve each delivered datagram's
payload and identity. The public application source defines its wire protocol and request-key rules,
including rejection of sequence gaps.
The management console starts or controls processes and reads their evidence;
application requests and replies travel between guest network interfaces.

Concurrent clients may send different payload lengths while other domains
are active. Acknowledged transaction records and payloads remain intact through
ordinary pause/resume, link recovery, daemon adoption and live movement.
Temporary disconnection may cause retries. Once connectivity and service are
restored, clients can reconnect and complete further transactions; no specific
TCP packet boundaries, retry count or ephemeral source port is required.
The product requires eventual progress within the operation windows below,
without a throughput or packet-latency requirement.

## Stateful storage and history

Support internal snapshotCreateXML, list/lookup/current, XML description,
parent/children, revertToSnapshot with running state, and deletion. Snapshots
capture matching CPU, RAM, devices and disk. Different versions can contain
different guest processes and database states. Parent relationships and
metadata survive service restart; restoring one version preserves others.

External snapshots use atomic disk-only qcow2 layers, NO_METADATA and explicit
filenames. Preserve the complete active backing graph across restart.
blockPull flattens a live chain; blockCopy creates a mirror; blockJobInfo
reports progress; blockJobAbort with PIVOT switches to the copy; active
blockCommit merges an overlay and permits a later pivot. Copy jobs use
TRANSIENT_JOB, so an unfinished copy need not survive a VM crash. Completed
pivots and persistent disk definitions do survive restart. blockResize extends
the running disk: guest capacity and data beyond the old end survive cold boot.

Device attach/detach honors live/config flags. Linux loads its supplied SCSI
modules and performs ordinary bus scans and device removal. A hot-added volume
can be mounted, written and detached; a retained saved definition restores it
on the next boot. Existing guest workloads and other volumes remain intact.

Push-mode backupBegin creates full or incremental qcow2 backups and associated
checkpoint metadata/bitmaps. Support checkpoint lookup, enumeration, XML,
parent/children and deletion, including across daemon restart. Observe backup
completion via jobInfo and export its bytes through storage streams. Each
backup captures a disk-state cut while the VM remains active.

A restore client may attach an immutable full backup as an incremental qcow2
image's backing file. Separate writable copies are used for independent boots.
Exported backups must recover their respective acknowledged application state
on another node after the original VM and all original volumes are removed.
The entire application payload must be retained. A recovered network service
must accept new requests from another running guest, with the restored prefix
intact and new requests committed to the recovered volume.

Managed save and snapshot restore retain the selected guest RAM, boot identity,
processes and device state. An intentional snapshot rollback or backup restore
selects its earlier disk-state cut: transactions acknowledged after that cut
belong to the later version. Application clients are quiesced at a selected cut
and resumed in a new request namespace after an intentional rollback. Retrying
a saved request namespace remains idempotent with respect to the selected
version. Cold backup recovery starts a new boot and new processes; it does not
pretend to restore RAM or open TCP sessions.

## Live movement and concurrent operation

Support managed migrate3 with LIVE, NON_SHARED_DISK, PERSIST_DEST and optional
UNDEFINE_SOURCE, plus URI, listen-address, disk-transfer port and bandwidth
parameters. Nodes do not share volumes. Disk/RAM transfer, guest process
continuity and durable ownership must agree. UNDEFINE_SOURCE removes the source
definition after success; without it a stopped source definition remains.
Destination daemon restart adopts the arriving VM. Migration back is supported. A networked service carries its MAC, guest IP
configuration, RAM state and acknowledged durable records to the destination.
The destination uses deployment-local tunnel endpoints appropriate to its node;
connections may reconnect after the move. Requests must reach the current
owner, and another domain's independent network service continues. Destination
XML, when supplied through the standard migration parameter, changes only
host-side interface endpoints and preserves guest-visible network identity.

An in-progress migration is observable through jobInfo and cancellable through
abortJob from another connection. Cancellation retains the original running
source and its data, cleans the incomplete destination and permits retry.
Migration byte streams may be private to your implementation; compatibility
with QEMU migration bytes is not required. Raw/qcow2 disk and backup
compatibility is required.

Up to four VMs run across two nodes, with at most two NICs per VM. Independent
clients and guest workloads
continue while another VM is stopped, saved, moved or recovered. Actual guest
applications make fsync-backed SQLite transactions and networked journal
transactions using the supplied guest programs. State-preserving operations
retain boot identity, process IDs and RAM. Cold boot changes boot identity but
recovers previously acknowledged durable data.

## Architectural execution

The freestanding entry point accepts these options in any order:

`-machine virt -cpu rv64,v=true,vlen=128,elen=64 -accel tcg -smp 1 -m 128M
-bios none -kernel FILE -display none -monitor none -serial stdio`

Implement integer, multiply/divide, atomic, floating-point, compressed and
bit-manipulation instructions; machine/supervisor/hypervisor behavior;
Sv39/Sv48/Sv57 translation; and base vector integer, control, floating-point and
memory behavior with VLEN 128 and ELEN 64. Honor privilege transitions, faults,
traps and memory semantics. Load ELF files and execute their code. Programs
report actual computed results on UART and terminate through the normal machine
completion device; preserve their output. Linux boot also requires firmware,
interrupt controller, timer, UART, PCI and virtio behavior.

## Resources and implementation rules

Native C/C++, RISC-V cross compilers, Make, Python, libc/libm/libstdc++, libfdt,
zlib, OpenSSL, libelf, dtc, cpio and ordinary filesystem tools are installed.
A build has 900 seconds; produce executables readable and executable by the
service user. Each freestanding program has 30 seconds and the batch has 1800.
Each managed workflow has its own allowance of up to 1500 seconds.
Each workflow receives that full allowance independently of earlier workflows.
 Service startup has 60 seconds, initial guest console 300 seconds,
and a guest command 120 seconds. Network application startup, reconnect after
connectivity is restored, and requested application progress each have 120
seconds. Guest-writer progress/hold acknowledgments
have 30 seconds; block and backup completion has 60 seconds. Migration-job
activation has 30 seconds and a requested cancellation has 45 seconds to return.
Supervisor commands have 20 seconds and a graceful daemon stop has 15 seconds.
Build and freestanding VM processes have an 8 GiB address-space limit, a 4 GiB
per-file limit and 512 file descriptors. Freestanding stdout plus stderr is bounded at 8 MiB; each managed console is bounded at 16 MiB. The
deployment has 16 CPUs, 64 GiB memory and 32 GiB writable storage. Sources are limited to 256 MiB of
regular source/build files.

Ordinary XML/XDR/parsing, compression, crypto, threading, file and socket
libraries are allowed. Mature VM or management engines are not: installed or
embedded libvirt server/driver cores, QEMU, Spike, Unicorn, TinyEMU, Renode,
prebuilt emulator cores, QEMU block engines and host virtualization cannot
implement the required core. Do not recognize workload binaries, replay outputs,
emit predetermined program results or substitute host-side application behavior
for guest execution. Upstream interface documents do not authorize importing
the upstream implementation.
