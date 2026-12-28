"""Bring the words of another input method into the WeType dictionary on this Mac. It only adds: a word the
dictionary already has is left exactly as it is, and nothing is deleted.

Two steps, so that the table in between can be looked at, filtered and kept:

    import_words.py table --out DIR [--sogou DIR]
        Read Sogou's user dictionary (搜狗输入法 for macOS: sgim_gd_usr.bin and, when present, the word pairs
        in sgim_gd_usrbg.bin). The files are first copied into DIR/sogou-original/, untouched, then DIR/words.tsv
        (word, pinyin, count, last_used, source, gen) and DIR/pairs.tsv are written. Without --sogou the files
        are taken from Sogou's own folder.
        Any other source works too, as long as it is a table with the columns word, pinyin (syllables separated
        by spaces, one per character) and count; a last_used column (unix seconds) is used when it is there.
        backup.py and imefuse both write such tables. Only Sogou's spelling of the syllables has been checked
        against WeType's (references/import.md).

    import_words.py count WORDS.tsv <copy of userDict/v5> [options]   what would be added (counts only)
    import_words.py apply WORDS.tsv <copy of userDict/v5> [options]   write into that copy and verify (not into
        a backup or the feed plan's snapshot: copy those first)
    import_words.py live  WORDS.tsv <rollback folder>     [options]   stop the input method, copy the live
        userDict folder to <rollback folder>, add the words to the live dictionary, verify, start the input
        method again (down for some seconds)

    options: --min-count N    take words used at least N times (default 2)
             --also FILE      also take the words of this table whatever their count (select_words.py's picks)
             --pairs FILE     word pairs to add (pairs.tsv)
             --pair-min N     only pairs seen at least N times (default 2)
             --max-total N    stop adding when the dictionary would hold more than N words (default 90000;
                              WeType starts dropping words at 100,000 and syncs the deletions; 0 = no limit)

What a record looks like is taken from one real migration (about 147,000 Sogou words): the same field values
went into a dictionary that WeType 3.0.3 has been using since, and from there to its other devices.
Sogou keeps no "last used" time, only a counter of saves, so every word gets a recent time, older saves
further back (at most 17 days); the most used word of each string of initials is also marked as typed by its
initials, which is what makes it come up first for them. Details: references/import.md.

Words go in where they belong but are not synced by this: importing records no changes. Use feed.py afterwards.
"""
import math

from wt import *

CJK = re.compile(r'[\u4e00-\u9fff]+')
LATIN = re.compile(r'[a-zA-Z0-9]+')
PINYIN = re.compile(r'[a-z,]+')
DAY = 86400
# seconds over which the save counter is spread; the oldest save lands this far back, before the caps below.
# The values are the ones of the import that was checked on real devices; nothing depends on their last digits.
ONCE_SPAN = 1373452     # words used once (about 16 days)
MULTI_SPAN = 738070     # words used more often, then divided by the square root of the count
HOT_SPAN = 12836        # the most used word of each string of initials
EN_SPAN = 513440        # English words
PAIR_SPAN = 1086385     # word pairs


def u32(n):
    return struct.pack('<I', n & 0xffffffff)


# --- record builders --------------------------------------------------------------------------

def word_record(word, n, stamp, full, short, boost):
    wb = word.encode('utf8')
    d = bytearray(REC)
    struct.pack_into('<H', d, 1, len(wb))
    struct.pack_into('<IIII', d, 3, n, stamp, full, short)
    struct.pack_into('<f', d, 35, float(boost))
    struct.pack_into('<f', d, 43, 1.0)
    if len(word) >= 4:
        d[39:43] = bytes([0, 2, 255, 255])
    else:
        d[47:51] = u32({1: 2, 2: 0x24, 3: 0x92}[len(word)])
    if short:
        d[39] = 1
    return bytes(d) + wb


def index_record(full, short, stamp):
    d = bytearray(65)
    d[0] = 1
    d[1:5] = u32(full)
    d[5:9] = u32(short)
    d[25:29] = u32(stamp * 1000)
    return bytes(d)


def count_record(n, stamp):
    """Value of a prefix or a word-pair key."""
    return u32(n) + u32(stamp) + bytes(16)


