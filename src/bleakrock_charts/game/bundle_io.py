"""Read selected UnityFS members without inflating multi-gigabyte bundles."""

import bisect
import io
import lzma
import struct

import lz4.block
from UnityPy.files.SerializedFile import SerializedFile
from UnityPy.streams import EndianBinaryReader


def _unpack(stream, fmt):
    size = struct.calcsize(fmt)
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Truncated UnityFS data")
    return struct.unpack(fmt, data)


def _string(stream):
    result = bytearray()
    while True:
        char = stream.read(1)
        if char == b"\0":
            return result.decode("utf-8")
        if not char:
            raise ValueError("Unterminated UnityFS string")
        result.extend(char)


def _decompress(source, size, flags):
    codec = flags & 63
    try:
        if codec == 0:
            result = source
        elif codec in (2, 3):
            result = lz4.block.decompress(source, uncompressed_size=size)
        elif codec == 1:
            from UnityPy.helpers.CompressionHelper import decompress_lzma

            result = decompress_lzma(source)
        else:
            raise ValueError(f"Unsupported UnityFS compression type {codec}")
    except (lz4.block.LZ4BlockError, lzma.LZMAError, EOFError) as exc:
        raise ValueError(f"Corrupt or truncated UnityFS block: {exc}") from exc
    if len(result) != size:
        raise ValueError("Truncated UnityFS block")
    return result


class Bundle:
    def __init__(self, path):
        self.path = path
        try:
            self._read_header(path)
        except (ValueError, struct.error) as exc:
            raise ValueError(f"Cannot read UnityFS bundle {path}: {exc}") from exc

    def _read_header(self, path):
        with path.open("rb") as stream:
            if _string(stream) != "UnityFS":
                raise ValueError("not a UnityFS bundle")
            (version,) = _unpack(stream, ">I")
            _string(stream)
            _string(stream)
            size, packed, raw, flags = _unpack(stream, ">QIII")
            if version >= 7:
                stream.seek((stream.tell() + 15) & ~15)
            start = stream.tell()
            if flags & 128:
                if packed > size:
                    raise ValueError("block listing lies outside the file")
                stream.seek(size - packed)
            listing = io.BytesIO(_decompress(stream.read(packed), raw, flags))
            if not flags & 128:
                start = stream.tell()
            if flags & 512:
                start = (start + 15) & ~15
        listing.seek(16)
        (count,) = _unpack(listing, ">I")
        self.blocks = [_unpack(listing, ">IIH") for _ in range(count)]
        self.raw_offsets = [0]
        self.file_offsets = [start]
        for raw, packed, _ in self.blocks:
            self.raw_offsets.append(self.raw_offsets[-1] + raw)
            self.file_offsets.append(self.file_offsets[-1] + packed)
        (count,) = _unpack(listing, ">I")
        self.members = {}
        for _ in range(count):
            pos, length, _ = _unpack(listing, ">QQI")
            name = _string(listing)
            if pos + length > self.raw_offsets[-1]:
                raise ValueError(f"member {name} extends beyond the data blocks")
            self.members[name] = (pos, length)

    def read(self, name, offset=0, size=None):
        if name not in self.members:
            raise ValueError(f"{self.path.name} has no member {name}")
        base, length = self.members[name]
        if size is None:
            size = length - offset
        if offset < 0 or size < 0 or offset + size > length:
            raise ValueError(f"Read outside {name}")
        start = base + offset
        stop = start + size
        first = bisect.bisect_right(self.raw_offsets, start) - 1
        dest = io.BytesIO()
        with self.path.open("rb") as stream:
            stream.seek(self.file_offsets[first])
            i = first
            while self.raw_offsets[i] < stop:
                raw, packed, flag = self.blocks[i]
                try:
                    block = _decompress(stream.read(packed), raw, flag)
                except ValueError as exc:
                    raise ValueError(f"{self.path.name}: {exc}") from exc
                pos = self.raw_offsets[i]
                dest.write(memoryview(block)[max(0, start - pos) : stop - pos])
                i += 1
        return dest.getvalue()

    def serialized(self, name, whole=False):
        if whole:
            reader = EndianBinaryReader(self.read(name))
        else:
            reader = EndianBinaryReader(_MemberStream(self, name))
        return SerializedFile(reader, name=name)


class _MemberStream(io.RawIOBase):
    """Keep the frequently accessed object table in memory, fetch objects on demand."""

    def __init__(self, bundle, name):
        self.bundle = bundle
        self.name = name
        self.length = bundle.members[name][1]
        self.pos = 0
        header = bundle.read(name, 0, 48)
        (version,) = struct.unpack_from(">I", header, 8)
        if version < 22:
            raise ValueError(f"Unsupported Unity serialized file version {version}")
        (data_offset,) = struct.unpack_from(">Q", header, 32)
        self.prefix = io.BytesIO(bundle.read(name, 0, data_offset))
        self.prefix_size = data_offset

    def seek(self, offset, whence=0):
        self.pos = (0, self.pos, self.length)[whence] + offset
        return self.pos

    def tell(self):
        return self.pos

    def read(self, size=-1):
        if size < 0:
            size = self.length - self.pos
        size = min(size, self.length - self.pos)
        if self.pos + size <= self.prefix_size:
            self.prefix.seek(self.pos)
            data = self.prefix.read(size)
        else:
            data = self.bundle.read(self.name, self.pos, size)
        self.pos += len(data)
        return data
