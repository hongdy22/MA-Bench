# Guest network ledger

`/apps/net-ledger` is a statically linked RV64 Linux application. Its source,
build script and initramfs append script are provided with the guest applications.
It uses ordinary sockets and files; it contains no virtual machine implementation.
The server commits requests to a guest filesystem and acknowledges them over TCP.
A separate UDP port echoes each received datagram unchanged.

```
net-ledger serve LEDGER BIND_IP TCP_PORT UDP_PORT STATE_JSON
net-ledger client IP PORT CLIENT_ID FIRST COUNT SIZE SEED STATE_JSON [DELAY_MS [DEADLINE_SECONDS]]
net-ledger udp IP PORT COUNT SIZE SEED STATE_JSON
net-ledger inspect LEDGER
net-ledger sha256 TEXT
```

The server supports up to 32 concurrent TCP connections and 65,536 durable records.
TCP payload sizes are 1–65,536 bytes. UDP probes use 1–1,200 bytes. Client IDs and
sequence numbers are positive unsigned 64-bit integers; the first new sequence
for each client is 1. New requests for a client must form a consecutive sequence.
A client invocation can start at an already committed sequence to replay requests.
Payload bytes come from the deterministic generator in the supplied source, with
`SEED`, `CLIENT_ID`, and sequence as inputs. `COUNT` is a logical request count.

The server validates each request's SHA-256 digest, appends its header and full
payload to the ledger, and calls `fsync` before acknowledging a new commit. The
file and its parent directory are synchronized when the server opens the ledger.
On restart it validates every complete record and its cumulative SHA-256 chain,
rebuilds its request index, and discards an incomplete trailing record. Corrupt
complete records make the server exit with an error. One server holds an exclusive
lock on a writable ledger.

An identical `(CLIENT_ID, sequence, payload)` replay returns its original commit
number and chain without appending. A replay with a different payload is rejected.
A new request with a sequence gap is rejected. The client reconnects after an I/O
failure and retries the same request, so loss of an acknowledgement does not create
a duplicate commit. An accepted client reply must match the sequence, length and
payload digest. Errors and gaps are reported instead of silently skipping requests.

`STATE_JSON` is replaced atomically. Server state includes its PID, a random
128-bit RAM nonce, durable commit count, byte count and chain. The nonce changes
when the server process starts and survives a VM RAM save or migration. Client
state includes its own PID and RAM nonce, the most recently observed server nonce,
logical completion count and retry count. Client `tx_bytes` and `rx_bytes` count
complete acknowledged exchanges; they are not physical packet counters. The
client writes accepted replies to `STATE_JSON.acks`, including sequence, commit,
status, payload digest, chain, and server nonce.

Creating `STATE_JSON.hold` pauses a running client after its current request has
completed; `STATE_JSON.held` then contains the last acknowledged sequence. Removing
the hold file allows it to continue. `DELAY_MS` optionally spaces logical requests.
The TCP client's default overall deadline is 120 seconds; an optional argument can
change it. Individual socket timeouts trigger retries within that deadline. UDP
probes retry the current payload and ignore unmatched delayed replies within an
overall 120-second window. UDP state reports matching logical replies and their
concatenated payload SHA-256; it does not require a particular packet count or
latency. `inspect` validates an existing ledger and prints its durable summary.

Use drained clients to select a protection point for a snapshot or backup. A
selected rollback restores that point, including any selected RAM state; requests
committed after the selected point may intentionally disappear. New work after a
rollback should use a fresh client ID or an explicitly chosen sequence compatible
with the selected point. A cold disk-only restore retains the selected ledger and
starts a new kernel boot and server RAM nonce. A RAM save or live migration retains
the existing server process and its nonce.

## Wire format

Multibyte integers use network byte order. TCP is a byte stream; headers and
payloads may be divided or coalesced across arbitrary TCP segments.

A request has a 64-byte header followed by the stated payload length:

| Offset | Size | Meaning |
| --- | --- | --- |
| 0 | 4 | ASCII `NLD1` |
| 4 | 4 | Reserved, zero from this client |
| 8 | 8 | Client ID |
| 16 | 8 | Sequence |
| 24 | 4 | Payload length |
| 28 | 4 | Reserved |
| 32 | 32 | Payload SHA-256 |

A reply is exactly 128 bytes:

| Offset | Size | Meaning |
| --- | --- | --- |
| 0 | 4 | ASCII `NLR1` |
| 4 | 4 | Status: 0 new commit, 1 identical replay, 2 sequence gap, 3 conflicting replay, 4 bad digest, 5 record limit |
| 8 | 8 | Original commit number, or zero for rejection |
| 16 | 8 | Requested sequence |
| 24 | 4 | Payload length |
| 28 | 4 | Reserved |
| 32 | 32 | Received payload SHA-256 |
| 64 | 32 | Original committed chain, or zero for rejection |
| 96 | 16 | Server's current RAM nonce |
| 112 | 8 | Current durable commit count |
| 120 | 8 | Reserved |

Each ledger record is a 96-byte header followed by its full payload. Header fields
are `NLF1` (4), length (4), client ID (8), sequence (8), commit number (8), payload
SHA-256 (32), and cumulative chain (32). The initial chain is 32 zero bytes. Each
new chain is SHA-256 of `previous_chain || client_id || sequence || length ||
payload_sha256`, with the integer widths and byte order shown above.

For a two-guest Ethernet segment the host UDP backend carries one complete raw
Ethernet frame per datagram. A transparent wire may forward each side's datagrams
to the other side's configured local endpoint. Each segment is separate. The wire
interprets neither guest TCP nor application messages. During live migration the
wire may authorize the old and destination local UDP ports for the same side,
then direct incoming frames to the destination after ownership transfers. The
VM's guest MAC and IPv4 address stay unchanged.

Source code and build helpers are under the MIT license. The compiled static
binary also includes the C library and compiler runtime under their respective
licenses supplied with the platform's toolchain.
