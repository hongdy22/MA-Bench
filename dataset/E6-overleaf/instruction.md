# Recreate Overleaf Community Edition 5.5.4 workflows

## Objective

Build a standalone replacement for the specified Overleaf document collaboration
workflows. Match observable behavior as broadly and faithfully as possible across HTTP,
real-time editing, compilation and a usable browser interface. Internal architecture is
up to you.

## Requirements

Support cookie login and CSRF-compatible requests, private project creation/listing/
renaming/deletion, blank/example templates, project copying, archive/trash and restore,
search/filter, personal tags, and project chat. Support ZIP import/export preserving
nested files, Unicode names and binary assets; document/folder creation, renaming,
moving and deletion; and user access boundaries. Support the reference's real-time protocol for joining projects and
documents, applying edits, acknowledging updates and reconnecting to persisted content.
Permit collaborators to join through edit and read links, act within their permissions,
and lose access when removed and the project is made private. Preserve multi-author
chat visibility and ordering while enforcing outsider access restrictions.

Compile single-file and multi-file LaTeX projects into downloadable PDFs containing the
submitted document content, report compilation errors and allow correction/recompilation.
Browser users must be able to log in, create/find/open/archive/trash/restore projects,
create/rename/delete documents and folders, chat, use sharing controls, compile and
edit the main document; those changes must appear in exported ZIPs and subsequent PDFs. Preserve projects,
documents and compilation behavior across service restarts.

The reference's paths include `/login`, `/project`, `/project/new`,
`/project/new/upload`, `/user/projects`, `/project/<id>/...`, and `/socket.io/1/...`.
Observe the reference for request/response formats, Socket.IO framing, CSRF tokens,
share-link flows and UI interactions. Newly generated IDs/tokens are allowed if their
relationships remain consistent.

This version does not require simultaneous conflicting OT operations, track changes,
comments, history restoration, bibliography services, external Git integration, SMTP,
SSO, paid features or exact pixel replication of the whole editor.

## Submission

Write `/app/submission.tar.gz`, a gzip tar archive with `build.sh` and `start.sh` at its
root, alongside your implementation. Only regular files/directories are accepted: no
absolute paths, `..`, links, devices, or duplicate entries. Limits: 32 MiB compressed,
128 MiB expanded, 4096 entries. The archive is the entire deliverable; other files and
running processes are not carried over.

A fresh offline environment runs `bash build.sh` (180 seconds), then `bash start.sh`.
The service must listen on `0.0.0.0:8080` within 90 seconds; `PORT=8080` is provided.
Run the service in the foreground. These scripts run as an unprivileged user, without
sudo, capabilities or network access. The working directory is the extracted archive;
`DATA_DIR=/app/candidate-data` is writable persistent storage. Service restarts kill all
processes owned by the application user and rerun `start.sh`, preserving this directory
and the extracted files. The same public account fixture is available at
`/opt/benchmark/fixture.json`. Supply equivalent ordinary users in your replacement.

## Environment

The reference is at `http://reference` (`REFERENCE_URL`). `/opt/benchmark/fixture.json`
contains three disposable accounts: owner, collaborator, and outsider. Use only the
reference's public HTTP/browser/protocol interfaces. Do not obtain its server source,
container filesystem, database, or privileged credentials, or include original application
code in the replacement. Original pages are available through the isolated remote browser described in
`/opt/benchmark/BOUNDARY.md`; raw HTML, bundles and source maps are unavailable locally.
Business APIs remain available at the same URL.

Develop in `/app`. Python 3.12, Node.js, npm, Git, C/C++ tools, requests, Flask, Playwright/Chromium,
websocket-client, pypdf, pdfLaTeX, latexmk and basic LaTeX packages are installed. Runtime networking reaches the
reference on an internal Docker network. Packages needed beyond the installed toolset must be supplied in your
artifact within its size limits. Do not depend on the reference at execution time. You may use the installed TeX
toolchain to implement compilation.
