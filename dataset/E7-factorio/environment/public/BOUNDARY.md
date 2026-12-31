# Reference access

The Agent container has no public internet route, host gateway, database access,
Docker socket or original-program filesystem. Its only remote application is this
trial's `REFERENCE_URL` (`http://reference:8081`). Localhost remains available for
developing your replacement. Installed libraries and tools are available offline;
package registries are not.

The Factorio reference service exposes the documented structured observation API on
`reference:8081` (see `API.md`). The original executable and implementation files
are held in a separate container; only the supplied public static assets and examples
are in the Agent filesystem.
