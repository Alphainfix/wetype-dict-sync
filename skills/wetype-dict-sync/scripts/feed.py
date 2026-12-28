"""Feed this Mac's WeType user dictionary to the linked devices through the incremental sync channel.

Why: words that arrive by import (or by replacing the dictionary files) are never synced, because sync only
carries recorded changes, and the one-off upload of a whole dictionary is large and may never finish on a slow
link to the server. The small incremental pushes do work. The engine pushes at most 256 queued "action" records
per sync, so this tool queues the dictionary's words as ordinary ModifyItem actions, a batch at a time:

    stop the engine -> append one WriteBatch to the dictionary's write-ahead log (queued actions, the
    recorder's highest id, and the sync head with its "last push" times moved back) -> start the engine ->
    wake it with the poke helper (a text field that takes keyboard focus for a moment: a freshly started
    engine runs its sync check when it gets its first input session) -> wait until the head says the
    server took the batch.

Everything it writes is ordinary engine data. The words come from a frozen snapshot of the dictionary taken by
`plan`; the snapshot itself is never modified. A record is only queued while the live dictionary still holds
what it is about (the word under that pinyin, the prefix, the word pair): whatever has left the dictionary
since the snapshot, by a trim or by WeType's own clean-up, is skipped, never handed to the other devices.

The server keeps the pushed batches for the other devices to pull, and tells every device the oldest batch it
still keeps (sync head slot 15, refreshed whenever the engine fetches the group's full-sync info). A device
whose own position is older than that can no longer catch up batch by batch: it asks for a whole-dictionary
upload instead, the very thing that may never finish. So `run` stops as soon as that number rises above
--floor (1 = nothing has been dropped yet), and asks for a fresh reading every --refresh cycles (the engine
alone asks once an hour).

`subset FILE` pushes a hand-picked part of the plan instead of the next stretch of it. FILE is JSON:
{"indices": [plan index of a word item, ...]} (select_words.py writes subset.json). Every item goes out with
the records that follow it in the plan, the main plan position stays where it is, and the subset keeps its own
position next to FILE (FILE with the ending .progress.json), so an interrupted run carries on where it stopped.

After a trim (trim.py, recorded in the state folder's trimmed.json) the plan is only pushed up to the position
it had reached by then: the once-used words beyond it were sorted into "pick" and "leave" on purpose. `run` and
`once` stop taking records from the plan there, and `plan` refuses to rebuild the plan unless told to start
over (--reset).

usage: feed.py plan [--from <copy of userDict/v5>] [--reset]
       feed.py status
       feed.py once [N]            one cycle with up to N new records (default 256; 0 = only send what is queued).
                                   Start small, e.g. 16
       feed.py mark WORD...        push the given words now, out of turn and nothing else (test words to look for
                                   on the phone)
       feed.py run [--to INDEX|stage1|stage2|all] [--cycles N] [--chunk N] [--idle SECONDS] [--floor ID] [--refresh CYCLES]
       feed.py subset FILE [--chunk N] [--idle SECONDS] [--floor ID] [--refresh CYCLES]
       every pushing command also takes --first-id N (see FIRST_ID below; 0 = never jump); the choice is kept

`once` and `mark` end with one line that starts with OK (queued and taken by the server, exit status 0), NO
(queued, but not acknowledged within a minute, 1) or WAIT (nothing new was queued this time, 2).

`run` and `subset` only work while the Mac has been untouched for --idle seconds (default 120) or is locked,
and never during a voice input. Create a file named STOP in the state folder to end a run after its cycle;
Ctrl-C or a plain kill also end it cleanly, kill -9 does not. `run` without --to refuses a dictionary of 90,000
words or more: pushing all of it takes the other devices to the 100,000 words at which WeType deletes words by
itself.
"""
import hashlib
import pickle

from wt import *
import status as st

STATE = state_dir()
SNAPDIR = STATE / 'snapshot'
PLAN = STATE / 'plan.pickle'
PROG = STATE / 'progress.json'
LOGF = STATE / 'feed.log'
STOP = STATE / 'STOP'
EXTRA = STATE / 'extra-pushed.json'
PLAN_FILES = ('plan.pickle', 'progress.json', 'trimmed.json', 'snapshot', 'classes.json', 'subset.json',
              'subset.progress.json', 'extra-pushed.json')
