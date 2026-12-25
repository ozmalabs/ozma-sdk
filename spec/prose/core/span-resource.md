# Device gauge observations — draft 1

Apply the [schema](../../schemas/core/span-resource-v1.schema.json) and the [base observation](span.md) checks. One observation identifies a single measurement at the declared graph boundary. A device is a scoped reference. Use different observation identities for simultaneous gauges. An absent reading is unknown. Preserve numeric precision as a decimal string and use a positive decimal nanosecond averaging window or null when unavailable or inapplicable.

Enforce the following numeric constraints after structural validation:

* `cpu.busy`, `gpu.busy`, `gpu.memory_busy`: 0 through 100 percent. CPU busy excludes idle, I/O wait and stolen time for Linux aggregate ticks; GPU busy and GPU memory activity follow the driver sampling window. Memory activity gives no transfer rate.
* `power.draw`: nonnegative watts. A single gauge does not establish energy used during an operation.
* `temperature`: degrees Celsius, at least -273.15.
* `memory.available`: unsigned 64-bit bytes. An OS estimate cannot grant allocation rights.

Device-wide samples cannot attribute usage to a workload using proximity in time alone. Use [counter pairs](span-hardware.md) for bandwidth. Retain driver, collector and accounting conventions with the deployment profile. The observation timestamp marks read completion and does not establish synchronization between devices.
