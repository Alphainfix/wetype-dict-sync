"""Read-only status of the live WeType dictionary and its sync head. Safe while the input method runs: nothing
of WeType's is written.

usage: status.py check          is everything in place? (version, plain dictionary, switches, linked devices,
                                automatic update off, helpers)
       status.py update-off     record, in the state folder, that the user looked at the automatic update
                                switch in WeType settings and it shows off. Only needed while the settings
                                file holds no value for that switch (check says so). Run it only after the
                                user has looked.
       status.py devices        the linked devices as WeType lists them (no account or device ids)
       status.py [N [SECONDS]]  the sync line, N times, SECONDS apart (only changed lines are printed)

The sync line shows numbered counters and clocks of the sync head only. The head's tail holds strings, among them a
temporary upload address: never print head fields beyond slot 17.
"""
from wt import *


def export_sizes():
    """How many files a whole-dictionary upload or download has left in engine/group_sync, and their bytes."""
    n = size = 0
    for f in (BASE / 'engine/group_sync').rglob('*'):
        try:
            if f.is_file():
                n += 1
                size += f.stat().st_size
        except FileNotFoundError:
            pass
    return '%d files, %d bytes' % (n, size) if n else 'none'


def snap(tries=5):
    """(dictionary folder, head slots, recorder's highest id), read without locking; retried on races."""
    err = None
    for _ in range(tries):
        try:
            d = dbdir(LIVE)
            got = db_get(d, [HEAD, META])
            f = head_fields(unwrap(got[HEAD])) if got[HEAD] else None
            mx = struct.unpack('<QQ', unwrap(got[META]))[1] if got[META] else None
            return d, f, mx
        except (FileNotFoundError, ValueError, AssertionError, struct.error, IndexError) as e:  # engine mid-write
            err = e
            time.sleep(0.15)
    raise err


def sync_on():
    try:
        store = settings()
        return all(v is not False for v in switches(store).values()) and any(not x['is_self'] for x in devices(store))
    except RuntimeError:
        return None


def line():
    d, f, mx = snap()
    if f is None:
        return '%s ver=%s pids=%s | no sync head yet: the dictionary has never synced' % (time.strftime('%H:%M:%S'), version()[0], pids())
    found = [(p.name, p.stat().st_size) for p in logs(d)]
    return ('%s ver=%s pids=%s on=%s | cloud=%s (oldest kept %s, as of %s) pushed=%s max=%s | pushOK=%s pullOK=%s pushTry=%s pullTry=%s '
            'grp=%s/%s fullPush=%s/%s fullPull=%s/%s | logs=%s tables=%d exp=%s' % (
                time.strftime('%H:%M:%S'), version()[0], pids(), sync_on(), f[1], f[15], ts(f[13]), f[2], mx,
                ts(f[5]), ts(f[6]), ts(f[7]), ts(f[8]), ts(f[13]), ts(f[14]), ts(f[9]), ts(f[10]), ts(f[11]), ts(f[12]),
                found, len(list(d.glob('*.ldb'))), export_sizes()))