# The first batch starts its action ids here when the recorder is still below it and nothing is queued.
# A dictionary that was put back from an older copy, or an app that was rolled back from a newer version, has
# a recorder that is behind what the server has already seen from this Mac, and ids at or below that may be
# taken for repeats. 20000 covers a few hours of use on the newer version; after months there a larger number
# is needed (--first-id, see references/troubleshooting.md). 0 = never jump.
FIRST_ID = 20000
BATCH = 256             # the engine pushes at most this many queued actions per sync
MANY_WORDS = 90000      # `run` wants an explicit --to from here on


def log(*a):
    line = time.strftime('%m-%d %H:%M:%S ') + hide_ids(' '.join(str(x) for x in a))
    print(line, flush=True)
    with LOGF.open('a') as f:
        f.write(line + '\n')
    os.chmod(LOGF, 0o600)


# --- plan -------------------------------------------------------------------------------------

def build_plan(snap_v5):
    """Ordered (kind, key, value) records: words used twice or more by frequency, then word pairs, then the rest."""
    d = dbdir(snap_v5)
    kv = reader.read_db(d)
    items = []
    for k, v in kv.items():
        if k.startswith(WORD):
            for word, total, stamp, full, short, rec in words(v):
                items.append((total, stamp, k[len(WORD):], word.encode(), rec))
    items.sort(key=lambda t: (-t[0], -t[1], t[2], t[3]))
    stage1, stage3, seen = [], [], set()
    n1 = 0
    for total, stamp, py, wb, rec in items:
        out = stage1 if total >= 2 else stage3
        n1 += total >= 2
        out.append((0x80, py, rec))
        pv = kv.get(INDEX + py + b'\x01' + wb)
        if pv is not None:
            out.append((0x9d, py + b'\x01' + wb, unwrap(pv)))
        fv = kv.get(PREFIX + wb)
        if fv is not None and wb not in seen:
            seen.add(wb)
            out.append((0x85, wb, unwrap(fv)))
    pairs = []
    for k, v in kv.items():
        if k.startswith(PAIR):
            raw = unwrap(v)
            pairs.append((-struct.unpack_from('<I', raw, 0)[0], k[len(PAIR):], raw))
    pairs.sort()
    stage2 = [(0x83, k, raw) for _n, k, raw in pairs]
    plan = stage1 + stage2 + stage3
    for kind, key, val in plan:
        assert len(key) < 60000 and len(val) < 60000
    marks = dict(words_stage1=n1, stage1=len(stage1), stage2=len(stage1) + len(stage2), total=len(plan),
                 words_total=len(items), db=d.name, id=plan_id(plan))
    PLAN.write_bytes(pickle.dumps(dict(plan=plan, marks=marks), protocol=4))
    os.chmod(PLAN, 0o600)
    return marks


def public(marks):
    return {k: v for k, v in marks.items() if k != 'db'}


def trim_cap(marks):
    """The plan position past which `run` and `once` take nothing any more (None before a trim)."""
    note = plan_file('trimmed.json', marks)
    return note['cap'] if note else None


def progress(marks):
    p = plan_file('progress.json', marks)
    if p is None:
        p = dict(plan=marks['id'], next=0, cycles=0, pushed_to=0, started=time.strftime('%Y-%m-%d %H:%M:%S'))
    return p


def save_progress(p):
    save_json(PROG, p)


def note_extra(marks, plan, idxs):
    """Remember the word items that went out of turn: the cloud has them, so trim.py must leave them in."""
    items = [i for i in idxs if plan[i][0] == 0x80]
    if items:
        note = plan_file('extra-pushed.json', marks) or dict(plan=marks['id'], items=[])
        note['items'] = sorted(set(note['items']) | set(items))
        save_json(EXTRA, note)


