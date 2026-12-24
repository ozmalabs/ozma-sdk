// SPDX-License-Identifier: MIT
import { emitSpan, spanKey, validateSpanCapture, type SpanObservation } from "@ozma/sdk";

// Synthetic worker: a failed conversion is retried, then verified.
const journey: SpanObservation[] = [];
function step(edge: string, purpose: SpanObservation["purpose"], phase: SpanObservation["phase"], attempt: string) {
  const previous = journey.at(-1);
  const time = 1780000000000000001n + BigInt(journey.length) * 1000n;
  journey.push({
    schema: "org.ozma.span/1", source: "ts-worker", epoch: "boot7", id: `s${journey.length + 1}`,
    occurrence: "job42", attempt, graph: { owner: "pipeline", id: "convert", revision: "r3" },
    edge, direction: "forward", purpose, phase, basis: "declared", actor: "worker",
    time_ns: String(time), observed_ns: String(time + 9n), coverage: "partial",
    predecessors: previous ? [spanKey(previous)] : [],
  });
}
step("convert", "transformation", "started", "try1");
step("convert", "transformation", "failed", "try1");
step("reset", "recovery", "completed", "try1");
step("convert", "transformation", "started", "try2");
step("convert", "transformation", "completed", "try2");
step("check", "verification", "completed", "try2");
console.log(`[\n${validateSpanCapture(journey).map(emitSpan).join(",\n")}\n]`);
