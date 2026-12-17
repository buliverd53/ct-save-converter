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
# 2 extra trailing data bytes in Steam saves. Their meaning is unknown; 00 01 is the
# value seen in every Steam save tested so far. Use --template to copy the real ones.
STEAM_EXTRA = b'\x00\x01'

# File names confirmed in-game to be slot 1. Other names are other slots or the
# autosave, but that mapping has not been verified.
CONFIRMED_SLOT1 = {'steam': 'save_00.bin', 'switch': 'Chrono_sp_3_0.dat'}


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


def steam_extra(plain):
    """The 2 extra trailing data bytes of a decrypted Steam save."""
    return plain[SWITCH['length']:STEAM['length']]


def switch_to_steam(plain, extra=STEAM_EXTRA):
    """Append the 2 extra Steam bytes and set version 3."""
    if len(extra) != 2:
        raise ValueError('extra must be exactly 2 bytes')
    data = bytearray(plain[:SWITCH['length']]) + extra
    struct.pack_into('<I', data, 0, STEAM['version'])
    return build(data, STEAM['length'])


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

class UserError(Exception):
    pass


def _read(path):
    with open(path, 'rb') as f:
        return f.read()


def _same_file(a, b):
    if os.path.exists(a) and os.path.exists(b):
        return os.path.samefile(a, b)
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _backup(path):
    """Copy an existing file to the first free <path>.bak, <path>.bak2, ..."""
    n, bak = 1, path + '.bak'
    while os.path.exists(bak):
        n += 1
        bak = f'{path}.bak{n}'
    with open(bak, 'wb') as f:
        f.write(_read(path))
    return bak


def _write_atomic(path, data):
    """Write to a temp file next to the target, then swap it in, so an interrupted
    write never leaves a half-written save behind."""
    tmp = f'{path}.tmp{os.getpid()}'
    try:
        with open(tmp, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _slot_note(path, kind):
    name = os.path.basename(path)
    expected = CONFIRMED_SLOT1[kind]
    if name != expected:
        return (f'note: {name} is not a confirmed slot 1 file name for a {kind} save '
                f'(slot 1 is {expected}); other slots are not verified yet')
    return None


def cmd_convert(args, want, func):
    target = 'switch' if want == 'steam' else 'steam'
    if _same_file(args.input, args.output):
        raise UserError('input and output are the same file; write the output somewhere else')

    kind, plain = parse_save(_read(args.input))
    if kind != want:
        raise UserError(f'{args.input} is a {kind} save, not a {want} save')

    if want == 'switch':
        extra = STEAM_EXTRA
        if args.template:
            t_kind, t_plain = parse_save(_read(args.template))
            if t_kind != 'steam':
                raise UserError(f'template {args.template} is a {t_kind} save, not a steam save')
            extra = steam_extra(t_plain)
        out = func(plain, extra)
    else:
        if steam_extra(plain) != STEAM_EXTRA:
            print(f'warning: the 2 extra Steam bytes in this save are {steam_extra(plain).hex(" ")}, '
                  f'not the usual {STEAM_EXTRA.hex(" ")}; the Switch format has no room for them. '
                  'Keep the original Steam save and pass it as --template when converting back.',
                  file=sys.stderr)
        out = func(plain)

    out_kind, _ = parse_save(out)
    if out_kind != target:
        raise RuntimeError(f'internal error: produced a {out_kind} save instead of {target}')

    if os.path.exists(args.output):
        if not args.force:
            raise UserError(f'{args.output} already exists (use --force to overwrite; '
                            'a .bak copy is made first)')
        print(f'backup:   {_backup(args.output)}')
    _write_atomic(args.output, out)
    print(f'{args.input} ({want}) -> {args.output} ({target})')
    for path, k in ((args.input, want), (args.output, target)):
        note = _slot_note(path, k)
        if note:
            print(note, file=sys.stderr)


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
    except ValueError:
        kind = None
    print(f'format:   {kind + " save" if kind else "unknown"}')
    print(f'version:  {version}')
    print(f'length:   {length}')
    if kind == 'steam':
        print(f'extra:    {steam_extra(plain).hex(" ")}')
    if kind:
        print(f'slot:     {"1 (confirmed)" if not _slot_note(args.input, kind) else "unknown (not verified)"}')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    for name, help_ in (('steam2switch', 'Steam save -> ct_nx (Switch) save'),
                        ('switch2steam', 'ct_nx (Switch) save -> Steam save')):
        s = sub.add_parser(name, help=help_)
        s.add_argument('input')
        s.add_argument('output')
        s.add_argument('--force', action='store_true',
                       help='overwrite output if it exists (a .bak copy is made first)')
        if name == 'switch2steam':
            s.add_argument('--template', metavar='STEAM_SAVE',
                           help='a Steam save of yours to copy the 2 extra Steam bytes from')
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
    except (OSError, ValueError, UserError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main()
