"""Android entry point for the real Pirates Online Classic client.

Panda's ``android_main`` has already mounted the APK ``assets/`` tree read-only
at ``/android_asset`` and (patched engine) exported the app-private files
directory as ``POC_ANDROID_FILES_DIR`` before Python starts.  This boot:

1. resolves that writable directory (before any game configuration loads),
2. extracts the bundled ``resources/`` and ``config/`` asset trees into it on
   first run, recreating the desktop layout the game expects
   (``<game>/config`` beside ``<files>/resources/phase_*``),
3. installs the bundled CA file for strict TLS verification,
4. then runs the game's own ``build/client_main.py`` entry with the isolated
   development server baked in at packaging time (``android_client.json``).

No game logic lives here; movement/camera/UI stay in the shared Python code.
"""

import hashlib
import json
import os
import sys
import time
import traceback

# NOTE: certifi is imported lazily in main() (after panda3d.core).  A
# top-level import here runs before the deploy stub's extension-module
# import hook is ready and fails on libpy.math; the freezer still scans
# function-level imports, so certifi + cacert.pem ship in the APK.

ASSET_ROOT = '/android_asset'
# State of the last fully verified extraction, written (atomically)
# only after every bundled file matches the packaged manifest.  The
# manifest carries a content_id derived from its own entries (see
# prepare_game.py), so an APK upgrade is detected by content, never
# by a hardcoded marker name that someone must remember to bump.
EXTRACT_STATE = '.poc-assets-state.json'
TMP_SUFFIX = '.poc-tmp'
CLIENT_JSON = 'config/android_client.json'


def log(message):
    print('POC_ANDROID_BOOT %s' % message, flush=True)


def files_dir():
    """App-private writable directory, resolved before the game starts."""
    candidates = []
    env = os.environ.get('POC_ANDROID_FILES_DIR')
    if env:
        candidates.append(env)
    # Stock (unpatched) engine fallback: the well-known per-package path.
    candidates.append('/data/user/0/online.piratesclassic.androiddev/files')
    candidates.append('/data/data/online.piratesclassic.androiddev/files')
    for candidate in candidates:
        try:
            os.makedirs(candidate, exist_ok=True)
            probe = os.path.join(candidate, '.poc-write-probe')
            with open(probe, 'w') as stream:
                stream.write('ok')
            os.unlink(probe)
            return candidate
        except OSError:
            continue
    raise RuntimeError('No writable Android files directory found')


def manifest_entries(manifest, section):
    """Normalize one manifest section to [(relpath, size, sha256)].

    Current manifests carry {'path', 'size', 'sha256'} dicts; plain
    string entries (unknown size/hash) are rewritten unconditionally.
    Hash verification (not size alone) is required: config flips
    like 'skip-tutorial #t' -> '#f' are same-size content changes.
    """
    entries = []
    for item in manifest.get('sections', {}).get(section, []):
        if isinstance(item, dict):
            entries.append((item['path'], item.get('size'),
                            item.get('sha256')))
        else:
            entries.append((item, None, None))
    return entries


