# ct-save-converter

Convert **Chrono Trigger** save files between the **Steam (PC)** release and the
Android-based format used by the [ct_nx](https://github.com/NaGaa95/ct_nx) Switch
port, in both directions.

A single Python script, no dependencies (Python 3.8+).

> [!NOTE]
> **Chrono Trigger is © SQUARE ENIX CO., LTD.** All rights to the game, its name,
> characters, art, music and code belong to SQUARE ENIX.
> This repository is **only a save file converter**. It does not contain, distribute
> or modify the game, its assets or its code, and it is not affiliated with or endorsed
> by SQUARE ENIX. You need your own legally purchased copy of the game.

Before anyone shows up to complain that "it was made with AI": yes, I made it with AI.
I decided to build this converter with Claude's help because I recently bought the game
on Steam and I'm trying out the [ct_nx](https://github.com/NaGaa95/ct_nx) port, which is
built on top of the Android version, and I couldn't find any project that did this. If you
bought the Android version and have a rooted phone, or you're using the Switch port and,
like me, want to keep switching back and forth with Steam, this script can be very useful!

> [!IMPORTANT]
> I take no responsibility for any corrupted saves. This is a personal project that I
> decided to make public because I believe it can be useful to other people who, like me,
> often don't want to be stuck in front of a PC. **Always back up your saves first.**

## Usage

```sh
# Steam -> Switch (ct_nx)
python ct_save_convert.py steam2switch save_00.bin Chrono_sp_3_0.dat

# Switch (ct_nx) -> Steam
python ct_save_convert.py switch2steam Chrono_sp_3_0.dat save_00.bin

# Inspect any save/meta file
python ct_save_convert.py info save_00.bin
```

The script refuses to overwrite an existing output file unless you pass `--force`,
and refuses a file that is already in the target format.

## Where the files are

| | Location | Slot 1 file |
|---|---|---|
| Steam (Windows) | `Documents\My Games\Chrono Trigger\` | `save_00.bin` |
| ct_nx (Switch SD card) | `/switch/ct/saves/` | `Chrono_sp_3_0.dat` |

Only slot 1 has been confirmed on both sides. Other file names (`save_03.bin`,
`Chrono_sp_6_0.dat`, ...) map to other slots or to the autosave, but that mapping
has not been verified yet.

## Step by step

1. **Back up both save folders** (the Steam folder and `/switch/ct/saves/`).
2. On Steam, **turn off Steam Cloud** for Chrono Trigger while you swap files
   (game Properties → General). Otherwise Steam may upload a test save to the cloud
   or report a conflict.
3. The target side needs to have its own `meta.bin` and `common.bin`. If it has
   never been played, start the game there, save once in slot 1 and quit.
4. Convert the slot 1 file with the command above and replace **only that file**
   on the target side. **Keep the target's own `common.bin` and `meta.bin`**:
   - Steam's `common.bin` holds PC keyboard bindings;
   - Steam's `meta.bin` writes timestamps with thousands separators (`"1,797,378,081"`).
5. Start the game and load slot 1. If anything goes wrong, restore the backup.

Tested on Steam and on ct_nx running the Android v2.1.5 data.

## How it works

Both versions of the game store saves the same way: the data is encrypted with
Blowfish and the game state inside has the same layout on both platforms. The only
differences are a version number and 2 extra bytes at the end of Steam saves. So a
conversion is just:

1. **Decrypt** the input file.
2. **Check** that it really is a save in the source format, using the version number
   and the data length.
3. **Adjust the data:**
   - Steam → Switch: set the version to 1 and drop the 2 extra bytes.
   - Switch → Steam: set the version to 3 and add the 2 extra bytes (`00 01`).
4. **Rebuild the footer** (zeroed checksum field and the new data length) and
   **encrypt** it again with a new random IV.
5. **Parse the result** as a save of the target format before writing it, as a
   sanity check.

The game state itself (party, items, progress) is copied byte for byte and never
interpreted.

## Code layout

Everything lives in [`ct_save_convert.py`](ct_save_convert.py), split into four
sections:

| Section | What it contains |
|---|---|
| Blowfish | A pure-Python Blowfish cipher. Its initial tables are the hex digits of pi, computed at startup instead of being pasted in as constants. |
| Container format | The key, the header XOR, and `decrypt()` / `encrypt()` for the encryption layer shared by every file. |
| Save formats | The size, version and length of each format; `parse_save()` (decrypt and identify), `build()` (footer and encrypt), and `steam_to_switch()` / `switch_to_steam()`. |
| Command line | The `steam2switch`, `switch2steam` and `info` commands, overwrite protection and error messages. |

The conversion functions work on bytes and never touch the disk, so they can be
imported and used from other scripts:

```python
import ct_save_convert as c

kind, plain = c.parse_save(open('save_00.bin', 'rb').read())  # kind == 'steam'
switch_bytes = c.steam_to_switch(plain)
```

## Format notes

Both platforms use the same container:

```
file      = [IV XOR 75FA2995054D415F] [Blowfish-CBC(key BAECB78AEA25CAE4, IV, plaintext)]
plaintext = [data] [padding to 8] [4-byte checksum field] [u32 LE data length]
```

Save files (`7896` bytes) differ only in the data:

| | Version (first u32) | Data length |
|---|---|---|
| Steam | 3 | 7882 (2 extra trailing bytes, `00 01`) |
| Android / ct_nx | 1 | 7880 |

Neither game validates the checksum field, so the converter writes it as zero.
Each output gets a fresh random IV.

`meta.bin` uses the same container and holds JSON slot timestamps.

## Credits

This converter only exists thanks to the work of other people:

- **[SQUARE ENIX](https://www.square-enix.com/)**: creators and owners of *Chrono Trigger*,
  including the Steam and Android releases this tool converts between.
- **[NaGaa95](https://github.com/NaGaa95)**: author of [ct_nx](https://github.com/NaGaa95/ct_nx),
  the Switch port of the Android version that motivated this project. ct_nx itself credits:
  - **fgsfds**, for [max_nx](https://github.com/fgsfdsfgs/max_nx), the loader ct_nx is based on;
  - **TheOfficialFloW**, for the original Vita ports that pioneered this technique;
  - **[ppkantorski](https://github.com/ppkantorski/)**, for configuration, mod support,
    UI and controller fixes, and the save/config directory layout, among other things.
- **[GoldieLeGenie](https://github.com/GoldieLeGenie)**: author of
  [chrono-trigger-mobile-save-editor](https://github.com/GoldieLeGenie/chrono-trigger-mobile-save-editor),
  which published the Blowfish key and header XOR used by the mobile saves. Without it this
  converter would not have been possible.
- **Bruce Schneier**: designer of the [Blowfish](https://www.schneier.com/academic/blowfish/)
  cipher (1993), which he placed in the public domain. The implementation in this script
  is written from scratch following his published specification.
- **[Claude](https://claude.ai) (Anthropic)**: AI assistant used to reverse-engineer the save
  format, write the converter and test it.

## License

The converter's code is released under the [MIT](LICENSE) license. That license covers
only this script, not the game.

Chrono Trigger is © SQUARE ENIX CO., LTD. and a trademark of SQUARE ENIX. This project
is just a converter: it only reads and writes save files you create yourself, ships no
game data, and is not affiliated with or endorsed by SQUARE ENIX.