def make_plan(args):
    o, rest = take_opts(args, **{'from': None, 'reset': False})
    if rest:
        raise SystemExit(__doc__)
    started = PROG.exists() or (STATE / 'trimmed.json').exists()
    if (PLAN.exists() or SNAPDIR.exists()) and not o['reset']:
        if not PLAN.exists():
            raise SystemExit('an earlier `feed.py plan` left a snapshot but no plan: run `feed.py plan --reset` '
                             '(the leftover is moved aside, not deleted).')
        raise SystemExit('there is a plan already%s. Its positions only mean something for that plan; to start over '
                         'on purpose run `feed.py plan --reset` (the old files are moved aside, not deleted).'
                         % (' and pushing has started' if started else ''))
    if o['from']:
        src = Path(o['from']).resolve()
        assert not is_live(src), 'give a copy, not the live folder (without --from the tool takes its own snapshot)'
        assert (src / 'db_path.conf').is_file(), 'not a userDict/v5 folder: %s' % src
    else:
        check_ready()
        refuse_auto_update()        # before anything of an earlier plan is moved aside
        if voice_busy():
            raise Busy('a voice input is being recorded: try again when it is finished')
    if o['reset']:
        old = STATE / time.strftime('old-%Y%m%d-%H%M%S')
        moved = []
        for name in PLAN_FILES:
            if (STATE / name).exists():
                old.mkdir(mode=0o700, exist_ok=True)
                (STATE / name).rename(old / name)
                moved.append(name)
        if moved:
            print('moved aside into', old, ':', ', '.join(moved))
    if o['from']:
        (SNAPDIR / 'userDict').mkdir(mode=0o700, parents=True)
        subprocess.run(['/bin/cp', '-Rp', str(src), str(SNAPDIR / 'userDict/v5')], check=True)
    else:
        SNAPDIR.mkdir(mode=0o700)
        try:
            copy_live(SNAPDIR / 'userDict')
        except BaseException:
            if not any(SNAPDIR.iterdir()):
                SNAPDIR.rmdir()
            raise
        time.sleep(1.5)
        try:
            poke()      # lets the engine load the dictionary now rather than at the next keystroke
        except (SystemExit, Exception):  # noqa: BLE001
            pass
    marks = build_plan(SNAPDIR / 'userDict/v5')
    print('plan:', public(marks))
    print('stage 1 = the first %d records (words used twice or more, each with its index and prefix records), stage 2 = '
          'up to %d (word pairs), stage 3 = the rest (words used once)' % (marks['stage1'], marks['stage2']))
    if marks['words_total'] >= MANY_WORDS:
        print('!! %d words: do not push all of it. Push `--to stage2`, then pick and trim the once-used words '
              '(SKILL.md step 5).' % marks['words_total'])


# --- one cycle --------------------------------------------------------------------------------

def still_there(d, recs):
    """For each plan record: does the dictionary still hold what it is about? [bool]

    A word item and its pronunciation index count while the dictionary has that word under that pinyin; a prefix
    or a word pair while its key exists."""
    need = set()
    for kind, key, _val in recs:
        if kind == 0x80:
            need.add(WORD + key)
        elif kind == 0x9d:
            need.add(WORD + key.split(b'\x01', 1)[0])
        else:
            need.add(KINDS[kind] + key)
    got = db_get(d, sorted(need))
    texts = {}

    def has(py, wb):
        k = WORD + py
        if k not in texts:
            texts[k] = {r[0].encode('utf8') for r in words(got[k])} if got.get(k) else set()
        return wb in texts[k]

    out = []
    for kind, key, val in recs:
        if kind == 0x80:
            out.append(has(key, val[REC:]))
        elif kind == 0x9d:
            out.append(has(*key.split(b'\x01', 1)))
        else:
            out.append(got.get(KINDS[kind] + key) is not None)
    return out


def pick_live(d, plan, idxs, room):
    """From the plan positions `idxs`, in order, up to `room` whose record the dictionary still holds.

    Returns (positions taken, how many of idxs were looked at). After a few short rounds it settles for a
    smaller batch rather than reading on."""
    taken, looked = [], 0
    for _round in range(4):
        part = idxs[looked:looked + room - len(taken)]
        if not part:
            break
        alive = still_there(d, [plan[i] for i in part])
        taken += [i for i, ok in zip(part, alive) if ok]
        looked += len(part)
    return taken, looked


