"""Take the certainly useless once-used words out of a WeType dictionary, so that it holds fewer than the
100,000 words at which WeType starts pruning by itself (and syncing what it pruned to the other devices).

What goes: words that had been used once when the feed plan was made, that select_words.py calls glue (very
common characters strung together), phrase (ordinary words strung together) or lexicon (a word every system
word list has), that were never queued for the cloud (not by the main run, not picked for `feed.py subset`, not
pushed by `feed.py mark`), and whose record is still byte for byte what the plan holds (not used again since).
With each word go its pronunciation-index record and, when no other entry carries the same text and no word
pair starts with it, its prefix record. Word pairs stay, as WeType's own pruning leaves them. No sync action is
recorded: the other devices never had these words, so there is nothing for them to drop.

Needs in the state folder: the plan and its progress.json (feed.py), classes.json and subset.json
(select_words.py plan), all made for the same plan. Everything is written as ordinary LevelDB batches appended
to the write-ahead log.

usage: trim.py count <copy of userDict/v5>   what would go from that copy (counts only)
       trim.py apply <copy of userDict/v5>   write it into that copy and verify (refuses the live folder, a
                                             backup and the plan's snapshot: copy those first)
       trim.py live <rollback folder>        stop the input method, copy the live userDict folder to
                                             <rollback folder>, write into the live dictionary, verify, start
                                             the input method again (down for a few seconds)
       option for all three: --kinds glue,phrase,lexicon   (the kinds that go; this is the default. `rare` and
                                             `mixed` may be added; names and places never go)

Rehearse with `apply` on a copy before `live`. After `live` the state folder's trimmed.json caps the feed plan
at the position it had reached: see feed.py.
"""
from wt import *

STATE = state_dir()
KINDS_OUT = ('glue', 'phrase', 'lexicon')
KINDS_ALLOWED = KINDS_OUT + ('rare', 'mixed')


def candidates(kinds_out=KINDS_OUT):
    """({(pinyin bytes, word): the plan's record} of every once-used word of those kinds that was not queued,
    the plan position the feed has reached, the plan's marks)."""
    plan, marks = load_plan()
    classes, subset = plan_file('classes.json', marks), plan_file('subset.json', marks)
    if classes is None or subset is None:
        raise SystemExit('classes.json and subset.json are not both in %s: run `select_words.py plan` first '
                         '(the words it picks are the ones a trim must leave in)' % STATE)
    prog = plan_file('progress.json', marks)
    if prog is None:
        raise SystemExit('nothing of this plan has been pushed yet (no progress.json in %s). Push the words used '
                         'twice or more and the word pairs first: `feed.py run --to stage2`' % STATE)
    picked = set(subset['indices'])
    out_of_turn = set((plan_file('extra-pushed.json', marks) or {}).get('items', ()))
    reached = prog['next']          # everything before it is queued or pushed, acknowledged or not
    out = {}
    for i, kind, _n in classes['once']:
        if kind in kinds_out and i >= reached and i not in picked and i not in out_of_turn:
            k, py, rec = plan[i]
            assert k == 0x80
            out[(py, rec[REC:].decode('utf8'))] = rec
    return out, reached, marks


def build_ops(kv, cand):
    """The writes that remove from `kv` every candidate whose record is unchanged. Returns (ops, removed, stats)."""
    removed = set()
    ops = []
    kept_texts = set()
    stats = collections.Counter()
    for k, v in kv.items():
        if not k.startswith(WORD):
            continue
        py = k[len(WORD):]
        recs = words(v)
        keep = [r for r in recs if cand.get((py, r[0])) != r[5]]
        for r in keep:
            kept_texts.add(r[0])
        if len(keep) == len(recs):
            continue
        assert wrap(unwrap(v)) == v, 'this value is not framed the way wrap() frames'
        for r in recs:
            if cand.get((py, r[0])) == r[5]:
                assert r[1] <= 1, 'a word marked for removal has been used more than once'
                removed.add((py, r[0]))
        if keep:
            ops.append((k, wrap(b''.join(r[5] for r in keep))))
            stats['pinyin keys rewritten'] += 1
        else:
            ops.append((k, None))
            stats['pinyin keys deleted'] += 1
    pair_firsts = {k[len(PAIR):].split(b'\x7f', 1)[0] for k in kv if k.startswith(PAIR)}
    for py, word in sorted(removed):
        wb = word.encode('utf8')
        ik = INDEX + py + b'\x01' + wb
        if ik in kv:
            ops.append((ik, None))
            stats['index records deleted'] += 1
        pk = PREFIX + wb
        if pk in kv and word not in kept_texts:
            if wb in pair_firsts:
                stats['prefix records kept for a word pair'] += 1
            else:
                ops.append((pk, None))
                stats['prefix records deleted'] += 1
    assert len({k for k, _v in ops}) == len(ops), 'a key is written twice'
    stats['words removed'] = len(removed)
    return ops, removed, stats


