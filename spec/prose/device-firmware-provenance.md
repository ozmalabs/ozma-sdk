# Device firmware provenance

Device IR may include an optional `firmware` object describing ways to write
known firmware builds, update methods exposed by those builds, and transitions
between versions. This object is a knowledge ledger, not an executable command
plan. It neither authorizes hardware access nor makes a flashing method
mandatory. Devices with no known route and multiple alternative OTA routes are
both valid.

`flash_methods` use a common extensible vocabulary (`usb_dfu`,
`serial_bootloader`, `network_ota`, `vendor_ota`, `removable_media`,
`uart_console`, `in_circuit_spi`, `in_circuit_swd_jtag`, `emmc_isp`, `chip_off`,
`chip_replace`) plus an open string namespace for future and device-specific
methods. A method documents access requirements, identity assurance, recovery,
and references. Never infer a measured identity or recovery path from the
method name.

`builds` distinguish known images by stable local `id`, version, publisher,
optional digests, security notes/advisories, methods that can write the build,
and update mechanisms it offers. For Ozma builds, `signing` records the
publisher key ID, release ID, and SHA-256 digest of the signed firmware
manifest. That manifest binds core, target HAL, and module artifact digests;
the method ID is also included in the signed update release. These fields
record provenance and do not replace signature verification.

`transitions` are version-specific edges. They may be `supported`, `blocked`,
or `unknown`; a blocked edge needs an explanatory note. A supported edge must
name a method and the destination build must list that method in
`writable_by`. This allows planning routes from an installed vendor build to
an Ozma build without assuming that the same bootloader or OTA route works for
every version.

The validator rejects duplicate IDs and unresolved build/method references.
`firmware_warnings` reports Ozma builds with no listed OTA update method, but
does not reject them: wired, in-circuit, chip-off, or other recovery routes can
still be valid. A project SHOULD provide an OTA path whenever the target and
security model permit one.
