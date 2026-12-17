#!/usr/bin/env python3
"""Convert Chrono Trigger save files between the Steam (PC) version and the
Android-based format used by the ct_nx Switch port.

No third-party dependencies. Python 3.8+.

    python ct_save_convert.py steam2switch save_00.bin Chrono_sp_3_0.dat
    python ct_save_convert.py switch2steam Chrono_sp_3_0.dat save_00.bin
    python ct_save_convert.py info some_save_file
"""
import argparse
import os
import struct
import sys

# --------------------------------------------------------------------------
# Blowfish (pure Python). P-array and S-boxes are the hex digits of pi,
# computed at startup so no large constant tables are needed.
# --------------------------------------------------------------------------

def _pi_words(n_words):
    prec = (n_words * 8 + 16) * 4 + 64
    one = 1 << prec

    def arctan_inv(x):
        total = term = one // x
        x2, k, sign = x * x, 1, 1
        while term:
            term //= x2
            k += 2
            sign = -sign
            total += sign * (term // k)
        return total

    frac = 4 * (4 * arctan_inv(5) - arctan_inv(239)) - (3 << prec)
    return [(frac >> (prec - 32 * (i + 1))) & 0xFFFFFFFF for i in range(n_words)]


_M = 0xFFFFFFFF
_PI = _pi_words(18 + 1024)


class Blowfish:
    def __init__(self, key):
        self.P = _PI[:18]
        self.S = [_PI[18 + 256 * i: 18 + 256 * (i + 1)] for i in range(4)]
        j = 0
        for i in range(18):
            d = 0
            for _ in range(4):
                d = (d << 8) | key[j]
                j = (j + 1) % len(key)
            self.P[i] ^= d
        l = r = 0
        for i in range(0, 18, 2):
            l, r = self._enc(l, r)
            self.P[i], self.P[i + 1] = l, r
        for s in self.S:
            for i in range(0, 256, 2):
                l, r = self._enc(l, r)
                s[i], s[i + 1] = l, r

    def _f(self, x):
        S = self.S
        return ((((S[0][x >> 24] + S[1][(x >> 16) & 255]) & _M)
                 ^ S[2][(x >> 8) & 255]) + S[3][x & 255]) & _M

    def _enc(self, l, r):
        for i in range(16):
            l ^= self.P[i]
            r ^= self._f(l)
            l, r = r, l
        l, r = r, l
        return l ^ self.P[17], r ^ self.P[16]

    def _dec(self, l, r):
        for i in range(17, 1, -1):
            l ^= self.P[i]
            r ^= self._f(l)
            l, r = r, l
        l, r = r, l
        return l ^ self.P[0], r ^ self.P[1]

    def block(self, b, decrypt):
        l, r = struct.unpack('>II', b)
        l, r = (self._dec if decrypt else self._enc)(l, r)
        return struct.pack('>II', l, r)


# --------------------------------------------------------------------------
# Container format (same on Steam and Android/ct_nx):
#   file  = [8-byte header = IV XOR WHITEN] [Blowfish-CBC(IV, plaintext)]
#   plain = [data][pad to 8][checksum?][u32 LE data length]
# Neither game validates the checksum-like field, so it is written as zero.
# --------------------------------------------------------------------------

KEY = bytes.fromhex('BAECB78AEA25CAE4')
WHITEN = bytes.fromhex('75FA2995054D415F')
_BF = Blowfish(KEY)


def _xor(a, b):
    return bytes(x ^ y for x, y in zip(a, b))


def decrypt(raw):
    """File bytes -> plaintext (everything after the 8-byte header)."""
    if len(raw) < 16 or len(raw) % 8:
        raise ValueError(f'unexpected file size {len(raw)} (not a multiple of 8)')
    prev = _xor(raw[:8], WHITEN)
    out = bytearray()
    for i in range(8, len(raw), 8):
        c = raw[i:i + 8]
        out += _xor(_BF.block(c, True), prev)
        prev = c
    return bytes(out)


def encrypt(plain):
    """Plaintext -> file bytes, with a fresh random IV."""
    if len(plain) % 8:
        raise ValueError('plaintext must be a multiple of 8 bytes')
    iv = os.urandom(8)
    out = bytearray(_xor(iv, WHITEN))
    prev = iv
    for i in range(0, len(plain), 8):
        prev = _BF.block(_xor(plain[i:i + 8], prev), False)
        out += prev
    return bytes(out)


# --------------------------------------------------------------------------
# Save formats. Both are 7896-byte files with the same data layout; they
# differ only in the version number and the data length.
# --------------------------------------------------------------------------

SAVE_FILE_SIZE = 7896
PLAIN_SIZE = SAVE_FILE_SIZE - 8
SWITCH = {'version': 1, 'length': 7880}
STEAM = {'version': 3, 'length': 7882}
STEAM_EXTRA = b'\x00\x01'  # 2 extra trailing data bytes in Steam saves; meaning unknown


def parse_save(raw):
    """Decrypt a save file and tell whether it is a 'steam' or 'switch' save."""
    if len(raw) != SAVE_FILE_SIZE:
        raise ValueError(f'expected a {SAVE_FILE_SIZE}-byte save file, got {len(raw)} bytes')
    plain = decrypt(raw)
    version = struct.unpack_from('<I', plain, 0)[0]
    length = struct.unpack_from('<I', plain, len(plain) - 4)[0]
    for name, fmt in (('switch', SWITCH), ('steam', STEAM)):
        if (version, length) == (fmt['version'], fmt['length']):
            return name, plain
    raise ValueError(f'unrecognised save (version {version}, data length {length}); '
                     'wrong file or wrong key?')


def build(data, length):
    """Lay out data + zero checksum + length, then encrypt."""
    plain = bytearray(PLAIN_SIZE)
    plain[:len(data)] = data
    struct.pack_into('<I', plain, PLAIN_SIZE - 4, length)  # checksum field stays zero
    return encrypt(bytes(plain))


def steam_to_switch(plain):
    """Drop the 2 extra Steam bytes and set version 1."""
    data = bytearray(plain[:SWITCH['length']])
    struct.pack_into('<I', data, 0, SWITCH['version'])
    return build(data, SWITCH['length'])


def switch_to_steam(plain):
    """Append the 2 extra Steam bytes and set version 3."""
    data = bytearray(plain[:SWITCH['length']]) + STEAM_EXTRA
    struct.pack_into('<I', data, 0, STEAM['version'])
    return build(data, STEAM['length'])


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

def _read(path):
    with open(path, 'rb') as f:
        return f.read()


def _write(path, data, force):
    if os.path.exists(path) and not force:
        sys.exit(f'error: {path} already exists (use --force to overwrite)')
    with open(path, 'wb') as f:
        f.write(data)


def cmd_convert(args, want, func):
    kind, plain = parse_save(_read(args.input))
    if kind != want:
        sys.exit(f'error: {args.input} is a {kind} save, not a {want} save')
    out = func(plain)
    check_kind, _ = parse_save(out)
    assert check_kind != want
    _write(args.output, out, args.force)
    print(f'{args.input} ({want}) -> {args.output} ({check_kind})')


def cmd_info(args):
    raw = _read(args.input)
    plain = decrypt(raw)
    version = struct.unpack_from('<I', plain, 0)[0]
    length = struct.unpack_from('<I', plain, len(plain) - 4)[0]
    print(f'file:     {args.input} ({len(raw)} bytes)')
    if b'slotInfos' in plain[:64]:
        print('format:   meta.bin (slot timestamps, JSON)')
        print('content:  ' + plain[:length].decode('utf-8', 'replace'))
        return
    try:
        kind, _ = parse_save(raw)
        kind += ' save'
    except ValueError:
        kind = 'unknown'
    print(f'format:   {kind}')
    print(f'version:  {version}')
    print(f'length:   {length}')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    for name, help_ in (('steam2switch', 'Steam save -> ct_nx (Switch) save'),
                        ('switch2steam', 'ct_nx (Switch) save -> Steam save')):
        s = sub.add_parser(name, help=help_)
        s.add_argument('input')
        s.add_argument('output')
        s.add_argument('--force', action='store_true', help='overwrite output if it exists')
    s = sub.add_parser('info', help='decrypt a file and show its header')
    s.add_argument('input')
    args = p.parse_args(argv)
    try:
        if args.cmd == 'steam2switch':
            cmd_convert(args, 'steam', steam_to_switch)
        elif args.cmd == 'switch2steam':
            cmd_convert(args, 'switch', switch_to_steam)
        else:
            cmd_info(args)
    except (OSError, ValueError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main()
