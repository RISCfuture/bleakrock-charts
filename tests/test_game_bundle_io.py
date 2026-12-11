import struct

import lz4.block
import pytest

from bleakrock_charts.game.bundle_io import Bundle

MEMBERS = {"CAB-one": b"first member bytes", "CAB-two.resS": bytes(range(200))}


def unityfs(members=MEMBERS, *, version=6, compress=False, listing_extra=b""):
    data = b"".join(members.values())
    packed, flag = (
        (lz4.block.compress(data, store_size=False), 2) if compress else (data, 0)
    )
    listing = bytearray(16)
    listing += struct.pack(">I", 1) + struct.pack(">IIH", len(data), len(packed), flag)
    listing += struct.pack(">I", len(members))
    pos = 0
    for name, body in members.items():
        listing += struct.pack(">QQI", pos, len(body), 0) + name.encode() + b"\0"
        pos += len(body)
    listing += listing_extra
    head = b"UnityFS\0" + struct.pack(">I", version) + b"5.x.x\0" + b"2022.3.1f1\0"
    size_offset = len(head)
    head += struct.pack(">QIII", 0, len(listing), len(listing), 0)
    if version >= 7:
        head += b"\0" * (-len(head) % 16)
    blob = bytearray(head + listing + packed)
    struct.pack_into(">Q", blob, size_offset, len(blob))
    return bytes(blob), len(head) + len(listing)


@pytest.mark.parametrize("version", [6, 7])
@pytest.mark.parametrize("compress", [False, True])
def test_reads_members_across_layouts(tmp_path, version, compress):
    blob, _ = unityfs(version=version, compress=compress)
    path = tmp_path / "x.bundle"
    path.write_bytes(blob)
    bundle = Bundle(path)
    assert set(bundle.members) == set(MEMBERS)
    for name, body in MEMBERS.items():
        assert bundle.read(name) == body
    assert bundle.read("CAB-two.resS", 10, 5) == MEMBERS["CAB-two.resS"][10:15]


def test_every_truncated_header_is_a_value_error(tmp_path):
    blob, header_end = unityfs()
    path = tmp_path / "cut.bundle"
    for cut in range(header_end):
        path.write_bytes(blob[:cut])
        with pytest.raises(ValueError, match="Cannot read UnityFS bundle"):
            Bundle(path)


def test_rejects_other_files_and_inconsistent_listing(tmp_path):
    path = tmp_path / "other.bundle"
    path.write_bytes(b"UnityWeb\0" + bytes(64))
    with pytest.raises(ValueError, match="not a UnityFS bundle"):
        Bundle(path)
    blob, _ = unityfs({"CAB-one": b"abc"})
    # Point the member past the end of the only data block.
    blob = blob.replace(struct.pack(">QQI", 0, 3, 0), struct.pack(">QQI", 0, 9, 0))
    path.write_bytes(blob)
    with pytest.raises(ValueError, match="extends beyond the data blocks"):
        Bundle(path)


@pytest.mark.parametrize("compress", [False, True])
def test_truncated_data_block_and_missing_member(tmp_path, compress):
    blob, header_end = unityfs(compress=compress)
    path = tmp_path / "short.bundle"
    path.write_bytes(blob[: header_end + 7])
    bundle = Bundle(path)
    with pytest.raises(ValueError, match="short.bundle.*(Truncated|Corrupt)"):
        bundle.read("CAB-two.resS")
    with pytest.raises(ValueError, match="has no member CAB-three"):
        bundle.read("CAB-three")
    with pytest.raises(ValueError, match="Read outside"):
        bundle.read("CAB-one", 5, 100)
