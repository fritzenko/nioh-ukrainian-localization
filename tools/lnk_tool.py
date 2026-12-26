#!/usr/bin/env python3
"""
Nioh: Complete Edition K300 (.lnk) archive & load_inf (.bin) utility.

Supports reading, modifying, repacking, and byte-exact round-trip verification
of uncompressed K300 archives (such as archive_05.lnk and archive_19.lnk) and
their companion load_inf_XX.bin size index files.
"""

from __future__ import annotations

import hashlib
import os
import struct
import sys
from typing import Dict, List, Tuple


LNK_HEADER_FMT = "<4sIQQQ"
LNK_ENTRY_FMT = "<QQQQ"
LOAD_INF_REC_FMT = "<III"


def align_up(value: int, alignment: int) -> int:
    return (value + alignment - 1) & ~(alignment - 1)


class LnkArchive:
    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as f:
            raw_hdr = f.read(32)
            self.magic, self.zero, self.file_count, self.archive_size, self.align = struct.unpack(
                LNK_HEADER_FMT, raw_hdr
            )
            if self.magic != b"K300":
                raise ValueError(f"Unsupported archive magic {self.magic!r} in {path}")
            self.entries: List[Tuple[int, int, int, int]] = [
                struct.unpack(LNK_ENTRY_FMT, f.read(32)) for _ in range(self.file_count)
            ]

    def read_entry(self, index: int) -> bytes:
        off, zsz, sz, flag = self.entries[index]
        if flag != 0:
            raise NotImplementedError(
                f"Compressed entry {index} (flag={flag}) is not supported by this tool"
            )
        with open(self.path, "rb") as f:
            f.seek(off)
            return f.read(sz)

    def read_all(self) -> List[bytes]:
        out: List[bytes] = []
        with open(self.path, "rb") as f:
            for idx, (off, zsz, sz, flag) in enumerate(self.entries):
                if flag != 0:
                    raise NotImplementedError(f"Compressed entry {idx} (flag={flag})")
                f.seek(off)
                out.append(f.read(sz))
        return out

    def repack(
        self,
        out_lnk_path: str,
        replacements: Dict[int, bytes],
        orig_load_inf_path: str | None = None,
        out_load_inf_path: str | None = None,
    ) -> List[int]:
        """Write a new K300 archive with selected entry indices replaced, and optionally update load_inf."""
        items = self.read_all()
        for idx, blob in replacements.items():
            if not (0 <= idx < len(items)):
                raise IndexError(f"Entry index {idx} out of range (0..{len(items) - 1})")
            items[idx] = blob

        align = self.align
        table_end = 32 + len(items) * 32
        cur = align_up(table_end, align)

        new_entries: List[Tuple[int, int, int, int]] = []
        for blob in items:
            sz = len(blob)
            new_entries.append((cur, sz, sz, 0))
            cur = align_up(cur + sz, align)

        total_size = cur
        os.makedirs(os.path.dirname(os.path.abspath(out_lnk_path)), exist_ok=True)
        with open(out_lnk_path, "wb") as f:
            f.write(
                struct.pack(
                    LNK_HEADER_FMT,
                    b"K300",
                    self.zero,
                    len(items),
                    total_size,
                    align,
                )
            )
            for entry in new_entries:
                f.write(struct.pack(LNK_ENTRY_FMT, *entry))
            # Pad header table to first entry offset
            pos = f.tell()
            if new_entries and pos < new_entries[0][0]:
                f.write(b"\x00" * (new_entries[0][0] - pos))
            for (off, _, sz, _), blob in zip(new_entries, items):
                assert f.tell() == off, f"Offset mismatch: {f.tell()} != {off}"
                f.write(blob)
                pad_end = align_up(off + sz, align)
                if pad_end > off + sz:
                    f.write(b"\x00" * (pad_end - (off + sz)))
            assert f.tell() == total_size, f"Final size mismatch: {f.tell()} != {total_size}"

        sizes = [len(b) for b in items]
        if orig_load_inf_path and out_load_inf_path:
            update_load_inf(orig_load_inf_path, out_load_inf_path, sizes)
        return sizes


def update_load_inf(orig_path: str, out_path: str, new_sizes: List[int]) -> None:
    with open(orig_path, "rb") as f:
        data = f.read()
    count = struct.unpack_from("<I", data, 0)[0]
    if count != len(new_sizes):
        raise ValueError(f"load_inf count ({count}) != archive entries ({len(new_sizes)})")

    out = bytearray(struct.pack("<I", count))
    for i in range(count):
        rec_idx, _old_size, flags = struct.unpack_from(LOAD_INF_REC_FMT, data, 4 + i * 12)
        if rec_idx != i:
            raise ValueError(f"Unexpected load_inf record index {rec_idx} at position {i}")
        out.extend(struct.pack(LOAD_INF_REC_FMT, rec_idx, new_sizes[i], flags))

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(out)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_roundtrip(backup_dir: str, temp_dir: str) -> None:
    for num in ("05", "19"):
        src_lnk = os.path.join(backup_dir, "archive", f"archive_{num}.lnk")
        src_inf = os.path.join(backup_dir, "archive", f"load_inf_{num}.bin")
        dst_lnk = os.path.join(temp_dir, f"_verify_archive_{num}.lnk")
        dst_inf = os.path.join(temp_dir, f"_verify_load_inf_{num}.bin")

        arc = LnkArchive(src_lnk)
        arc.repack(dst_lnk, {}, src_inf, dst_inf)

        h1, h2 = sha256_file(src_lnk), sha256_file(dst_lnk)
        i1, i2 = sha256_file(src_inf), sha256_file(dst_inf)
        os.remove(dst_lnk)
        os.remove(dst_inf)

        assert h1 == h2, f"archive_{num}.lnk round-trip mismatch!"
        assert i1 == i2, f"load_inf_{num}.bin round-trip mismatch!"
        print(f"[OK] archive_{num}.lnk + load_inf_{num}.bin exact byte-for-byte match!")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--verify":
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        verify_roundtrip(os.path.join(root, "backup"), os.path.join(root, "build"))
    else:
        print("Usage: python lnk_tool.py --verify")
