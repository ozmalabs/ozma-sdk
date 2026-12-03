# Device IR, HAL, and Firmware Core

## Purpose and layers

This specification defines how a portable Device IR feature becomes part of a
working Ozma firmware image. It is an interface contract; the SDK contains no
runtime implementation.

1. **Device IR describes hardware.** It records device identity, physical
   bindings, bounded operations, provenance, and the capabilities a feature
   provides or requires.
2. **The Ozma HAL makes capabilities executable.** A target HAL binds logical
   resources to physical buses/peripherals, enforces its allowlists and
   resource limits, and implements only the capabilities it declares.
3. **Ozma Core composes a node.** Core validates the selected HAL and feature
   modules, provides lifecycle and scheduling, and exposes each module only
   the capabilities assigned to it.

The controller/node `ozma-component` native plugin ABI is unrelated and must
not be used as the MCU firmware module ABI.

## Composition manifest

A build input names one Core, one target HAL, and an ordered set of feature
modules. The versioned manifest binds:

- target family and exact target model;
- Core identity, version, Core ABI, and SHA-256 digest of the Core payload;
- HAL identity, version, target family/model, HAL ABI, SHA-256 payload digest,
  and declared capability identifiers;
- each module's stable ID, version, format, digest, and required capabilities;
- Device IR runtime ABI for portable IR modules;
- for a native lowering: source IR digest, compiler identity/version, target
  family/model, runtime ABI, and capability set.

The Core, HAL, and module payload digests are required and are checked against
the exact bytes supplied to the builder. The HAL target must match the
manifest target. Each module's required
capabilities must be a subset of the HAL capabilities and the assignment's
granted capabilities. Native lowering metadata must match the selected target
and runtime ABI, and its source digest must resolve to the validated Device IR
input. The build output digest and size are then bound by the signed firmware
release contract.

The manifest is structured data. It cannot contain shell commands, arbitrary
tool arguments, filesystem paths, or a request to widen operator hardware
allowlists. Toolchain invocation belongs to a registered target builder.

## Module formats and execution

`ozma_ir` is the canonical portable feature format. The SDK manifest and the
reference Core validate its digest, ABI, target provenance, and capability
subset. The runtime repository also provides `OzmaIrFeatureModule`, a bounded
reference adapter that validates a DeviceSpec and executes init/sample through
the typed HAL ABI. Its current qualification is one simulated BME280 I2C path,
where values and ordered bus trace match the existing Device IR executor. The
adapter rejects controls and operations outside the implemented ABI subset
before HAL calls. This is a reference slice, not general target support; native
lowering and MCU execution remain unimplemented.

Module-to-HAL calls use the versioned
[`Device HAL request/result v1 schema`](../schemas/device/device-hal-request-v1.schema.json).
Every request carries ABI version, a logical binding ID, the exact required
capability, a deadline, and a typed operation. It never carries a physical
path. The target HAL maps the logical binding to its operator-provisioned
resource and enforces physical allowlists. Operations cover bounded I2C, SPI,
UART, GPIO, ADC, PWM, CAN send, 1-Wire temperature, Type-C reads, and delay.
The capability is derived from the operation kind and must match exactly;
Core's per-module capability view checks it before dispatch. Unknown fields,
invalid envelopes, mismatched operation/capability pairs, and requests outside
the per-operation byte, address, count, or deadline bounds are rejected before
the target HAL is called. Results use typed unit, boolean, integer, or bounded
byte values.

`native_lowering` is a target-specific optimization of a named Device IR
source. It is accepted only when its provenance is complete, its target and
runtime ABI match, and it passes the same observable conformance vectors as
the reference IR path. A native module does not gain capabilities by being
compiled. Hand-authored native modules are a separate trust class and are
outside the portable Device IR guarantee.

Core validates the entire composition before running module initialization.
It rejects duplicate module IDs, missing capabilities, ABI/target mismatches,
invalid digests, and resource-budget overflow before any module can access the
HAL. Modules initialize in manifest order. A module failure is reported with
its ID and lifecycle stage; Core does not silently mark the node healthy.
Scheduling, concurrency, and rollback policies are target-profile contracts
and must be declared by the Core profile rather than inferred from this
manifest.

## Conformance

The SDK conformance suite defines shared inputs and observable outputs for:

- manifest parsing, canonical digesting, and duplicate-ID rejection;
- target, Core ABI, HAL ABI, and Device IR ABI mismatch rejection;
- capability subset enforcement before HAL calls;
- equivalent outputs and HAL call traces for reference IR and native lowering;
- bounded operation, memory, module-count, and aggregate image limits;
- Device HAL v1 request/result round trips, unknown-field rejection, capability
  mismatch rejection, and oversized input/result handling;
- module initialization failure and recovery-required reporting.

Each runtime and compiler records the suite revision and results. Passing the
suite establishes contract compatibility only; it does not qualify electrical
behavior, timing, radio performance, bootloaders, or a physical target.

## Licensing and implementation boundary

This MIT SDK owns the contract, schemas, examples, and language-neutral test
vectors. The executable reference Core is implemented in the Ozma runtime
repository under that repository's runtime license. The reference Core must
consume the SDK contract without copying or relicensing the existing AGPL
Device IR executor. A future separately licensed reference implementation
requires an explicit licensing and governance change.
