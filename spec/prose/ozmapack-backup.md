# Directory backup and data transfer

`org.ozma.backup/1` is a complete snapshot of a POSIX directory. The final
`backup:root` binding commits to the entry count, ordinary permission bits and
nanosecond modification time. Each `entry:RELATIVE_PATH` is a native `file`,
`directory` or `symlink` binding. A symlink contains its original target bytes.
Hard-linked regular files have the first encountered path as their group ID.
An empty tree still has a root. Intermediate generations are incomplete.

Take backups from a quiescent tree or filesystem snapshot. The writer checks
individual entry changes but cannot freeze an active filesystem. Use UTF-8
names without backslashes and within the SDK identifier limit. Special files
fail the backup. All hidden files and nested mount contents are included.
Ownership, ACLs, extended attributes, privileged mode bits, sparse allocation
and filesystem snapshots are outside this profile. Protect backups as sensitive
data. A reflink on the same device is not an independent disaster recovery copy.

Recovery verifies an externally selected head, restores into a private staging
directory, then publishes with Linux `renameat2(RENAME_NOREPLACE)`. Independent
restores split hard links unless requested. Symlinks default to inert target
text; opt-in reconstruction rejects absolute targets and parent components.
Restored data can contain executable programs and repository configuration;
choose trusted sources, an isolated destination and adequate disk quotas.

Transfer is a compact OzmaPack image through EOF. `send` stages a standalone
catalog including all historical blocks. `receive` requires an expected head
and input byte budget and checks the image before publishing without overwrite.
Both sides need temporary storage. The head commits logical history; it is not
a signature or physical file checksum. Authenticate the head separately and use
a protected channel. Explicit package links stay external. The wire format
does not preserve physical block sharing or whole-image sealing. Use an exact
file copy for sealed images. This first version sends a full image each time.