def inject(d, plan, marks, prog, want, now_ms, extra=(), refresh=False, fill=True, stop=None):
    """With the DB locked: queue up to `want` new actions and move the push clocks back. Returns a dict.

    `extra` plan positions (test words or a picked subset, pushed out of turn) go first and do not move the plan
    position; with `fill` off nothing else is taken from the plan to fill the batch, and with `stop` nothing at
    or past that plan position.
    `refresh` also moves back the two clocks of the group's full-sync info, which the engine otherwise
    fetches once an hour: that reply carries the oldest batch the server still keeps (head slot 15).
    """
    target, before, _cut = newest_log(d)        # a log with a torn end is left to the input method (Torn)
    got = db_get(d, [HEAD, META])
    assert got[HEAD] and got[META], ('the dictionary has no sync head or recorder counter yet: let it sync once '
                                     'by itself first (type a new word, wait a minute)')
    head = bytearray(unwrap(got[HEAD]))
    # numbered counters and clocks first, then length-prefixed strings (ids, and the upload address while a full
    # upload is pending); only the numbered part is touched and the rest is written back byte for byte
    assert len(head) >= 224, len(head)
    f = head_fields(head)
    zero, mx = struct.unpack('<QQ', unwrap(got[META]))
    cur = f[2]
    assert zero == 0 and cur <= mx, (zero, cur, mx)
    first_id = prog.get('first_id', FIRST_ID)
    flush_only = jumped = False
    if first_id and not prog.get('ids_settled') and mx < first_id - 1:
        if cur == mx:
            # first batch: jump clear of ids the server may already have seen from this Mac
            cur = mx = first_id - 1
            struct.pack_into('<Q', head, 16, cur)
            jumped = True
        else:
            # words typed since the last push are still queued under the old ids: let this cycle send them
            flush_only = True
    backlog = mx - cur
    room = 0 if flush_only else max(0, min(want, BATCH - backlog))
    extra_taken, extra_seen = pick_live(d, plan, list(extra), room)
    plan_taken, plan_seen = [], 0
    if fill and len(extra_taken) < room:
        end = min(x for x in (len(plan), trim_cap(marks), stop) if x is not None)
        plan_taken, plan_seen = pick_live(d, plan, range(prog['next'], max(prog['next'], end)), room - len(extra_taken))
    take = extra_taken + plan_taken
    first = mx + 1
    entries = []
    for n, i in enumerate(take):
        kind, key, val = plan[i]
        entries.append((act_key(first + n), wrap(build_action(3, key, val, first + n, kind))))
    new_mx = mx + len(take)
    back = now_ms - 3600 * 1000
    struct.pack_into('<Q', head, 5 * 8, min(f[5], back))
    struct.pack_into('<Q', head, 7 * 8, min(f[7], back))
    if refresh:
        old = now_ms - 2 * 3600 * 1000
        struct.pack_into('<Q', head, 13 * 8, min(f[13], old))
        struct.pack_into('<Q', head, 14 * 8, min(f[14], old))
    entries.append((META, wrap(struct.pack('<QQ', 0, new_mx))))
    entries.append((HEAD, wrap(bytes(head))))
    seq = last_seq(d) + 1
    with appending(target):         # taken back if it does not read back: the engine never sees half a batch
        wal_append(target, seq, entries)
        recs2, clean2, size2 = wal_scan(target)
        assert clean2 == size2 and len(recs2) == before + 1, 'the appended batch does not read back'
        check = db_get(d, [HEAD, META] + ([entries[0][0]] if take else []))
        assert check[HEAD] == entries[-1][1] and check[META] == entries[-2][1], 'the sync head does not read back'
        if take:
            assert check[entries[0][0]] == entries[0][1], 'the first queued action does not read back'
    return dict(cur=cur, mx=new_mx, queued=len(take), added=plan_seen, plan_queued=len(plan_taken),
                extra=len(extra_taken), extra_seen=extra_seen, extra_idx=extra_taken,
                skipped=extra_seen - len(extra_taken) + plan_seen - len(plan_taken), backlog=new_mx - cur,
                cloud=f[1], seq=seq, log=target.name, flush_only=flush_only, jumped=jumped)