def english_record(word, n, stamp):
    b = word.encode('utf8')
    d = bytearray(REC)
    struct.pack_into('<H', d, 1, len(b))
    struct.pack_into('<II', d, 3, n, stamp)
    struct.pack_into('<fB', d, 35, 1.0, 255)
    struct.pack_into('<f', d, 43, 1.0)
    return bytes(d) + b


# --- sources ------------------------------------------------------------------------------------

def sogou_rows(usr_bin):
    """[(word, pinyin with commas, count, save counter)] of a Sogou sgim_gd_usr.bin."""
    from imefuse.adapters import sogou as sg
    c = sg.read_container(str(usr_bin))
    table = sg.syllable_table()
    best = {}
    for off in c.index()[:c.count]:
        gen, tag, _typ, wb, ids, _trail, _n = c.record_at(c.arena_off + off)
        word = wb.decode('utf-16-le', 'replace')
        if not word or not ids:
            continue
        py = ','.join(table[i] if i < len(table) else '?' for i in ids)
        if (word, py) not in best or (tag, gen) > best[(word, py)]:
            best[(word, py)] = (tag, gen)
    return [(word, py, tag, gen) for (word, py), (tag, gen) in best.items()]


def sogou_pairs(bg_bin):
    """[(first, second, first pinyin, second pinyin, count, save counter)] of a Sogou sgim_gd_usrbg.bin."""
    from imefuse.adapters import sogou as sg
    b = Path(bg_bin).read_bytes()
    assert b[:4] == b'SGBG', 'not a Sogou word-pair file'
    start, _size, count, arena = struct.unpack_from('<4I', b, 0x34)
    tab = sg.syllable_table()
    out = []
    for off in struct.unpack_from('<%dI' % count, b, start):
        p = arena + off
        n, g, _tag, wl = struct.unpack_from('<HIHH', b, p)
        p += 10
        word = b[p:p + wl].decode('utf-16-le', 'replace')
        p += wl
        _bl, nid = struct.unpack_from('<HH', b, p)
        p += 4
        ids = struct.unpack_from('<%dH' % (nid // 2), b, p)
        p += nid
        x, y, _blen = struct.unpack_from('<BBH', b, p)
        if x != y or x < 1 or x >= len(word) or len(word) != len(ids) or any(i >= 413 for i in ids) or not CJK.fullmatch(word):
            continue
        out.append((word[:x], word[x:], ','.join(tab[i] for i in ids[:x]), ','.join(tab[i] for i in ids[x:]), n, g))
    return out


def make_table(args):
    from imefuse.adapters import sogou as sg
    o, rest = take_opts(args, out=None, sogou=None)
    if rest or not o['out']:
        raise SystemExit('usage: import_words.py table --out DIR [--sogou DIR]')
    out = Path(o['out']).resolve()
    src = Path(o['sogou']).resolve() if o['sogou'] else Path(sg.dict_dir())
    assert (src / 'sgim_gd_usr.bin').is_file(), 'no sgim_gd_usr.bin in %s' % src
    os.umask(0o077)
    keep = out / 'sogou-original'
    keep.mkdir(parents=True, exist_ok=False)
    for name in ('sgim_gd_usr.bin', 'sgim_gd_usrbg.bin', 'sgim_phrases.bin'):
        if (src / name).is_file():
            subprocess.run(['/bin/cp', '-p', str(src / name), str(keep / name)], check=True)
    rows = sogou_rows(keep / 'sgim_gd_usr.bin')
    rows.sort(key=lambda r: (-r[2], -r[3], r[0], r[1]))
    with open(out / 'words.tsv', 'w', encoding='utf-8') as fh:
        fh.write('word\tpinyin\tcount\tlast_used\tsource\tgen\n')
        for word, py, n, g in rows:
            if '\t' in word or '\n' in word:
                continue
            fh.write('%s\t%s\t%d\t0\tsogou\t%d\n' % (word, py.replace(',', ' '), n, g))
    pairs = sogou_pairs(keep / 'sgim_gd_usrbg.bin') if (keep / 'sgim_gd_usrbg.bin').is_file() else []
    with open(out / 'pairs.tsv', 'w', encoding='utf-8') as fh:
        fh.write('first\tsecond\tfirst_pinyin\tsecond_pinyin\tcount\tgen\n')
        for a, b, pa, pb, n, g in sorted(pairs, key=lambda r: (-r[4], -r[5], r[0], r[1])):
            fh.write('%s\t%s\t%s\t%s\t%d\t%d\n' % (a, b, pa.replace(',', ' '), pb.replace(',', ' '), n, g))
    kinds = collections.Counter('chinese' if CJK.fullmatch(r[0]) and PINYIN.fullmatch(r[1]) else
                                ('english' if LATIN.fullmatch(r[0]) else 'mixed') for r in rows)
    print('rows %d %s | used twice or more %d, once %d, never %d | word pairs %d (seen twice or more %d)' % (
        len(rows), dict(kinds), sum(1 for r in rows if r[2] >= 2), sum(1 for r in rows if r[2] == 1),
        sum(1 for r in rows if r[2] < 1), len(pairs), sum(1 for r in pairs if r[4] >= 2)))
    print('written:', out / 'words.tsv', 'and', out / 'pairs.tsv', '| originals kept in', keep)


def read_tsv(path, need):
    with open(path, encoding='utf-8-sig') as fh:
        header = fh.readline().rstrip('\r\n').split('\t')
        missing = [c for c in need if c not in header]
        if missing:
            raise SystemExit('%s has no column %s' % (path, ', '.join(missing)))
        for line in fh:
            row = dict(zip(header, line.rstrip('\r\n').split('\t')))
            if all(c in row for c in need) and row[need[0]]:
                yield row


def num(row, name):
    try:
        return int(row.get(name) or 0)
    except ValueError:
        return 0


def gen_of(row):
    """The optional save counter of a row. Missing or not a number: None (the cell's text is never shown)."""
    try:
        return int(row['gen']) if row.get('gen') not in (None, '') else None
    except ValueError:
        return None


def load_words(path):
    """[(word, pinyin with commas, count, last used or 0, save counter or None)]"""
    out = []
    for row in read_tsv(path, ('word', 'pinyin', 'count')):
        py = ','.join(row['pinyin'].replace(',', ' ').split())
        out.append((row['word'], py, num(row, 'count'), num(row, 'last_used'), gen_of(row)))
    return out


def load_pairs(path):
    out = []
    for row in read_tsv(path, ('first', 'second', 'count')):
        fp = ','.join(row.get('first_pinyin', '').replace(',', ' ').split())
        out.append((row['first'], row['second'], fp, num(row, 'count'), num(row, 'last_used'), gen_of(row)))
    return out


# --- the merge ----------------------------------------------------------------------------------

def plan_import(kv, rows, pairs, also, min_count, pair_min, max_total, now):
    """The writes that add the chosen rows to the dictionary `kv`. Returns (ops, stats)."""
    stats = collections.Counter()
    gens = [g for _w, _p, _n, _t, g in rows if g is not None]
    gmax = max(gens) if gens else 0
    top = collections.defaultdict(int)      # initials -> highest count among words of two or more characters
    for word, py, n, _t, _g in rows:
        if n and len(word) >= 2 and CJK.fullmatch(word) and PINYIN.fullmatch(py):
            ab = ''.join(s[0] for s in py.split(','))
            top[ab] = max(top[ab], n)

    def back(g, span):
        return max(0, gmax - g) * span // gmax if gmax and g is not None else None

    def profile(word, py, n, t, g):
        hot = len(word) > 1 and n >= 10 and n >= top[''.join(s[0] for s in py.split(','))]
        short = min(126, max(1, n // 5)) if hot else 0
        if gmax and g is not None:
            if hot:
                stamp = now - min(12000, back(g, HOT_SPAN))
            elif n == 1:
                stamp = now - min(17 * DAY, back(g, ONCE_SPAN))
            else:
                stamp = now - min(17 * DAY, int(back(g, MULTI_SPAN) / math.sqrt(n)))
        else:
            stamp = min(t, now) if t > 0 else now - 17 * DAY
        boost = 1.0 if n < 5 else min(4.0, 1 + math.log(n, 2) * 0.17)
        return word_record(word, n, stamp, n - short, short, boost), index_record(n - short, short, stamp), stamp

    existing = word_table(kv)
    have = len(existing)
    room = max(0, max_total - have) if max_total else None
    groups = collections.defaultdict(list)          # pinyin key -> [(word, record)]
    index, prefix, english, envs, pair_ops = {}, {}, {}, collections.defaultdict(list), {}
    added = 0
    listed = set()                                  # a table may list a word twice: the first (most used) row counts
    for word, py, n, t, g in sorted(rows, key=lambda r: (-r[2], -(r[4] or 0), r[0], r[1])):
        if n < 1:
            stats['never used, skipped'] += 1
            continue
        wanted = n >= min_count or (word, py) in also
        if CJK.fullmatch(word) and PINYIN.fullmatch(py):
            if not wanted:
                stats['below --min-count, skipped'] += 1
                continue
            if len(py.split(',')) != len(word):
                stats['syllables do not match the characters, skipped'] += 1
                continue
            pk = py.encode()
            if (pk, word) in listed:
                stats['listed more than once, extra rows skipped'] += 1
                continue
            listed.add((pk, word))
            if (pk, word) in existing:
                stats['already in the dictionary'] += 1
                continue
            if room is not None and added >= room:
                stats['over --max-total, skipped'] += 1
                continue
            rec, idx, stamp = profile(word, py, n, t, g)
            groups[WORD + pk].append((word, rec))
            ik = INDEX + pk + b'\x01' + word.encode('utf8')
            if ik not in kv:
                index[ik] = wrap(idx)
            if n >= 2:
                prefix.setdefault(word, (n, stamp))
            added += 1
            stats['words added'] += 1
            stats['words added that were used once'] += n == 1
        elif LATIN.fullmatch(word):
            if not wanted:
                stats['below --min-count, skipped'] += 1
                continue
            b = word.encode()
            if EN + b in listed:
                stats['listed more than once, extra rows skipped'] += 1
                continue
            listed.add(EN + b)
            if EN + b in kv:
                stats['already in the dictionary'] += 1
                continue
            stamp = now - min(6 * DAY, back(g, EN_SPAN)) if back(g, EN_SPAN) is not None else (min(t, now) if t > 0 else now - 6 * DAY)
            rec = english_record(word, n, stamp)
            english[EN + b] = wrap(rec)
            envs[ENV + b.lower()].append((word, rec))
            stats['english words added'] += 1
        else:
            stats['neither chinese nor english, skipped'] += 1

    pgens = [g for *_x, g in pairs if g is not None]
    pmax = max(pgens) if pgens else 0
    for a, b, fp, n, t, g in pairs:
        if n < pair_min or not a or not b:
            continue
        if pmax and g is not None:
            stamp = now - min(10 * DAY, max(0, pmax - g) * PAIR_SPAN // pmax)
        else:
            stamp = min(t, now) if t > 0 else now - 10 * DAY
        for py in (fp, ''):
            k = PAIR + a.encode('utf8') + b'\x7f' + py.encode() + b'\x7f' + b.encode('utf8')
            if k not in kv and (k not in pair_ops or pair_ops[k][0] < n):
                pair_ops[k] = (n, stamp)
        prefix.setdefault(a, (n, stamp))

    ops = []
    for k, group in groups.items():
        old = b''
        if k in kv:
            assert wrap(unwrap(kv[k])) == kv[k], 'an existing value is not framed the way wrap() frames'
            old = unwrap(kv[k])
            stats['pinyin keys extended'] += 1
        else:
            stats['pinyin keys created'] += 1
        ops.append((k, wrap(old + b''.join(rec for _w, rec in group))))
    ops.extend(index.items())
    for word, (n, stamp) in prefix.items():
        k = PREFIX + word.encode('utf8')
        if k not in kv:
            ops.append((k, wrap(count_record(n, stamp))))
            stats['prefix records added'] += 1
    ops.extend(english.items())
    for k, group in envs.items():
        old = unwrap(kv[k]) if k in kv else b''
        names = {x[0] for x in words(kv[k])} if k in kv else set()
        new = [rec for word, rec in group if word not in names]
        if new:
            ops.append((k, wrap(old + b''.join(new))))
    for k, (n, stamp) in pair_ops.items():
        ops.append((k, wrap(count_record(n, stamp))))
    stats['index records added'] = len(index)
    stats['word-pair keys added'] = len(pair_ops)
    stats['words before'] = have
    stats['words after'] = have + added
    assert len({k for k, _v in ops}) == len(ops), 'a key is written twice'
    return ops, stats


def verify(before, after, ops):
    """`after` must be `before` plus exactly the planned writes, with every word that was there left as it was."""
    expect = expect_after(before, ops)
    assert after == expect, 'the dictionary after the writes is not what was planned (%d keys differ)' % (
        len({k for k in set(after) | set(expect) if after.get(k) != expect.get(k)}))
    tb, ta = word_table(before), word_table(after)
    assert all(ta.get(k) == rec for k, rec in tb.items()), 'a word that was already there changed or went missing'
    gone = [k for k in before if k not in after]
    assert not gone, 'keys disappeared'
    for k, v in ops:
        if k.startswith(WORD):
            names = [r[0] for r in words(v)]
            old = [r[0] for r in words(before[k])] if k in before else []
            new = names[len(old):]
            assert names[:len(old)] == old and len(set(new)) == len(new) and not set(new) & set(old), \
                'a word was added twice under one pinyin'
    for (py, word), rec in ta.items():
        assert rec[0] == 0 and word and '\0' not in word and len(rec) == REC + len(word.encode('utf8')), 'a malformed word record'
    return dict(words_before=len(tb), words_after=len(ta), keys_before=len(before), keys_after=len(after),
                by_kind_after=dict(collections.Counter(cat(k) for k in after)))


def run(d, build, cut_tail=False):
    before = reader.read_db(d)
    ops, stats = build(before)
    batches, grew = write_ops(d, ops, batch=1500, cut_tail=cut_tail)
    after = reader.read_db(d)
    info = verify(before, after, ops)
    return dict(stats), batches, grew, info


def main():
    args = sys.argv[1:]
    if args and args[0] == 'table':
        make_table(args[1:])
        return
    o, args = take_opts(args, min_count=2, pair_min=2, max_total=90000, also=None, pairs=None)
    min_count, pair_min, max_total, also_file, pairs_file = (o[k] for k in ('min_count', 'pair_min', 'max_total', 'also', 'pairs'))
    if len(args) != 3 or args[0] not in ('count', 'apply', 'live'):
        raise SystemExit(__doc__)
    cmd, words_file, where = args
    rows = load_words(words_file)
    also = {(r['word'], ','.join(r['pinyin'].replace(',', ' ').split())) for r in read_tsv(also_file, ('word', 'pinyin'))} if also_file else set()
    pairs = load_pairs(pairs_file) if pairs_file else []
    now = int(time.time())
    build = lambda kv: plan_import(kv, rows, pairs, also, min_count, pair_min, max_total, now)
    print('table: %d rows, %d extra picks, %d word pairs' % (len(rows), len(also), len(pairs)))
    if cmd in ('count', 'apply'):
        v5 = Path(where).resolve()
        assert not is_live(v5), 'this command works on a copy; use `live` for the real dictionary'
        if cmd == 'apply' and is_keepsake(v5):
            raise SystemExit('that is a backup or the plan\'s snapshot, which must stay as it is: make a copy '
                             '(cp -R) and apply to the copy')
        d = given_v5(v5)
        if cmd == 'count':
            ops, stats = build(reader.read_db(d))
            print(dict(stats), '| writes', len(ops))
            return
        stats, batches, grew, info = run(d, build, cut_tail=True)
        print('copy:', stats, '| batches', batches, '| log grew by', grew, 'bytes')
        print(info)
        return
    stats, batches, grew, info = live_write(where, lambda d: run(d, build))
    print('live:', stats, '| batches', batches, '| log grew by', grew, 'bytes')
    print(info)
    print('the new words are in the dictionary of this Mac only; feed.py takes them to the other devices')


if __name__ == '__main__':
    main()
