"""Isolated parser. stdin: one optional key line and original bytes; no file paths."""
import io
import logging
import sys

MAX_BYTES = 8 * 1024 * 1024
MAX_PAGES = 64


class Protected(Exception):
    pass


class Limit(Exception):
    pass


class LimitedBuffer(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_BYTES:
            raise Limit
        return super().write(data)


def process():
    if sys.platform.startswith('linux'):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (4, 5))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import WrongPasswordError

    key = sys.stdin.buffer.readline(14).rstrip(b'\n')
    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return 4
    if not raw.startswith(b'%PDF-'):
        return 5

    class Reader(PdfReader):
        # pypdf 6.3 otherwise tries the empty password implicitly in __init__.
        def _handle_encryption(self, password):
            if not key:
                raise Protected
            super()._handle_encryption(key)

    try:
        reader = Reader(io.BytesIO(raw), strict=True)
        pages = reader.root_object['/Pages']
        if not 0 < pages['/Count'] <= MAX_PAGES or not 0 < len(reader.pages) <= MAX_PAGES:
            raise Limit
        for page in reader.pages:
            if page.get('/Type') != '/Page' or not (page.mediabox.width > 0 and page.mediabox.height > 0):
                return 3
        if reader.is_encrypted:
            # Preserve page content, forms and appearances. This processing copy
            # is not signature evidence; the private original remains untouched.
            writer = PdfWriter(clone_from=reader)
            with LimitedBuffer() as out:
                writer.write(out)
                sys.stdout.buffer.write(out.getvalue())
        return 0
    except Protected:
        return 1
    except WrongPasswordError:
        return 2
    except (Limit, MemoryError, RecursionError):
        return 4


if __name__ == '__main__':
    try:
        status = process()
    except Exception:
        status = 3
    sys.exit(status)
