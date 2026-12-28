"""Compare two copies of a WeType dictionary. Counts only; no words are printed.

Use it to see what changed since a backup or a snapshot: "lost" words left the dictionary in between (WeType's
own clean-up, or a deletion synced from another device), "new" ones were typed or pulled, "changed" ones were
used again.

usage: compare.py <reference userDict/v5> [<other userDict/v5>]
       without the second folder the live dictionary is cloned into the state folder for the comparison and the
       clone is removed again afterwards (it is taken while the input method runs: if it does not read, run again)
"""
import shutil
import tempfile

from wt import *


def main():
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    ref = Path(sys.argv[1])
    a = reader.read_db(given_v5(ref))
    if len(sys.argv) == 3:
        b = reader.read_db(given_v5(sys.argv[2]))
    else:
        if not (LIVE / 'db_path.conf').is_file():
            raise SystemExit('no plain dictionary at %s' % LIVE)
        tmp = Path(tempfile.mkdtemp(prefix='livecopy-', dir=state_dir()))      # this run's own scratch copy
        try:
            subprocess.run(['/bin/cp', '-Rc', str(LIVE), str(tmp / 'v5')], check=True)
            b = reader.read_db(dbdir(tmp / 'v5'))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    skip = (ACT, b'!dcsc!')
    queued = sum(1 for k in b if k.startswith(ACT) and k != META)
    a = {k: v for k, v in a.items() if not k.startswith(skip)}
    b = {k: v for k, v in b.items() if not k.startswith(skip)}
    same, changed, missing, new = (collections.Counter() for _ in range(4))
    for k, v in a.items():
        if k not in b:
            missing[cat(k)] += 1
        elif b[k] == v:
            same[cat(k)] += 1
        else:
            changed[cat(k)] += 1
    for k in b:
        if k not in a:
            new[cat(k)] += 1
    print('keys: reference %d, other %d, queued sync actions in other %d' % (len(a), len(b), queued))
    print('keys: identical %d | changed %d %s | missing %d %s | new %d %s' % (
        sum(same.values()), sum(changed.values()), dict(changed), sum(missing.values()), dict(missing),
        sum(new.values()), dict(new)))
    ta, tb = word_table(a), word_table(b)
    lost = [k for k in ta if k not in tb]
    fresh = [k for k in tb if k not in ta]
    chg = [k for k in ta if k in tb and ta[k] != tb[k]]
    used = lambda rec: struct.unpack_from('<I', rec, 3)[0]
    print('words: reference %d, other %d | lost %d (%d of them used twice or more) | new %d | changed %d (%d used more often)' % (
        len(ta), len(tb), len(lost), sum(1 for k in lost if used(ta[k]) >= 2), len(fresh), len(chg),
        sum(1 for k in chg if used(tb[k]) > used(ta[k]))))
    pa = {k for k in a if k.startswith(PAIR)}
    pb = {k for k in b if k.startswith(PAIR)}
    print('word pairs: reference %d, other %d | gone %d | new %d' % (len(pa), len(pb), len(pa - pb), len(pb - pa)))


if __name__ == '__main__':
    main()
