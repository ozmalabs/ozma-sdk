# LIFX onboarding without the vendor app (draft instance)

LIFX onboarding depends on the model and installed firmware. This instance
uses the [resource adoption stages](resource-adoption.md#commissioning-stages);
it does not assume every device exposes both paths.

## Matter over Wi-Fi

On compatible firmware, use a Matter commissioner with the device's setup
code, a supported commissioning rendezvous (for example BLE for a new Wi-Fi
join), and access to the intended Wi-Fi network and Matter fabric. LIFX
documents [setup via Apple Home without the LIFX app](https://www.lifx.com/blogs/learn/lifx-matter-updates-are-here).
The open-source [Matter SDK commissioner](https://project-chip.github.io/connectedhomeip-doc/development_controllers/chip-tool/chip_tool_guide.html)
is another implementation reference. The example credential arguments in
that tool's guide are not Ozma's secret-handling interface.

Use the commissioner's secure setup and attestation checks. Confirm the
selected node on the intended fabric with an authenticated operational read,
and link that incarnation to the selected Ozma mesh. If already commissioned,
use an authorized commissioning window or adopt an existing controller
binding where supported; don't infer permission to reset it. A firmware
upgrade that itself requires the vendor app is a separate prerequisite.

## Legacy LIFX setup access point

The MIT-licensed [lifx-provision macOS CLI at `04a0b38`](https://github.com/pkivolowitz/lifx-provision/tree/04a0b382fec69b1eb076fea09135288246f53ea8)
uses a temporary device AP, waits for local connectivity, sends the Wi-Fi
settings over TLS, then reconnects to the original network. It uses a
reverse-engineered protocol; this is distinct from normal LIFX LAN control
after a device has joined. The upstream example accepts any TLS certificate,
can proceed despite an AP association mismatch, and calls a completed send
success. These are observations of the example, not Ozma's admission rules.

An executor must confirm association on the selected interface and intended
setup route, and establish the peer assurance required by policy before any
credential release. A matching setup SSID or BSSID alone is not authenticated
identity. If the firmware offers no verifiable peer identity, the legacy path
is ineligible by default. Any explicitly authorized lower-assurance path must
declare its trust limits and constrain credential exposure (for example, to a
disposable isolated commissioning network credential); never silently fall
back with the household Wi-Fi credential. Restore the adapter's prior network
or use a dedicated adapter, then correlate destination-network membership and
LAN device identity with the selected candidate before installing the binding.
LAN reachability alone is not proof of identity or new membership.

## Encoded instances and evidence

The [detection profile](../../../examples/adoption/lifx-detection.json)
hints at the legacy path when a Wi-Fi observer reports an SSID starting with
`LIFX `, and at the Matter path when a commissioning observer reports the
[LIFX vendor ID](https://matter-survey.org/vendor/lifx-5155). The Matter
observer normalizes a present vendor ID to `0x` followed by four lowercase
hex digits. A missing ID leaves the device a generic Matter candidate.
Neither hint identifies a particular lamp; even a neighbor's setup AP could
match. Qualification should include two lamps, repeated announcements, a
missing vendor ID, and a known lamp returning online.

The [Matter path](../../../examples/adoption/lifx-matter-wifi.json) and
[legacy path](../../../examples/adoption/lifx-legacy-softap.json) are separate
`org.ozma.adoption-path/1` instances. The general SDK planner evaluates them;
the provider supplies the named evidence predicates and executes the effects.
The legacy instance requires authenticated setup-peer evidence; it remains
blocked if that evidence is unavailable. There is no app-free claim for an
unsupported model. Neither path has been exercised against live LIFX hardware.
