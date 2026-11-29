#!/usr/bin/env python3
"""Checks that a PDB belongs to a DLL: the GUID and age of the DLL's CodeView
record must match the PDB's info stream and DBI stream, or debuggers refuse the
PDB. Prints the symbol store key (GUID and age) for the release notes.

Usage: vidzer/check-pdb.py <libmpv-2.dll> <libmpv-2.pdb>
"""
import mmap
import struct
import sys
import uuid


def pe_identity(data):
    """GUID and age of the CodeView (RSDS) entry in the PE debug directory."""
    if data[:2] != b'MZ':
        raise ValueError('not a PE file')
    header, = struct.unpack_from('<I', data, 0x3C)
    if data[header:header + 4] != b'PE\0\0':
        raise ValueError('not a PE file')
    sections, = struct.unpack_from('<H', data, header + 6)
    optional_size, = struct.unpack_from('<H', data, header + 20)
    optional = header + 24
    magic, = struct.unpack_from('<H', data, optional)
    directories = optional + (112 if magic == 0x20B else 96)
    debug_rva, debug_size = struct.unpack_from('<II', data, directories + 6 * 8)
    table = optional + optional_size
    for index in range(sections):
        _, virtual_size, address, raw_size, raw_pointer = struct.unpack_from(
            '<8sIIII', data, table + 40 * index)
        if debug_size and address <= debug_rva < address + max(virtual_size, raw_size):
            directory = raw_pointer + debug_rva - address
            break
    else:
        raise ValueError('no debug directory')
    for entry in range(directory, directory + debug_size, 28):
        kind, size, _, pointer = struct.unpack_from('<IIII', data, entry + 12)
        if kind == 2 and size >= 24 and data[pointer:pointer + 4] == b'RSDS':
            age, = struct.unpack_from('<I', data, pointer + 20)
            return bytes(data[pointer + 4:pointer + 20]), age
    raise ValueError('no CodeView record')


def pdb_identity(data):
    """GUID (PDB info stream) and age (DBI stream) of an MSF 7.00 PDB."""
    magic = b'Microsoft C/C++ MSF 7.00\r\n\x1aDS\0\0\0'
    if data[:len(magic)] != magic:
        raise ValueError('not an MSF 7.00 PDB')
    block, _, _, directory_size, _, block_map = struct.unpack_from('<6I', data, len(magic))

    def read(indices, size):
        return b''.join(data[i * block:(i + 1) * block] for i in indices)[:size]

    directory_blocks = -(-directory_size // block)
    directory = read(struct.unpack_from(f'<{directory_blocks}I', data, block_map * block), directory_size)
    count, = struct.unpack_from('<I', directory, 0)
    sizes = struct.unpack_from(f'<{count}I', directory, 4)
    offset, streams = 4 + 4 * count, {}
    for index, size in enumerate(sizes):
        size = 0 if size == 0xFFFFFFFF else size
        blocks = -(-size // block)
        if index in (1, 3):
            streams[index] = read(struct.unpack_from(f'<{blocks}I', directory, offset), size)
        offset += 4 * blocks
    if len(streams.get(1, b'')) < 28 or len(streams.get(3, b'')) < 12:
        raise ValueError('the PDB has no info stream or DBI stream')
    age, = struct.unpack_from('<I', streams[3], 8)
    return bytes(streams[1][12:28]), age


def key(guid, age):
    return f'{uuid.UUID(bytes_le=guid).hex.upper()}{age:X}'


def main(arguments):
    if len(arguments) != 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    dll, pdb = arguments
    with open(dll, 'rb') as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        expected = pe_identity(data)
    with open(pdb, 'rb') as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        actual = pdb_identity(data)
    if actual != expected:
        print(f'{pdb} ({key(*actual)}) is not the PDB of {dll} ({key(*expected)})', file=sys.stderr)
        return 1
    print(f'PDB matches, symbol store key: {key(*expected)}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