def cycle(plan, marks, prog, want, wait=60, extra=(), refresh=False, fill=True, tag='marked', stop=None):
    d = check_ready(sync=True, db=marks.get('db'))
    helper('poke')                  # missing helper: say so before anything is stopped
    t0 = time.time()
    with engine_down(d):
        info = inject(d, plan, marks, prog, want, int(time.time() * 1000), extra, refresh, fill, stop)
        # still under the tools' lock: what trim.py reads has to be in step with what is queued
        prog['next'] += info['added']
        prog['cycles'] += 1
        if not info['flush_only']:
            prog['ids_settled'] = True
        save_progress(prog)
        note_extra(marks, plan, info['extra_idx'])
    held = time.time() - t0
    # one sync takes at most a batch off the queue. Whatever this tool queued sits inside the first batch (it only
    # adds while the queue has room), so a longer queue is the input method's own, and that batch is the goal
    target = min(info['mx'], info['cur'] + BATCH)
    seen = None
    t1 = time.time()
    pokes = 0
    next_poke = t1 + 1.2            # give the engine a moment to open the dictionary and log in
    while time.time() - t1 < wait:
        if time.time() >= next_poke and pokes < 9:
            try:
                poke()
            except (subprocess.TimeoutExpired, OSError):
                pass                # a wake-up that hangs is not worth ending a run for; the next one follows
            pokes += 1
            next_poke = time.time() + 4     # an early poke can land before the engine has logged in; try again soon
        time.sleep(0.3)
        try:
            _d, f, mx = st.snap()
        except Exception as e:  # noqa: BLE001
            seen = hide_words(repr(e))
            continue
        seen = (f[1], f[2], mx, f[15], f[13])
        if f[2] >= target:
            break
    took = time.time() - t1
    if refresh and isinstance(seen, tuple) and seen[1] >= target:
        # the batch is out; give the full-sync info reply a few seconds to land too
        t2 = time.time()
        while seen[4] < t0 * 1000 and time.time() - t2 < 6:
            time.sleep(0.3)
            try:
                _d, f, mx = st.snap()
            except Exception:  # noqa: BLE001
                continue
            seen = (f[1], f[2], mx, f[15], f[13])
    ok = isinstance(seen, tuple) and seen[1] >= target
    info['left'] = max(0, info['mx'] - seen[1]) if ok else info['backlog']      # still queued from before this cycle
    if ok:
        prog['pushed_to'] = prog['next']
        save_progress(prog)
    log('cycle %d: %s+%d%s%s (plan %d/%d) ids..%d backlog %d | down %.1fs, %s after %.1fs, %d pokes | cloud %s -> %s%s%s' % (
        prog['cycles'], 'flush ' if info['flush_only'] else '', info['plan_queued'],
        ' +%d %s' % (info['extra'], tag) if info['extra'] else '',
        ', %d skipped (no longer in the dictionary)' % info['skipped'] if info['skipped'] else '',
        prog['next'], len(plan), info['mx'], info['backlog'], held,
        'pushed' if ok else 'NOT pushed', took, pokes, info['cloud'], seen[0] if isinstance(seen, tuple) else seen,
        ', oldest kept %s (as of %s%s)' % (seen[3], ts(seen[4]), ', asked' if refresh else '') if isinstance(seen, tuple) else '',
        ' | the queue was longer than one batch: %d still waiting' % info['left'] if ok and info['left'] else ''))
    if not ok and source_is_wetype() is False:
        log('   the selected input source is not 微信输入法, so the wake-up went to another input method. Switch to '
            '微信输入法: what is queued then goes out by itself the next time you type.')
    return ok, info, seen


