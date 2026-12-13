"""Read-only model metadata probe. Called exclusively outside the GUI thread."""


def collect_model_details(profile):
    import core
    import backend_manager

    path = str(profile.get('path') or profile.get('match') or '—')
    result = dict(path=path, presence='Путь проверяется при запуске', backend=None,
                  launch=None, backend_error=None)
    try:
        backend = backend_manager.resolve(profile=profile)
        result['backend'] = {key: backend[key] for key in ('kind', 'name', 'id', 'server_bin')}
        kind = backend['kind']
        if kind == 'llama' and profile.get('path'):
            target = core.model_root() / profile['path']
            result['path'] = str(target)
            result['presence'] = '✓ GGUF найден' if target.is_file() else '⚠ Проверить GGUF'
        elif kind in ('strata', 'strata-cli'):
            try:
                target = (backend_manager.strata_config(profile) if kind == 'strata'
                          else backend_manager.strata_model_path(profile))
                result['path'] = str(target)
                result['presence'] = ('Legacy STRATA config: OK' if kind == 'strata'
                                      else '✓ STRATA model found')
            except Exception as exc:
                result['path'] = str(exc)
                result['presence'] = ('Legacy STRATA config: check' if kind == 'strata'
                                      else '⚠ STRATA model: check')
            if kind == 'strata-cli' and profile.get('strata_launch'):
                result['launch'] = backend_manager.strata_launch_settings(profile)
    except Exception as exc:
        result['backend_error'] = str(exc)
    return result


class ModelDetailsCache:
    """One selected profile at a time; invalidated results never reach the view."""
    def __init__(self, poller=None):
        if poller is None:
            from ui_monitor import CachedSnapshotPoller
            poller = CachedSnapshotPoller(collect_model_details, interval=15)
        self.poller = poller
        self.key = None
        self.profile = None
        self.data = None
        self.error = None

    def select(self, key, profile):
        if key != self.key:
            self.key = key
            self.profile = profile
            self.data = None
            self.error = None
            self.poller.invalidate()
        self.request()

    def request(self):
        if self.profile is not None:
            self.poller.request(self.profile)

    def poll(self, *, request=True):
        result = self.poller.take()
        if result is not None and self.profile is not None:
            self.error = result['error']
            self.data = result['data'] if not self.error else None
        # An invalidated in-flight job may have just released its slot.
        if request:
            self.request()
        return result is not None and self.profile is not None

    def close(self):
        self.poller.close()
