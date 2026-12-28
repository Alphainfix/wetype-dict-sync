"""Put a copy of the userDict folder back in place of the live one: undo an import or a trim, or go back to a
backup.

usage: restore.py <copy of the userDict folder>

The copy is a rollback folder made by a `live` command, or <backup>/raw/userDict from backup.py: a folder that
holds v5/db_path.conf. The input method is stopped for a moment. Nothing is deleted: the folder that was live is
moved into the state folder as replaced-<time> (or left beside the live folder as userDict-replaced-<time> when
the state folder is on another disk). The copy itself stays where it is, unchanged.

A copy of another account's dictionary (its folder under v5 has another name than the live one) is refused: the
input method would not use it.

Words that were already pushed to other devices are not taken back by this. The copy also carries the sync
position this Mac had when it was made; an old copy can make the first pushes after it look like repeats to the
server (references/troubleshooting.md, the part about --first-id).
"""
from wt import *


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    src = Path(sys.argv[1]).resolve()
    if not (src / 'v5/db_path.conf').is_file():
        raise SystemExit('not a copy of the userDict folder (it has no v5/db_path.conf): %s' % src)
    assert not is_live(src), 'that is the live folder itself'
    v = version()
    if v[0] not in SUPPORTED:
        raise SystemExit('WeType %s is installed; a plain dictionary only works under %s (references/versions.md)'
                         % (v[0], ', '.join(SUPPORTED)))
    assert LIVE.parent.is_dir(), 'there is no %s to replace' % LIVE.parent
    mine = (LIVE / 'db_path.conf').read_text().strip() if (LIVE / 'db_path.conf').is_file() else None
    theirs = (src / 'v5/db_path.conf').read_text().strip()
    if mine is not None and mine != theirs:
        raise SystemExit('that copy is the dictionary of another account than the one signed in here (the folder '
                         'under v5 has another name); nothing was changed')
    kv = reader.read_db(dbdir(src / 'v5'))      # the copy must read before it is trusted
    count = len(word_table(kv))
    if voice_busy():
        raise Busy('a voice input is being recorded: try again when it is finished')
    with tool_lock():
        stop_for_write()
        try:
            with uninterrupted():       # half a swap is the one state that must not be left behind
                aside = put_back(src, tag='replaced')
            if engine_pids():
                stop_engine()       # started by the system in between: it must open the folder that is live now
        finally:
            with uninterrupted():
                if not engine_pids():
                    boot()
    print('the dictionary is the copy again (%d words); what was live before is kept at %s' % (count, aside))
    time.sleep(1.5)
    try:
        poke()
    except (SystemExit, Exception):  # noqa: BLE001
        pass


if __name__ == '__main__':
    main()