def records_for(plan, wordlist):
    """Plan positions of the given words: every word item with that text and the index and prefix records after it."""
    want = [x.encode() for x in wordlist]
    wanted = set(want)
    found = collections.defaultdict(list)
    for i, (kind, _key, val) in enumerate(plan):
        if kind == 0x80 and val[REC:] in wanted:
            found[val[REC:]].append(i)
            j = i + 1
            while j < len(plan) and plan[j][0] in (0x9d, 0x85):
                found[val[REC:]].append(j)
                j += 1
    missing = [str(n) for n, x in enumerate(want, 1) if x not in found]
    if missing:
        raise SystemExit('%d of the %d given word(s) are not in the plan (the plan is the dictionary as it was when '
                         '`feed.py plan` ran): argument number %s' % (len(missing), len(want), ', '.join(missing)))
    return [i for x in dict.fromkeys(want) for i in found[x]]


def subset_positions(plan, indices, edge):
    """Plan positions of the word items at `indices`, each with the index and prefix records that follow it, in
    plan order; whatever the main run has already queued (everything before `edge`) is left out."""
    out = []
    for i in sorted(set(indices)):
        j = i
        while True:
            if j >= edge:
                out.append(j)
            j += 1
            if j >= len(plan) or plan[j][0] not in (0x9d, 0x85):
                break
    return out


def may_run(idle_need):
    if voice_busy():
        return False
    return locked() or idle() >= idle_need


class Loop:
    """What `run` and `subset` share: when a cycle may start, and when the whole run has to stop."""

    def __init__(self, idle_need, floor):
        self.idle_need, self.floor = idle_need, floor
        self.fails = 0
        self.laters = 0
        self.done = 0
        self.lock_works = None      # can the engine be woken behind the lock screen? learned from the first try

    def wait(self):
        """True when a cycle may start now; False to end the run; None after sleeping (ask again)."""
        if STOP.exists():
            log('STOP file present; leaving')
            return False
        if self.lock_works is False and locked():
            time.sleep(10)
            return None
        if not may_run(self.idle_need):
            time.sleep(5)
            return None
        self.was_locked = locked()
        return True

    def later(self, why):
        """After a cycle that could not start and changed nothing. False when the run has to stop."""
        self.laters += 1
        if self.laters == 1:
            log('waiting:', why)
        if self.laters >= 24:
            log('no cycle could start for two minutes (%s); stopping for a look' % why)
            return False
        time.sleep(5)
        return True

    def after(self, ok, seen):
        """False when the run has to stop."""
        self.done += 1
        self.laters = 0
        if isinstance(seen, tuple) and seen[3] > self.floor:
            log('the server no longer keeps batches before %d (as of %s): stopping here, so that a device '
                'that has not pulled for a while can still catch up' % (seen[3], ts(seen[4])))
            return False
        if self.was_locked and locked():
            if self.lock_works is None:
                log('behind the lock screen the batch %s' % ('went out: carrying on while locked' if ok else
                                                             'did not go out: waiting for the screen to be unlocked'))
            self.lock_works = ok if self.lock_works is None else (self.lock_works and ok)
            if not ok:
                return True     # not a failure of the channel; the batch stays queued
        self.fails = 0 if ok else self.fails + 1
        if self.fails >= 5:
            log('five cycles in a row were not acknowledged; stopping for a look')
            return False
        return True


def not_taken(info):
    print('NO   not acknowledged within a minute: %d record(s) stay queued (up to id %d) and go out with the next '
          'sync that works. See references/troubleshooting.md before queuing more.' % (info['backlog'], info['mx']))
    return 1


def skipped_note(n):
    return '; %d skipped, no longer in the dictionary' % n if n else ''


