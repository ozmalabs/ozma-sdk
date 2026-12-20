# SPDX-License-Identifier: MIT
"""Optional Linux FUSE adapter for a fixed, read-only OzmaFS namespace."""

import errno
import os
from pathlib import Path
import stat
import time

from .ozmafs import namespace


def operations(entries, Operations, FuseOSError):
    files = {'/' + name: item for name, item in namespace(entries).items()}
    children = {'/': set()}
    for name in files:
        parent = '/'
        for part in name[1:].split('/'):
            children.setdefault(parent, set()).add(part)
            parent = parent.rstrip('/') + '/' + part
    stamp = int(time.time())

    class ReadOnly(Operations):
        def getattr(self, path, fh=None):
            if path not in files and path not in children:
                raise FuseOSError(errno.ENOENT)
            directory = path in children
            return dict(st_mode=(stat.S_IFDIR | 0o500) if directory else (stat.S_IFREG | 0o400),
                        st_nlink=2 if directory else 1, st_uid=os.getuid(), st_gid=os.getgid(),
                        st_size=0 if directory else files[path].size, st_mtime=stamp,
                        st_ctime=stamp, st_atime=stamp)

        def readdir(self, path, fh):
            if path not in children:
                raise FuseOSError(errno.ENOTDIR if path in files else errno.ENOENT)
            return ['.', '..', *sorted(children[path])]

        def open(self, path, flags):
            if flags & (os.O_ACCMODE | os.O_TRUNC | os.O_APPEND | os.O_CREAT):
                raise FuseOSError(errno.EROFS)
            if path not in files:
                raise FuseOSError(errno.EISDIR if path in children else errno.ENOENT)
            return 0

        def read(self, path, size, offset, fh):
            if path not in files:
                raise FuseOSError(errno.EISDIR if path in children else errno.ENOENT)
            try:
                return files[path].read(offset, size)
            except PermissionError:
                raise FuseOSError(errno.EACCES) from None
            except (OSError, ValueError):
                raise FuseOSError(errno.EIO) from None

        def write(self, path, data, offset, fh):
            raise FuseOSError(errno.EROFS)

    return ReadOnly()


def mount_readonly(mountpoint, entries):
    """Serve in the foreground. The provider must keep its points valid until unmount."""
    from fuse import FUSE, Operations, FuseOSError

    mount = Path(mountpoint)
    if mount.is_symlink() or not mount.is_dir() or any(mount.iterdir()):
        raise ValueError('provide an empty private directory')
    FUSE(operations(entries, Operations, FuseOSError), str(mount.resolve()), foreground=True,
         ro=True, default_permissions=True, nosuid=True, nodev=True, noexec=True,
         nothreads=True, fsname='ozmafs')
