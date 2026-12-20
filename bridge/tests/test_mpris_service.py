import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from bridge.mpris_service import (  # noqa: E402
    MprisService, normalize_props, PLAYER_IFACE, PROPS_IFACE,
)


class FakeProps:
    def __init__(self, props, position_us=0):
        self.props = props
        self.position_us = position_us

    def GetAll(self, iface):
        assert iface == PLAYER_IFACE
        return dict(self.props)

    def Get(self, iface, name):
        assert name == 'Position'
        return self.position_us


class FakeBus:
    def __init__(self, players):
        self.players = players  # name -> FakeProps

    def list_names(self):
        return ['org.freedesktop.DBus'] + list(self.players.keys()) + [
            'org.mpris.MediaPlayer2.playerctld']

    def get_object(self, name, path):
        assert path == '/org/mpris/MediaPlayer2'
        return name


def sample_props(status='Playing', title='Monza', length_us=215_000_000):
    return {
        'PlaybackStatus': status,
        'Rate': 1.0,
        'Volume': 0.65,
        'CanSeek': True,
        'Metadata': {
            'xesam:title': title,
            'xesam:artist': ['Scuderia', 'Test'],
            'xesam:album': 'Track Days',
            'mpris:length': length_us,
            'mpris:artUrl': 'file:///tmp/art.png',
            'mpris:trackid': '/org/mpris/track/1',
        },
    }


class NormalizePropsTests(unittest.TestCase):
    def test_normalizes_metadata_and_timing(self):
        state = normalize_props(sample_props(), position_us=42_500_000,
                                player='org.mpris.MediaPlayer2.spotify')
        self.assertTrue(state['playing'])
        self.assertEqual(state['title'], 'Monza')
        self.assertEqual(state['artist'], 'Scuderia, Test')
        self.assertEqual(state['album'], 'Track Days')
        self.assertEqual(state['artUrl'], 'file:///tmp/art.png')
        self.assertEqual(state['lengthMs'], 215000)
        self.assertEqual(state['posMs'], 42500)
        self.assertAlmostEqual(state['volume'], 0.65)
        self.assertTrue(state['canSeek'])

    def test_stopped_and_missing_fields_are_safe(self):
        state = normalize_props({'PlaybackStatus': 'Stopped'}, player='p')
        self.assertFalse(state['playing'])
        self.assertEqual(state['title'], '')
        self.assertEqual(state['artist'], '')
        self.assertEqual(state['lengthMs'], 0)
        self.assertEqual(state['posMs'], 0)


class MprisServiceTests(unittest.TestCase):
    def _service(self, players):
        bus = FakeBus(players)
        return MprisService(
            bus=bus,
            interface_factory=lambda obj, iface: players[obj])

    def test_poll_skips_ignored_playerctld_and_reads_player(self):
        svc = self._service({
            'org.mpris.MediaPlayer2.spotify': FakeProps(sample_props(), 1000),
        })
        state = svc.poll()
        self.assertIsNotNone(state)
        self.assertEqual(state['player'], 'org.mpris.MediaPlayer2.spotify')
        self.assertEqual(state['posMs'], 1)

    def test_poll_prefers_playing_player_over_paused_one(self):
        svc = self._service({
            'org.mpris.MediaPlayer2.a_paused': FakeProps(
                sample_props(status='Paused', title='Paused Track')),
            'org.mpris.MediaPlayer2.z_playing': FakeProps(
                sample_props(status='Playing', title='Playing Track')),
        })
        state = svc.poll()
        self.assertEqual(state['title'], 'Playing Track')
        self.assertTrue(state['playing'])

    def test_poll_prefers_paused_player_with_media_over_stopped_empty_player(self):
        svc = self._service({
            'org.mpris.MediaPlayer2.chromium.instance1': FakeProps(
                {'PlaybackStatus': 'Stopped'}),
            'org.mpris.MediaPlayer2.spotify': FakeProps(
                sample_props(status='Paused', title='Paused Track')),
        })
        state = svc.poll()
        self.assertEqual(state['player'], 'org.mpris.MediaPlayer2.spotify')
        self.assertEqual(state['title'], 'Paused Track')
        self.assertFalse(state['playing'])

    def test_poll_returns_none_when_no_players_or_bus_error(self):
        svc = self._service({})
        self.assertIsNone(svc.poll())

        class BrokenBus:
            def list_names(self):
                raise RuntimeError('no session bus')

        self.assertIsNone(MprisService(bus=BrokenBus()).poll())


class FakePlayerIface:
    def __init__(self, props, position_us=0):
        self.props = props
        self.position_us = position_us
        self.calls = []

    def GetAll(self, iface):
        return dict(self.props)

    def Get(self, iface, name):
        return self.position_us

    def PlayPause(self):
        self.calls.append(('PlayPause',))

    def Next(self):
        self.calls.append(('Next',))

    def Previous(self):
        self.calls.append(('Previous',))

    def SetPosition(self, track_id, pos_us):
        self.calls.append(('SetPosition', str(track_id), int(pos_us)))

    def Set(self, iface, name, value):
        self.calls.append(('Set', iface, name, float(value)))


class MprisCommandTests(unittest.TestCase):
    def _service(self, ifaces):
        bus = FakeBus(ifaces)
        return MprisService(
            bus=bus,
            interface_factory=lambda obj, iface: ifaces[obj]), ifaces

    def test_transport_commands_hit_best_player(self):
        iface = FakePlayerIface(sample_props())
        svc, ifaces = self._service({'org.mpris.MediaPlayer2.spotify': iface})
        svc.send_command('play_pause')
        svc.send_command('next')
        svc.send_command('previous')
        self.assertEqual(iface.calls, [('PlayPause',), ('Next',), ('Previous',)])

    def test_command_after_pause_still_targets_spotify_not_empty_chromium(self):
        spotify = FakePlayerIface(sample_props(status='Paused', title='Paused Track'))
        chromium = FakePlayerIface({'PlaybackStatus': 'Stopped'})
        svc, _ = self._service({
            'org.mpris.MediaPlayer2.chromium.instance1': chromium,
            'org.mpris.MediaPlayer2.spotify': spotify,
        })
        svc.send_command('play_pause')
        self.assertEqual(spotify.calls, [('PlayPause',)])
        self.assertEqual(chromium.calls, [])

    def test_seek_uses_set_position_with_track_id(self):
        iface = FakePlayerIface(sample_props())
        svc, _ = self._service({'org.mpris.MediaPlayer2.spotify': iface})
        svc.send_command('seek', position_ms=12345)
        self.assertEqual(iface.calls[-1],
                         ('SetPosition', '/org/mpris/track/1', 12345000))

    def test_set_volume_clamps_value(self):
        iface = FakePlayerIface(sample_props())
        svc, _ = self._service({'org.mpris.MediaPlayer2.spotify': iface})
        svc.send_command('set_volume', volume=1.8)
        self.assertEqual(iface.calls[-1], ('Set', PLAYER_IFACE, 'Volume', 1.0))

    def test_unknown_action_and_missing_player_fail(self):
        iface = FakePlayerIface(sample_props())
        svc, _ = self._service({'org.mpris.MediaPlayer2.spotify': iface})
        with self.assertRaises(ValueError):
            svc.send_command('nope')
        empty, _ = self._service({})
        with self.assertRaises(RuntimeError):
            empty.send_command('play_pause')


if __name__ == '__main__':
    unittest.main()
