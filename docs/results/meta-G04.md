# G04 · Offline wire and codec layout checks

From the SDK root, use system Python with protobuf 6.33.6, `/usr/bin/protoc`
and `/usr/bin/clang` 18.1.3. Set `TMPDIR` to a writable build directory.

```sh
python3 -B -m unittest discover -s tools/tests -p 'test_sdk_proto*.py'
python3 -B -m unittest discover -s tools/tests -p 'test_sdk_codec_layout.py'
```

The 14-file descriptor inventory covered 123 messages and 574 fields. The
descriptor diff matches qualified message and field number. Replacing `minor`
with `patch` at tag 2 compiled in isolation; comparison flags the name change.
Name-only reservations leave numbers reusable. Presence checks distinguish
implicit scalars, explicit optional fields, oneof membership and repetition.
Changed file descriptors retain serialized evidence with unknown status even
when some changes are classified. Unsupported editions are rejected.

For both `bpfel` and `x86_64-linux-gnu`, independent C11 static assertions
confirmed four struct sizes, four alignments and 24 member offsets against
the layout index. Swapping `len` and `stream` exchanged offsets 16 and 20.
Aligning the encode context to 16 changed its alignment from 8 while its size
remained 32. Both mutations passed the header's own assertions; the comparator
detected both. Cross-target comparisons and incomplete records are refused.

Scope: compile-only facts for `spec/abi/ozma_codec_v1.h` and descriptor
snapshots supplied by the caller. A header digest change without a classified
layout difference still needs review. Typedef spelling alone cannot prove
semantic equivalence. No runtime, other target or compatibility qualification.
For rollback, withdraw these derived reports, restore the four tools and their
tests to the pre-G04 state at `d825fcf`, and reopen G04 and dependent checks.