def manifest_content_id(manifest):
    """Recompute the manifest content id from its entries.

    Matches prepare_game.py: SHA-256 over sorted
    'section/path:sha256' lines.  Detects both APK upgrades (new
    content -> new id) and a corrupted packaged manifest.
    """
    digest = hashlib.sha256()
    for section in sorted(manifest.get('sections', {})):
        for relpath, size, sha256 in sorted(manifest_entries(manifest, section)):
            digest.update(('%s/%s:%s\n'
                           % (section, relpath, sha256 or size)).encode())
    return digest.hexdigest()


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write(target, data):
    """Write via a sibling temp file + os.replace (crash-safe)."""
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = target + TMP_SUFFIX
    try:
        with open(tmp, 'wb') as stream:
            stream.write(data)
            stream.flush()
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def extract_tree(vfs, asset_prefix, entries, dst, prune=False):
    """Bring dst in line with the manifest entries for one tree.

    Files whose on-disk size already matches are kept; missing or
    changed files are (re)written atomically, so a crash mid-write
    can never leave a truncated file at the real path -- the next
    boot simply rewrites it.  With prune=True, files under dst that
    are not in this bundle are removed (bundled-resource trees
    only; the config tree is never pruned so player files survive
    upgrades).  Leftover temp files from a crashed run are always
    cleaned.  Returns (written, kept, pruned) counts.
    """
    from panda3d.core import Filename

    written = kept = pruned = 0
    wanted = set()
    for relpath, size, sha256 in entries:
        wanted.add(relpath)
        target = os.path.join(dst, relpath)
        if os.path.isfile(target):
            if sha256 is not None:
                if _file_sha256(target) == sha256:
                    kept += 1
                    continue
            elif size is not None and os.path.getsize(target) == size:
                kept += 1
                continue
        src = asset_prefix.rstrip('/') + '/' + relpath
        data = vfs.readFile(Filename(src), True)
        if data is None:
            raise RuntimeError('Unreadable asset: %s' % src)
        _atomic_write(target, data)
        written += 1
    if os.path.isdir(dst):
        for dirpath, _dirnames, filenames in os.walk(dst):
            for name in filenames:
                path = os.path.join(dirpath, name)
                if name.endswith(TMP_SUFFIX):
                    os.unlink(path)
                elif prune:
                    rel = os.path.relpath(path, dst)
                    if rel not in wanted:
                        os.unlink(path)
                        pruned += 1
    return written, kept, pruned


def ensure_extracted(vfs, manifest, resources_dir, game_dir, state_path):
    """Refresh all bundled trees to match the packaged manifest.

    Idempotent and upgrade-aware: unchanged files are kept, changed
    bundled files (resources, config defaults, dclass, CA bundle)
    are refreshed, and the player's personal.prc is never touched.
    The state file is (re)written atomically only after every tree
    verifies, and records the manifest content id it verified.
    """
    content_id = manifest_content_id(manifest)
    if manifest.get('content_id') not in (None, content_id):
        log('WARNING packaged manifest content_id mismatch '
            '(packaged %s, computed %s); trusting computed id'
            % (manifest.get('content_id')[:12], content_id[:12]))
    t0 = time.time()
    totals = []
    for section, prefix, dst, prune in (
            ('resources', ASSET_ROOT + '/resources', resources_dir, True),
            ('config', ASSET_ROOT + '/config',
             os.path.join(game_dir, 'config'), False),
            ('dclass', ASSET_ROOT + '/astron/dclass',
             os.path.join(game_dir, 'astron', 'dclass'), True)):
        written, kept, pruned = extract_tree(
            vfs, prefix, manifest_entries(manifest, section), dst,
            prune=prune)
        totals.append('%s=%d new/changed, %d kept, %d pruned'
                      % (section, written, kept, pruned))
    state = {'version': 1, 'content_id': content_id,
             'verified_at': int(time.time())}
    _atomic_write(state_path,
                  json.dumps(state, sort_keys=True).encode('utf-8'))
    log('bundled assets verified (%s) in %.1fs [content %s]'
        % (', '.join(totals), time.time() - t0, content_id[:12]))
    return content_id


def install_cacert(vfs, dst):
    """Install the bundled CA file at dst, refreshing it when changed.

    Returns True when the file was (re)written.  Comparison is by
    content hash, so a stale CA bundle from an older APK is replaced
    on upgrade while an unchanged one is left alone.
    """
    from panda3d.core import Filename

    data = vfs.readFile(Filename(ASSET_ROOT + '/cacert.pem'), True)
    if data is None:
        raise RuntimeError('Unreadable asset: cacert.pem')
    if os.path.isfile(dst):
        with open(dst, 'rb') as stream:
            if hashlib.sha256(stream.read()).digest() == \
                    hashlib.sha256(data).digest():
                return False
    _atomic_write(dst, data)
    return True


def read_asset_manifest(vfs):
    from panda3d.core import Filename

    raw = vfs.readFile(Filename(ASSET_ROOT + '/extract-manifest.json'), True)
    if raw is None:
        raise RuntimeError('Missing packaged extraction manifest')
    return json.loads(raw.decode('utf-8'))