def check():
    ok = True

    def row(good, text, hint=''):
        nonlocal ok
        ok = ok and bool(good)
        print('%s %s%s' % ('ok  ' if good else 'NO  ', text, ('  -> ' + hint) if hint and not good else ''))

    v = version()
    row(v[0] in SUPPORTED, 'WeType %s (%s) installed' % v if v[1] else 'WeType installed',
        'these tools need %s: references/versions.md' % ', '.join(SUPPORTED))
    plain = (LIVE / 'db_path.conf').is_file()
    row(plain, 'plain dictionary at userDict/v5', 'sign in to WeChat in WeType settings, or see references/versions.md')
    row(bool(engine_pids()), 'input method process running', 'switch to 微信输入法 once in the menu bar')
    if (BIN / 'poke').is_file():
        source = source_is_wetype()
        if source is False:
            print('!!   the selected input source is not 微信输入法: feed.py wakes the input method through whichever '
                  'source is selected, so have the user switch to 微信输入法 before pushing')
        else:
            print('    selected input source: %s' % ('微信输入法' if source else 'could not be read'))
    try:
        store = settings()
        for name, on in switches(store).items():
            if on is None:
                print('??   %s: no value in the settings file (never touched); have the user look at 设置 → 跨设备' % name)
            else:
                row(on, '%s switched on' % name, '设置 → 跨设备')
        devs = devices(store)
        others = [x for x in devs if not x['is_self']]
        row(bool(others), '%d other linked device(s)' % len(others), '设置 → 跨设备 → 关联设备 (references/devices.md)')
        update = auto_update(store)
        if update == 'unknown' and update_confirmed():
            row(True, 'automatic update: no value in the settings file; off as the user confirmed (status.py update-off)')
        elif update == 'unknown':
            row(False, 'automatic update known to be off',
                'the settings file holds no value for the switch (never touched), so the tools that restart the '
                'input method refuse to run. Have the user look at the automatic update switch in WeType settings: '
                'if it is on, they switch it off; if it is off, run `python3 scripts/status.py update-off` '
                '(references/versions.md)')
        else:
            row(update == 'off', 'automatic update switched off',
                'WeType could replace this version in the middle of the work, so the tools that restart it refuse to '
                'run: have the user switch automatic update off in WeType settings (references/versions.md)')
    except RuntimeError as e:
        row(False, 'settings store readable', hide_words(e))
    for name in ('poke', 'tok', 'pos', 'ner'):
        row((BIN / name).is_file(), 'helper %s built' % name, 'run scripts/setup.sh')
    if plain:
        try:
            d, f, mx = snap()
            print('    dictionary folder: userDict/v5/<%d-digit id>; sync head %s' % (len(d.name), 'present' if f else 'absent (never synced)'))
            if f:
                print('    pull position %s, oldest batch the server keeps %s, own actions pushed up to %s of %s' % (f[1], f[15], f[2], mx))
        except Exception as e:  # noqa: BLE001
            row(False, 'dictionary readable', hide_words(repr(e)))
    print('    screen locked: %s | idle %.0f s | voice input recording: %s' % (locked(), idle(), voice_busy()))
    return ok


def confirm_update_off():
    """Record that the user looked at WeType's automatic update switch and it shows off. Accepted only while the
    settings file holds no value for the switch: a stored value always wins."""
    try:
        state = auto_update()
    except RuntimeError as e:
        raise SystemExit(hide_words(e)) from None
    if state == 'on':
        raise SystemExit('WeType\'s settings say that automatic update is switched on: have the user switch it off in '
                         'WeType settings. Nothing was recorded.')
    if state == 'off':
        print('WeType\'s settings already say that automatic update is switched off: nothing to record')
        return
    path = state_dir() / UPDATE_OK
    path.write_text('the user looked at the automatic update switch in WeType settings: it shows off\n')
    os.chmod(path, 0o600)
    print('recorded in %s: the user looked, and automatic update shows off. Delete that file to take it back.' % path)


def show_devices():
    devs = devices()
    if not devs:
        print('no linked devices')
    for x in devs:
        print('%-4s %-28s platform %-2s client %-12s linked %s' % (
            'this' if x['is_self'] else '', x['name'], x['platform'], x['client'],
            time.strftime('%Y-%m-%d %H:%M', time.localtime(x['bound'])) if x['bound'] else '-'))
    print('switches:', switches())


if __name__ == '__main__':
    a = sys.argv[1:]
    if a and a[0] == 'check':
        sys.exit(0 if check() else 1)
    if a and a[0] == 'update-off':
        confirm_update_off()
        sys.exit(0)
    if a and a[0] == 'devices':
        show_devices()
        sys.exit(0)
    if a and not a[0].isdigit():
        raise SystemExit(__doc__)
    n = int(a[0]) if a else 1
    gap = float(a[1]) if len(a) > 1 else 2
    prev = None
    for i in range(n):
        s = line()
        if s[9:] != prev:
            print(s, flush=True)
            prev = s[9:]
        if i + 1 < n:
            time.sleep(gap)
