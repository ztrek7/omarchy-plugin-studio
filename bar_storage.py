"""File operations for the Linux shell.json editor."""
from contextlib import contextmanager
import ctypes
import errno
import os
from pathlib import Path
import secrets
import stat

DIRECTORY = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
RECOVERY = ".plugin-studio-recovery"


@contextmanager
def directory(path, *, create=False, private=False, within=None):
    """Pin each component before descending. Never traverse user-supplied links."""
    if ".." in path.parts or (within is None and not path.is_absolute()) or (
            within is not None and (path.is_absolute() or len(path.parts) != 1)):
        raise ValueError("A safe absolute directory is required.")
    fd = os.open("/", DIRECTORY) if within is None else os.dup(within)
    try:
        for component in (path.parts[1:] if within is None else path.parts):
            try:
                child = os.open(component, DIRECTORY, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(component, 0o700, dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    pass
                child = os.open(component, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            sticky_root = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
            if info.st_uid not in (0, os.getuid()) or (info.st_mode & 0o022 and not sticky_root):
                raise ValueError("Unsafe directory in the shell configuration or recovery path.")
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & (0o077 if private else 0o022):
            raise ValueError(f"Check ownership and permissions of {path}.")
        yield fd
    finally:
        os.close(fd)


def identity(info):
    # Rename changes ctime even when the contents stay the same.
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_size, info.st_mtime_ns)


def read_entry(parent, name, expected=None):
    # Inspect the inode before opening it for I/O (a replacement might be a FIFO or device).
    pin = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    try:
        before = os.fstat(pin)
        if not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_nlink != 1:
            raise ValueError("Expected a regular, singly linked shell configuration owned by your account.")
        if before.st_mode & 0o022:
            raise ValueError("The shell configuration must not be writable by other accounts.")
        # This kernel-generated link refers to our pinned, verified regular file.
        with open(f"/proc/self/fd/{pin}", "rb") as stream:
            if expected is not None:
                os.fsync(stream.fileno())
                if identity(before) != expected:
                    raise ValueError("The displaced file differs from the reviewed original.")
            raw = stream.read()
        after = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if identity(before) != identity(after) or before.st_ctime_ns != after.st_ctime_ns:
            raise ValueError("The shell configuration changed while it was being read.")
        return raw, identity(before)
    finally:
        os.close(pin)


def read_path(path, expected=None):
    with directory(path.parent, private=expected is not None) as parent:
        return read_entry(parent, path.name, expected)


def write_copy(parent, name, data):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
        stamp = identity(os.fstat(stream.fileno()))
    os.fsync(parent)
    return stamp


def backup(raw, effective):
    folder = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "plugin-studio/bar-backups"
    name = ("inherited-" if raw is None else "shell-") + secrets.token_hex(16) + ".json"
    with directory(folder, create=True, private=True) as parent:
        pending = "." + name + ".part"
        write_copy(parent, pending, effective if raw is None else raw)
        os.link(pending, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        os.unlink(pending, dir_fd=parent)
        os.fsync(parent)
    return folder / name


def exchange(stage, name, parent, target):
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as exc:
        raise OSError(errno.ENOSYS, "Atomic file exchange is unavailable") from exc
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(stage, os.fsencode(name), parent, os.fsencode(target), 2) != 0:  # RENAME_EXCHANGE
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))


def install(path, data, raw, expected, saved):
    folder = path.parent / RECOVERY
    name = saved.name  # Pair the retained inode with its independent pre-save backup.
    slot = folder / name
    with directory(path.parent, create=raw is None) as parent, directory(
            Path(RECOVERY), within=parent, create=True, private=True) as stage:
        published = write_copy(stage, name, data)
        if raw is None:
            try:
                os.link(name, path.name, src_dir_fd=stage, dst_dir_fd=parent, follow_symlinks=False)
                os.unlink(name, dir_fd=stage)
                os.fsync(parent)
                os.fsync(stage)
            except OSError as exc:
                raise ValueError(f"Could not confirm exclusive creation of {path}. Inspect it and the backup at {saved}.") from exc
            return published, None

        # Last cheap check catches changes since the IPC/backup round trip. Only the
        # exchange itself can capture a file substituted after this check.
        current = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if identity(current) != expected or current.st_nlink != 1:
            os.unlink(name, dir_fd=stage)
            raise ValueError(f"Configuration changed. Reload and inspect the backup at {saved}.")
        try:
            exchange(stage, name, parent, path.name)
            # Never unlink, rename back or auto-expire this slot after entering
            # exchange. An editor may still be writing the displaced inode.
            os.fsync(stage)
            os.fsync(parent)
        except OSError as exc:
            raise ValueError(f"Could not confirm atomic exchange ({exc.strerror}). Inspect {path} and {slot}. "
                             f"Pre-save backup: {saved}") from exc
    return published, slot


def verify_displaced(slot, raw, expected, saved):
    if slot is None:
        return
    try:
        if read_path(slot, expected) == (raw, expected):
            return
    except (ValueError, OSError):
        pass
    raise ValueError("Save conflict: shell.json was exchanged, but its displaced entry changed or could not be verified. "
                     f"Inspect the current shell.json and retained entry at {slot}. Pre-save backup: {saved}")
