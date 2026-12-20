"""MPRIS D-Bus reader using python-dbus (no playerctl dependency).

The bus and interface factory are injectable so unit tests run without a
session bus. All dbus types are converted to plain Python values.
"""
import time

try:
    import dbus  # type: ignore
except Exception:  # pragma: no cover - dbus missing on dev box
    dbus = None

MPRIS_PREFIX = 'org.mpris.MediaPlayer2.'
PLAYER_IFACE = 'org.mpris.MediaPlayer2.Player'
PROPS_IFACE = 'org.freedesktop.DBus.Properties'
OBJECT_PATH = '/org/mpris/MediaPlayer2'
DEFAULT_IGNORED = ('org.mpris.MediaPlayer2.playerctld',)


def to_python(value):
    """Recursively convert dbus wrapper types to str/int/float/bool/list/dict."""
    if isinstance(value, dict):
        return {to_python(k): to_python(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_python(v) for v in value]
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, str)):
        return value
    try:
        if hasattr(value, 'items'):
            return {to_python(k): to_python(v) for k, v in value.items()}
    except Exception:
        pass
    return str(value)


def normalize_props(props, position_us=0, player=''):
    """Convert MPRIS GetAll() props + Position into the wire playback state."""
    p = to_python(props or {})
    md = p.get('Metadata') or {}
    if not isinstance(md, dict):
        md = {}
    artists = md.get('xesam:artist') or []
    if isinstance(artists, (list, tuple)):
        artist = ', '.join(str(a) for a in artists if a is not None)
    else:
        artist = str(artists)
    try:
        length_ms = int(round(float(md.get('mpris:length') or 0) / 1000.0))
    except (TypeError, ValueError):
        length_ms = 0
    try:
        pos_ms = int(round(float(position_us or 0) / 1000.0))
    except (TypeError, ValueError):
        pos_ms = 0
    status = str(p.get('PlaybackStatus') or 'Stopped')
    try:
        rate = float(p.get('Rate') if p.get('Rate') is not None else 1.0)
    except (TypeError, ValueError):
        rate = 1.0
    try:
        volume = float(p.get('Volume') if p.get('Volume') is not None else 1.0)
    except (TypeError, ValueError):
        volume = 1.0
    return {
        'player': str(player),
        'playing': status == 'Playing',
        'status': status,
        'title': str(md.get('xesam:title') or ''),
        'artist': artist,
        'album': str(md.get('xesam:album') or ''),
        'artUrl': str(md.get('mpris:artUrl') or ''),
        'trackId': str(md.get('mpris:trackid') or ''),
        'lengthMs': max(0, length_ms),
        'posMs': max(0, pos_ms),
        'rate': rate,
        'volume': max(0.0, min(1.0, volume)),
        'canSeek': bool(p.get('CanSeek', False)),
        'sampledAt': time.monotonic(),
    }


COMMAND_ACTIONS = ('play_pause', 'next', 'previous', 'seek', 'set_volume')
SPOTIFY_NAME = 'org.mpris.MediaPlayer2.spotify'


def player_rank(state):
    """Sort key for choosing the player to read/control.

    Playing beats paused beats stopped; a player with media metadata beats an
    empty one (e.g. a Chromium tab that exposes MPRIS with no track); Spotify
    desktop wins remaining ties over other browser players.
    """
    status = str(state.get('status') or 'Stopped')
    has_media = bool(state.get('title') or state.get('artist'))
    player = str(state.get('player') or '')
    return (
        not bool(state.get('playing')),
        status == 'Stopped',
        not has_media,
        player != SPOTIFY_NAME,
        player,
    )


class MprisService:
    def __init__(self, bus=None, bus_factory=None, interface_factory=None,
                 ignored_players=DEFAULT_IGNORED):
        self._bus = bus
        self._bus_factory = bus_factory or (dbus.SessionBus if dbus is not None else None)
        self._interface_factory = interface_factory or (
            (lambda obj, iface: dbus.Interface(obj, iface)) if dbus is not None else None)
        self._ignored = set(ignored_players or ())

    def _get_bus(self):
        if self._bus is None:
            if self._bus_factory is None:
                raise RuntimeError('python-dbus tidak tersedia')
            self._bus = self._bus_factory()
        return self._bus

    def list_players(self, bus=None):
        b = bus or self._get_bus()
        names = [str(n) for n in b.list_names()
                 if str(n).startswith(MPRIS_PREFIX) and str(n) not in self._ignored]
        return sorted(names)

    def _props_interface(self, bus, name):
        obj = bus.get_object(name, OBJECT_PATH)
        iface = self._interface_factory(obj, PROPS_IFACE)
        return iface

    def read_player(self, name, bus=None):
        b = bus or self._get_bus()
        iface = self._props_interface(b, name)
        props = iface.GetAll(PLAYER_IFACE)
        try:
            pos_us = iface.Get(PLAYER_IFACE, 'Position')
        except Exception:
            pos_us = 0
        return normalize_props(props, pos_us, name)

    def poll(self, bus=None):
        """Return the best active player state (playing preferred), or None."""
        try:
            b = bus or self._get_bus()
            players = self.list_players(b)
        except Exception:
            return None
        states = []
        for name in players:
            try:
                states.append(self.read_player(name, b))
            except Exception:
                continue
        if not states:
            return None
        states.sort(key=player_rank)
        return states[0]

    # -- Two-way RPC (coffee table controls) --------------------------------
    def _player_name(self, bus):
        players = []
        for name in self.list_players(bus):
            try:
                st = self.read_player(name, bus)
            except Exception:
                continue
            players.append((st, name))
        if not players:
            return None, None
        players.sort(key=lambda row: player_rank(row[0]))
        return players[0][1], players[0][0]

    def send_command(self, action, position_ms=None, volume=None, bus=None):
        """Send a playback command to the best MPRIS player.

        Actions: play_pause, next, previous, seek (position_ms), set_volume
        (volume 0..1). Returns True on success; raises RuntimeError on failure.
        """
        if action not in COMMAND_ACTIONS:
            raise ValueError(f'aksi tidak dikenal: {action}')
        b = bus or self._get_bus()
        name, state = self._player_name(b)
        if not name:
            raise RuntimeError('tidak ada pemutar MPRIS')
        obj = b.get_object(name, OBJECT_PATH)
        player = self._interface_factory(obj, PLAYER_IFACE)
        if action == 'play_pause':
            player.PlayPause()
        elif action == 'next':
            player.Next()
        elif action == 'previous':
            player.Previous()
        elif action == 'seek':
            if position_ms is None:
                raise ValueError('seek butuh positionMs')
            pos_us = max(0, int(round(float(position_ms) * 1000.0)))
            track_id = (state or {}).get('trackId') or ''
            if track_id and hasattr(player, 'SetPosition'):
                player.SetPosition(_dbus_path(track_id), _dbus_int64(pos_us))
            else:
                player.Seek(_dbus_int64(pos_us))
        elif action == 'set_volume':
            if volume is None:
                raise ValueError('set_volume butuh volume')
            vol = max(0.0, min(1.0, float(volume)))
            props = self._interface_factory(obj, PROPS_IFACE)
            props.Set(PLAYER_IFACE, 'Volume', _dbus_double(vol))
        return True


def _dbus_double(value):
    return dbus.Double(value) if dbus is not None else float(value)


def _dbus_int64(value):
    return dbus.Int64(value) if dbus is not None else int(value)


def _dbus_path(value):
    return dbus.ObjectPath(value) if dbus is not None else str(value)