def verify(before, after, ops, removed):
    """`after` must be `before` with exactly the planned writes applied, and every other key untouched."""
    expect = expect_after(before, ops)
    assert after == expect, 'the dictionary after the writes is not what was planned (%d keys differ)' % (
        len({k for k in set(after) | set(expect) if after.get(k) != expect.get(k)}))
    tb, ta = word_table(before), word_table(after)
    assert set(tb) - set(ta) == removed and not (set(ta) - set(tb)), 'the set of removed words is off'
    assert all(ta[k] == tb[k] for k in ta), 'a kept word changed'
    untouched = [k for k in before if not k.startswith((WORD, INDEX, PREFIX))]
    assert all(after.get(k) == before[k] for k in untouched), 'a key outside the three word namespaces changed'
    return dict(words_before=len(tb), words_after=len(ta), keys_before=len(before), keys_after=len(after),
                by_kind_after=dict(collections.Counter(cat(k) for k in after)))


def run(d, cand, cut_tail=False):
    before = reader.read_db(d)
    ops, removed, stats = build_ops(before, cand)
    batches, grew = write_ops(d, ops, cut_tail=cut_tail)
    after = reader.read_db(d)
    info = verify(before, after, ops, removed)
    return dict(stats), batches, grew, info


def main():
    o, args = take_opts(sys.argv[1:], kinds=','.join(KINDS_OUT))
    kinds_out = tuple(x for x in o['kinds'].split(',') if x)
    wrong = [x for x in kinds_out if x not in KINDS_ALLOWED]
    if wrong or not kinds_out:
        raise SystemExit('--kinds takes any of %s (names and places are what the selection keeps): %s'
                         % (', '.join(KINDS_ALLOWED), ', '.join(wrong) or 'nothing given'))
    if len(args) != 2 or args[0] not in ('count', 'apply', 'live'):
        raise SystemExit(__doc__)
    cmd = args[0]
    if cmd in ('count', 'apply'):
        v5 = Path(args[1]).resolve()
        assert not is_live(v5), 'this command works on a copy; use `live` for the real dictionary'
        if cmd == 'apply' and is_keepsake(v5):
            raise SystemExit('that is a backup or the plan\'s snapshot, which must stay as it is: make a copy '
                             '(cp -R) and apply to the copy')
        d = given_v5(v5)
        cand, _reached, _marks = candidates(kinds_out)
        if cmd == 'count':
            kv = reader.read_db(d)
            ops, removed, stats = build_ops(kv, cand)
            now = len(word_table(kv))
            print(dict(stats), '| writes', len(ops), '| words now', now, '-> after', now - len(removed))
            return
        stats, batches, grew, info = run(d, cand, cut_tail=True)
        print('copy:', stats, '| batches', batches, '| log grew by', grew, 'bytes')
        print(info)
        return

    candidates(kinds_out)           # anything missing in the state folder shows up before the input method is stopped

    def work(d):
        # read again under the tools' lock: no feed cycle can queue a word between this reading and the removal
        cand, reached, marks = candidates(kinds_out)
        stats, batches, grew, info = run(d, cand)
        save_json(STATE / 'trimmed.json', dict(
            plan=marks['id'], when=time.strftime('%Y-%m-%d %H:%M:%S'), cap=reached,
            words_removed=stats.get('words removed', 0), words_before=info['words_before'],
            words_after=info['words_after'], kinds=list(kinds_out)))
        return stats, batches, grew, info, reached

    stats, batches, grew, info, reached = live_write(args[1], work)
    print('live:', stats, '| batches', batches, '| log grew by', grew, 'bytes')
    print(info)
    print('feed plan capped at position', reached, '(trimmed.json)')


if __name__ == '__main__':
    main()