def main():
    os.umask(0o077)
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    args = sys.argv[2:]
    if cmd == 'plan':
        make_plan(args)
        return
    if cmd not in ('status', 'once', 'mark', 'run', 'subset'):
        raise SystemExit(__doc__)
    o, rest = take_opts(args, to=None, cycles=10 ** 9, chunk=BATCH, idle=120, floor=1, refresh=60, first_id=-1)
    plan, marks = load_plan()
    prog = progress(marks)
    if cmd == 'status':
        print('plan', public(marks))
        print('progress', prog, '| trimmed at', trim_cap(marks))
        print(st.line())
        print('locked', locked(), '| idle %.0fs' % idle(), '| voice input', voice_busy())
        return
    if o['first_id'] >= 0 and prog.get('first_id') != o['first_id']:
        prog['first_id'] = o['first_id']        # a new choice opens the question of the jump again
        prog['ids_settled'] = False
    prog.setdefault('first_id', FIRST_ID)
    if cmd == 'once':
        if len(rest) > 1 or (rest and not rest[0].isdigit()):
            raise SystemExit('usage: feed.py once [N]   (N = how many new records, at most %d)' % BATCH)
        want = min(BATCH, int(rest[0])) if rest else BATCH
        ok, info, _seen = cycle(plan, marks, prog, want)
        if not ok:
            sys.exit(not_taken(info))
        if info['left']:
            print('WAIT nothing new was queued: the input method had more than one batch of its own records waiting. One '
                  'batch went out, %d are still queued. Run the command again.' % info['left'])
            sys.exit(2)
        if info['queued'] or want == 0:
            print('OK   %d new record(s) queued and taken by the server (plan position %d of %d%s)' % (
                info['queued'], prog['next'], len(plan), skipped_note(info['skipped'])))
            sys.exit(0)
        cap = trim_cap(marks)
        if info['flush_only']:
            why = 'words typed earlier were still waiting to sync and went out first. Run the command again.'
        elif info['skipped']:
            why = '%d plan record(s) are no longer in the dictionary and were passed over. Run the command again.' % info['skipped']
        elif prog['next'] >= len(plan):
            why = 'the whole plan has been queued.'
        elif cap is not None and prog['next'] >= cap:
            why = 'the plan has reached the position where the dictionary was trimmed (%d).' % cap
        else:
            why = 'the queue was full; what waited in it went out. Run the command again.'
        print('WAIT nothing new was queued: ' + why)
        sys.exit(2)
    if cmd == 'mark':
        if not rest:
            raise SystemExit('usage: feed.py mark WORD...')
        idxs = records_for(plan, rest)
        pos = tries = queued = skipped = 0
        ok, info = True, None
        while pos < len(idxs) and tries < 8 and ok:
            ok, info, _seen = cycle(plan, marks, prog, BATCH, extra=idxs[pos:], fill=False)
            pos += info['extra_seen']
            queued += info['extra']
            skipped += info['skipped']
            tries += 1
        if not ok:
            sys.exit(not_taken(info))
        if pos < len(idxs):
            print('WAIT %d of %d record(s) queued and taken so far: run the command again for the rest' % (queued, len(idxs)))
            sys.exit(2)
        if not queued:
            print('WAIT nothing was queued: none of these words is in the dictionary any more (%d record(s) passed over)' % skipped)
            sys.exit(2)
        print('OK   %d record(s) of %d word(s) queued and taken by the server%s' % (queued, len(set(rest)), skipped_note(skipped)))
        sys.exit(0)
    chunk = max(1, min(BATCH, o['chunk']))
    loop = Loop(o['idle'], o['floor'])
    try:
        pushing(cmd, o, rest, plan, marks, prog, chunk, loop)
    except KeyboardInterrupt:
        log('%s interrupted' % cmd)
        raise SystemExit(130) from None
    except (SystemExit, Exception) as e:  # noqa: BLE001
        log('%s stopped: %s: %s' % (cmd, type(e).__name__, e if isinstance(e, SystemExit) else hide_words(e)))
        raise