def read_asset_json(vfs):
    from panda3d.core import Filename

    raw = vfs.readFile(Filename(ASSET_ROOT + '/' + CLIENT_JSON), True)
    if raw is None:
        raise RuntimeError('Missing packaged client config: %s' % CLIENT_JSON)
    return json.loads(raw.decode('utf-8'))


_poc_bridges = {'installed': False, 'keyboard': None, 'audio': None}


def _import_keyboard_module():
    """Import android_game_keyboard, working around the frozen app's
    missing ``_sysconfigdata__android_*`` module (ctypes imports
    sysconfig, which looks the data module up by Android platform
    name; the freezer only ships the host ``__x86_64_linux_gnu``
    variant).  Aliasing it under the Android names is enough for
    ctypes to import; the values are never used for path decisions.
    """
    try:
        import importlib
        _scd = importlib.import_module('_sysconfigdata__linux_x86_64-linux-gnu')
    except Exception:
        _scd = None
    if _scd is not None:
        for alias in ('_sysconfigdata__android_x86_64-linux-android',
                      '_sysconfigdata__android_arm64-linux-android'):
            sys.modules.setdefault(alias, _scd)
    import android_game_keyboard
    return android_game_keyboard


def _install_android_bridges(base):
    """Wire host bridges onto ShowBase once it exists (best-effort)."""
    from direct.showbase.DirectObject import DirectObject

    keyboard_mod = None
    try:
        keyboard_mod = _import_keyboard_module()
    except Exception:
        traceback.print_exc()

    # WindowInsets -> SafeArea provider (read by SafeArea.androidFractions).
    if keyboard_mod is not None:
        try:
            base.androidSafeAreaFractions = keyboard_mod.safe_area_fractions
        except Exception:
            traceback.print_exc()

    # Soft keyboard bridge (patched engine only; missing symbols on a
    # stock wheel just leave IME unavailable, hardware keys still work).
    if keyboard_mod is not None:
        try:
            _poc_bridges['keyboard'] = keyboard_mod.create_bridge()
            log('android IME keyboard bridge installed')
        except Exception:
            traceback.print_exc()

    # Audio: app pause/resume + audio-focus -> ShowBase global audio
    # override.  Two independent booleans dedupe the raw events (PAUSE
    # and FOCUS_LOSS commonly arrive together on focus loss).
    class _AudioBridge(DirectObject):
        def __init__(self, show_base):
            DirectObject.__init__(self)
            self.show_base = show_base
            self.app_paused = False
            self.focus_held = True
            self.accept('poc-app-pause', self._set_paused)
            self.accept('poc-app-resume', self._set_resumed)
            self.accept('poc-audio-focus-loss', self._focus_lost)
            self.accept('poc-audio-focus-gain', self._focus_gained)
            self.accept('poc-audio-focus-duck', self._focus_duck)

        def _apply(self):
            try:
                if self.app_paused or not self.focus_held:
                    self.show_base.disableAllAudio()
                else:
                    self.show_base.enableAllAudio()
            except Exception:
                traceback.print_exc()

        def _set_paused(self, *args):
            if not self.app_paused:
                self.app_paused = True
                log('poc-app-pause: disabling audio')
                self._apply()

        def _set_resumed(self, *args):
            if self.app_paused:
                self.app_paused = False
                log('poc-app-resume: restoring audio')
                self._apply()

        def _focus_lost(self, *args):
            if self.focus_held:
                self.focus_held = False
                log('audio focus lost: disabling audio')
                self._apply()

        def _focus_gained(self, *args):
            if not self.focus_held:
                self.focus_held = True
                log('audio focus gained: restoring audio')
                self._apply()

        def _focus_duck(self, *args):
            # Ducking would need a volume ramp; v1 logs only and keeps
            # playing (OpenAL has no duck primitive exposed here).
            log('audio focus duck (kept playing)')

    try:
        _poc_bridges['audio'] = _AudioBridge(base)
    except Exception:
        traceback.print_exc()

    # One-time audio manager report (NullAudioManager fallback shows here).
    try:
        music = getattr(base, 'musicManager', None)
        sfx = (getattr(base, 'sfxManagerList', None) or [None])[0]
        log('audio managers: music=%s valid=%s sfx=%s valid=%s' % (
            type(music).__name__, getattr(music, 'isValid', lambda: '?')(),
            type(sfx).__name__, getattr(sfx, 'isValid', lambda: '?')()))
    except Exception:
        traceback.print_exc()

    # SafeArea may already have installed with zero insets (provider
    # was set only now); re-apply so fractions take effect at once.
    try:
        safe_area = getattr(base, 'safeArea', None)
        if safe_area is not None:
            safe_area.apply()
            log('safe area insets=%r' % (safe_area.insets,))
    except Exception:
        traceback.print_exc()
    return True


