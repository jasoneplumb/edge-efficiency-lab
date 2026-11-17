"""A fake /sys that counts the writes it receives (issue #54), for the tests of trial.py and snapshot.py.

It stands under `os.open`, `os.write` and `os.close` for paths below one
directory, as the fake kernel in test_suspend.py does for /sys/power (#52).
One `os.write` from a script is one entry in `log`, refused or not. What the
write then does is the test's: `receive(path, text)` may raise, ignore it or
change the tree, and by default the file's content is replaced, as a sysfs
attribute's value is. A refusal is raised as `refusal(configured)`, a new
exception each time (issue #59). Paths outside the directory, and descriptors this fake
did not hand out, go to the real `os`.

`buffered_write` is the write the two scripts used to make, `Path.write_text`:
Python's own buffered objects, left as they are, over this fake's unbuffered
file. What they do with a refused write is Python's, not imitated here.

Nothing here is a kernel. Whether any attribute these scripts write is ever
refused on the UNO Q is not known.
"""
import contextlib
import io
import os
import pathlib
from unittest import mock

_open, _write, _close = os.open, os.write, os.close


class FakeSysfs:
    FIRST_FD = 1_000_000  # far above any descriptor the test process holds

    def __init__(self, root, receive=None):
        self.root = pathlib.Path(root)
        self.receive = receive or self.replace
        self.log = []  # every write(2) received, refused ones included: (path relative to the root, text)
        self.fds = {}  # the descriptors a script holds open: number -> path
        self.next_fd = self.FIRST_FD

    @staticmethod
    def replace(path, text):
        pathlib.Path(path).write_text(text)

    @staticmethod
    def refusal(configured):
        """A new exception for each refused write, as each failed write(2) is. One object raised at a buffered
        writer's flush and again at its close becomes its own __context__, and Python before 3.11 then never
        returns from the next raise (issue #59, D40)."""
        return type(configured)(*configured.args)

    def rel(self, path):
        return pathlib.Path(path).relative_to(self.root).as_posix()

    def count(self, rel):
        """How many writes to that file the fake received, refused ones included."""
        return sum(1 for name, _ in self.log if name == rel)

    def kernel_write(self, path, text):
        self.log.append((self.rel(path), text))
        self.receive(path, text)

    def os_open(self, path, flags, *args, **kwargs):
        path = pathlib.Path(path)
        if self.root not in path.parents:
            return _open(path, flags, *args, **kwargs)
        if flags != os.O_WRONLY:
            # O_CREAT would make a file the kernel does not offer; nothing is read through a descriptor.
            raise AssertionError('unexpected flags opening %s: %#o' % (path, flags))
        if not path.exists():
            raise FileNotFoundError(2, 'No such file or directory', str(path))
        self.next_fd += 1
        self.fds[self.next_fd] = path
        return self.next_fd

    def os_write(self, fd, data):
        """One call is one write(2), and the fake sees it at once."""
        if fd not in self.fds:
            return _write(fd, data)
        if not isinstance(data, bytes):
            raise TypeError("a bytes-like object is required, not '%s'" % type(data).__name__)
        self.kernel_write(self.fds[fd], data.decode())
        return len(data)

    def os_close(self, fd):
        if fd not in self.fds:
            return _close(fd)
        del self.fds[fd]

    @contextlib.contextmanager
    def under(self, module):
        """Put this fake under the `os` a script's module uses, for the length of the block."""
        with mock.patch.object(module.os, 'open', self.os_open), \
                mock.patch.object(module.os, 'write', self.os_write), \
                mock.patch.object(module.os, 'close', self.os_close):
            yield self

    def buffered_write(fake, path, text):
        """`Path(path).write_text(text)` with this fake as the file: the objects open(path, 'w') builds."""
        class SysfsFile(io.RawIOBase):
            def writable(self):
                return True

            def write(self, data):
                fake.kernel_write(path, bytes(data).decode())
                return len(data)

        with io.TextIOWrapper(io.BufferedWriter(SysfsFile()), encoding='utf-8') as f:
            return f.write(text)