def pushing(cmd, o, rest, plan, marks, prog, chunk, loop):
    refresh_every = o['refresh']

    def refresh_now():
        return bool(refresh_every) and loop.done % refresh_every == 0

    if cmd == 'run':
        if rest:
            raise SystemExit('`run` takes options only (see the usage at the top of feed.py)')
        to = o['to']
        if to is None:
            if marks['words_total'] >= MANY_WORDS:
                raise SystemExit(
                    'this dictionary holds %d words. Pushing all of it brings the linked devices to the 100,000 words at '
                    'which WeType starts deleting words by itself (and syncs the deletions). Push the words used twice '
                    'or more and the word pairs with `--to stage2`, then pick and trim the once-used words (SKILL.md '
                    'step 5). `--to all` pushes everything regardless.' % marks['words_total'])
            to = 'all'
        try:
            to = len(plan) if to == 'all' else (marks[to] if to in ('stage1', 'stage2') else int(to))
        except ValueError:
            raise SystemExit('--to takes a plan position, stage1, stage2 or all') from None
        cap = trim_cap(marks)
        if cap is not None and to > cap:
            to = cap
            log('the dictionary was trimmed: pushing the plan no further than', to)
        while loop.done < o['cycles'] and prog['pushed_to'] < to:
            go = loop.wait()
            if go is False:
                break
            if go is None:
                continue
            if prog['next'] >= to and prog['pushed_to'] >= prog['next']:
                break
            room = min(chunk, to - prog['next']) if prog['next'] < to else 0
            try:
                ok, _info, seen = cycle(plan, marks, prog, room, refresh=refresh_now(), stop=to)
            except Later as e:
                if not loop.later(e):
                    break
                continue
            if not loop.after(ok, seen):
                break
        log('run ended: next', prog['next'], 'pushed_to', prog['pushed_to'], 'cycles', prog['cycles'])
        return
    if cmd == 'subset':
        if len(rest) != 1:
            raise SystemExit('usage: feed.py subset FILE   (JSON: {"indices": [plan index of a word item, ...]})')
        src = Path(rest[0]).resolve()
        try:
            spec = json.loads(src.read_text(encoding='utf-8'))
            indices = sorted({int(i) for i in spec['indices']})
        except (ValueError, KeyError, TypeError):
            raise SystemExit('%s is not a JSON file with {"indices": [...]}' % src.name) from None
        if spec.get('plan') not in (None, marks['id']):
            raise SystemExit('%s was made for another plan than the one in the state folder' % src.name)
        bad = sum(1 for i in indices if not 0 <= i < len(plan) or plan[i][0] != 0x80)
        if bad:
            raise SystemExit('%d of the %d indices are not word items of the plan' % (bad, len(indices)))
        digest = hashlib.sha256(json.dumps(indices).encode()).hexdigest()[:16]
        spf = src.with_suffix('.progress.json')
        if spf.exists():
            sp = json.loads(spf.read_text())
            if sp.get('plan') != marks['id'] or sp.get('digest') != digest:
                raise SystemExit('the saved position in %s belongs to another subset or plan. Move that file away to '
                                 'push this subset from its start.' % spf.name)
        else:
            # where the main run stands now decides what is left for the subset; kept, so that a resumed run
            # walks the very same list
            sp = dict(plan=marks['id'], digest=digest, edge=prog['next'], pos=0, cycles=0, skipped=0, flushed=True)
        edge = sp['edge']
        if edge < len(plan) and plan[edge][0] in (0x9d, 0x85):
            # the main run stopped between a word item and the records that belong to it: send those along
            j = edge
            while plan[j][0] != 0x80:
                j -= 1
            indices.append(j)
        idxs = subset_positions(plan, indices, edge)
        sp['total'] = len(idxs)
        log('subset %s: %d word items, %d records, starting at %d' % (src.name, len(set(indices)), len(idxs), sp['pos']))
        flushed = bool(sp.get('flushed', True))
        while sp['pos'] < len(idxs) or not flushed:
            go = loop.wait()
            if go is False:
                break
            if go is None:
                continue
            try:
                ok, info, seen = cycle(plan, marks, prog, chunk, extra=idxs[sp['pos']:], refresh=refresh_now(),
                                       fill=False, tag='picked')
            except Later as e:
                if not loop.later(e):
                    break
                continue
            sp['pos'] += info['extra_seen']
            sp['cycles'] += 1
            sp['skipped'] = sp.get('skipped', 0) + info['skipped']
            flushed = sp['flushed'] = bool(ok)
            save_json(spf, sp)
            if not loop.after(ok, seen):
                break
        log('subset run ended: %d of %d records done%s, %s; %d cycles' % (
            sp['pos'], len(idxs), ' (%d skipped: no longer in the dictionary)' % sp['skipped'] if sp.get('skipped') else '',
            'all acknowledged' if flushed else 'last batch NOT acknowledged yet', sp['cycles']))
        return


if __name__ == '__main__':
    main()