def _poc_tick():
    if not _poc_bridges['installed']:
        import builtins
        base = getattr(builtins, 'base', None)
        if base is None:
            return
        try:
            _poc_bridges['installed'] = _install_android_bridges(base)
        except Exception:
            traceback.print_exc()
            _poc_bridges['installed'] = True  # don't retry every frame
            return
    bridge = _poc_bridges.get('keyboard')
    if bridge is not None:
        try:
            bridge.tick()
        except Exception:
            traceback.print_exc()
            _poc_bridges['keyboard'] = None


def install_android_pump():
    """Run _poc_tick once per TaskManager yield (once per frame)."""
    from direct.task.Task import TaskManager

    original = TaskManager.doYield

    def pump(self, frame_start_time, next_task_time):
        _poc_tick()
        return original(self, frame_start_time, next_task_time)

    TaskManager.doYield = pump
    log('android bridge pump installed')


def main():
    start = time.time()
    os.environ.setdefault('POC_ANDROID', '1')
    root = files_dir()
    os.environ['POC_ANDROID_FILES_DIR'] = root
    game_dir = os.path.join(root, 'PiratesOnlineClassic')
    resources_dir = os.path.join(root, 'resources')
    for path in (game_dir, os.path.join(game_dir, 'config'),
                 os.path.join(game_dir, 'build'),
                 os.path.join(game_dir, 'logs'), resources_dir):
        os.makedirs(path, exist_ok=True)
    log('files_dir=%s game_dir=%s' % (root, game_dir))

    # Importing panda3d.core initialises Panda's VFS (assets already mounted
    # by android_main) without opening a window or loading game config.
    from panda3d.core import Filename, VirtualFileSystem

    import certifi  # noqa: F401  (freezer: ship certifi + cacert.pem asset)

    vfs = VirtualFileSystem.getGlobalPtr()
    client = read_asset_json(vfs)
    log('packaged client config server=%s username=%s'
        % (client.get('server'), client.get('username')))

    # Refresh bundled resources/config/dclass to the packaged manifest
    # (no-op for unchanged files; upgrades roll changed files forward
    # without touching player prefs such as config/personal.prc).
    manifest = read_asset_manifest(vfs)
    ensure_extracted(vfs, manifest, resources_dir, game_dir,
                     os.path.join(root, EXTRACT_STATE))

    # Frozen builds run with __debug__ False, so resource lookups use
    # "phase_N/..." relative to the game dir instead of
    # "../resources/phase_N/...".  Symlink the phases into the game dir,
    # mirroring the desktop .mf mount at the game folder.
    for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5'):
        link = os.path.join(game_dir, phase)
        target = os.path.join(resources_dir, phase)
        if os.path.islink(link) or not os.path.exists(link):
            if os.path.lexists(link):
                os.unlink(link)
            os.symlink(target, link)

    # personal.prc must exist and stay empty (writable game config slot).
    personal = os.path.join(game_dir, 'config', 'personal.prc')
    if not os.path.isfile(personal):
        open(personal, 'w').close()

    # Strict TLS: point Python/requests at the bundled Mozilla CA file
    # (certifi's cacert.pem is special-cased to the assets root by
    # bdist_apps), extracted to writable storage.  Verification stays ON.
    cacert_src = Filename(ASSET_ROOT + '/cacert.pem')
    if vfs.isRegularFile(cacert_src):
        cacert_dst = os.path.join(root, 'cacert.pem')
        # Refresh on every launch when the bundled CA file changed
        # (APK upgrades carry newer CA bundles); never install a
        # partial file (atomic write in install_cacert).
        install_cacert(vfs, cacert_dst)
        os.environ['SSL_CERT_FILE'] = cacert_dst
        os.environ['REQUESTS_CA_BUNDLE'] = cacert_dst
        # Frozen certifi has no readable package path for
        # importlib.resources; point where() at the extracted bundle.
        try:
            import certifi
            import certifi.core
            certifi.where = lambda: cacert_dst
            certifi.core.where = lambda: cacert_dst
        except Exception:
            traceback.print_exc()
        # Panda's HTTPClient does not honor SSL_CERT_FILE on Android
        # (its OpenSSL has no default cert store); load explicitly.
        try:
            from panda3d.core import HTTPClient
            loaded = HTTPClient().loadCertificates(cacert_dst)
            log('loaded bundled CA into HTTPClient (result=%r)' % (loaded,))
        except Exception:
            traceback.print_exc()
        log('bundled CA file installed for verified TLS')

    os.environ['POC_USERNAME'] = client.get('username', 'android-dev')
    if client.get('server'):
        os.environ['POC_GAMESERVER'] = client['server']
    os.environ.setdefault('POC_GAME_DIR', game_dir)
    os.chdir(game_dir)
    # Panda's VFS has its own cwd, captured when the engine initialised
    # (before our chdir).  Relative VFS paths ("../resources/...",
    # "phase_2/etc/...") resolve against it, so point it at the game dir
    # exactly like the desktop launcher's working directory.
    vfs.chdir(Filename(game_dir))
    sys.path.insert(0, game_dir)

    # Load the GLES2 display module and create the default pipe up front:
    # on Android the plugin must be registered before ShowBase asks for a
    # pipe during PiratesBase construction.
    try:
        from panda3d.core import (ConfigVariableString,
                                  GraphicsPipeSelection, loadPrcFile,
                                  loadPrcFileData)
        loadPrcFileData('android-display', '''
load-display pandagles2
aux-display pandagles
audio-library-name p3openal_audio
notify-level-display info
notify-level-gles2 info
notify-level-androiddisplay info
notify-level-glgsg info
notify-level-audio info
''')
        loadPrcFile('config/general.prc')
        selection = GraphicsPipeSelection.getGlobalPtr()
        pipe_types = selection.getNumPipeTypes()
        pipe_names = [selection.getPipeType(i).getName()
                      for i in range(pipe_types)]
        log('load-display=%r pipes=%r' % (
            ConfigVariableString('load-display', '').getValue(), pipe_names))
        pipe = selection.makeDefaultPipe()
        log('makeDefaultPipe -> %r' % (pipe,))
    except Exception:
        traceback.print_exc()

    # NOTE: the OpenAL/ffmpeg plugins are pre-loaded by PandaActivity's
    # static initializer (patched engine): Panda's DsoLoader dlopens
    # them by plain soname, which cannot search the app library
    # directory on Android (extractNativeLibs=false) and otherwise
    # silently falls back to the null audio manager.

    # Verified TLS is a hard requirement (never disabled): record the
    # HTTPClient verification mode in the boot log on every launch.
    try:
        from panda3d.core import HTTPClient
        log('HTTPClient verify-ssl=%r (VS_normal=%r)'
            % (HTTPClient().getVerifySsl(), HTTPClient.VS_normal))
    except Exception:
        traceback.print_exc()

    # Compatibility shims: Panda's PythonUtil installs exceptionLogged /
    # printStack / profiled / traceFunctionCall only under __debug__, and
    # frozen apps run optimised (__debug__ False) while game code still
    # references them.  Install no-op debug helpers (boot-only; desktop
    # behaviour is unchanged).
    try:
        import builtins

        import direct.showbase.PythonUtil as python_util

        def _noop_decorator(append=True, **kwargs):
            def deco(fn):
                return fn
            return deco

        def _noop(*args, **kwargs):
            return None

        class _DummyStackTrace:
            def __init__(self, *args, **kwargs):
                pass

            def __str__(self):
                return ''

        def _decorator_factory(*args, **kwargs):
            def deco(fn):
                return fn
            return deco

        shims = {
            'exceptionLogged': _noop_decorator,
            'profiled': _noop_decorator,
            'printStack': _noop,
            'printReverseStack': _noop,
            'printVerboseStack': _noop,
            'traceFunctionCall': _noop,
            'traceParentCall': _noop,
            'stackEntryInfo': _noop,
            'lineInfo': _noop,
            'callerInfo': _noop,
            'lineTag': _noop,
            'quickProfile': _decorator_factory,
            'report': _decorator_factory,
            'StackTrace': _DummyStackTrace,
        }
        for name, fn in shims.items():
            if not hasattr(python_util, name):
                setattr(python_util, name, fn)
            if not hasattr(builtins, name):
                setattr(builtins, name, fn)
        log('installed frozen-debug compatibility shims')
    except Exception:
        traceback.print_exc()

    # Android host bridges, pumped from TaskManager.doYield (the iOS
    # boot uses the same hook): once ShowBase exists they publish
    # WindowInsets fractions to SafeArea, drive the soft-keyboard
    # bridge, and map app-pause/audio-focus events onto ShowBase's
    # disableAllAudio/enableAllAudio.  All best-effort: a stock
    # (unpatched) engine without the JNI bridge just logs and plays.
    try:
        install_android_pump()
    except Exception:
        traceback.print_exc()

    # Dev-only TLS probe: if config/poc_tls_probe.txt exists (placed
    # via adb run-as on a debuggable build; never shipped), fetch the
    # URL inside it with strict verification through both requests
    # and Panda's HTTPClient, log the outcome, and remove the file.
    try:
        probe_file = os.path.join(game_dir, 'config', 'poc_tls_probe.txt')
        if os.path.isfile(probe_file):
            with open(probe_file) as stream:
                probe_url = stream.read().strip()
            os.unlink(probe_file)
            from panda3d.core import HTTPClient
            http = HTTPClient()
            log('TLS probe verify-ssl=%r (VS_normal=%r)'
                % (http.getVerifySsl(), HTTPClient.VS_normal))
            try:
                import requests
                resp = requests.get(probe_url, timeout=10)
                log('TLS probe requests %s -> HTTP %s'
                    % (probe_url, resp.status_code))
            except Exception as exc:
                log('TLS probe requests %s -> REJECTED %r'
                    % (probe_url, exc))
            try:
                chan = http.getDocument(probe_url)
                deadline = time.time() + 10
                while time.time() < deadline and not chan.isDownloadComplete():
                    time.sleep(0.1)
                log('TLS probe HTTPClient %s -> status=%s bytes=%d'
                    % (probe_url, chan.getStatusCode(),
                       chan.getBytesDownloaded()))
            except Exception as exc:
                log('TLS probe HTTPClient %s -> REJECTED %r'
                    % (probe_url, exc))
    except Exception:
        traceback.print_exc()

    log('starting client_main (%.1fs elapsed)' % (time.time() - start))

    # FreezeTool's module finder scans client_main's own (function-level)
    # imports too, so the chain build.client_main -> PiratesStart -> game
    # modules is frozen without executing PiratesStart here.
    import build.client_main as client_main

    sys.argv = ['client_main.py', '--game-dir', game_dir,
                '--username', os.environ['POC_USERNAME']]
    if os.environ.get('POC_GAMESERVER'):
        sys.argv += ['--server', os.environ['POC_GAMESERVER']]
    return client_main.main()


if __name__ == '__main__':
    try:
        sys.exit(main() or 0)
    except BaseException:
        traceback.print_exc()
        # Also mirror the traceback into the writable log dir for adb pulls.
        try:
            root = os.environ.get('POC_ANDROID_FILES_DIR', '/tmp')
            path = os.path.join(root, 'PiratesOnlineClassic', 'logs',
                                'android-boot-crash.log')
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'a') as stream:
                traceback.print_exc(file=stream)
        except Exception:
            pass
        raise
