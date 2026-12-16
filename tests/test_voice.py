import io
import os
import sys
import tempfile
import unittest
import wave

from handglide.voice import (
    CommandTranscriber, PushToTalk, ScriptedKeyWaiter, StubAudioSource, StubTranscriber,
    VoiceUnavailable, clean_text, open_voice, silent_wav,
)


class TextTests(unittest.TestCase):
    def test_clean_text_flattens_and_caps(self):
        self.assertEqual(clean_text("  open   the\nnotes "), "open the notes")
        self.assertEqual(len(clean_text("x" * 1000)), 400)
        self.assertEqual(clean_text(""), "")


class StubTests(unittest.TestCase):
    def test_stub_audio_is_a_readable_wav(self):
        wav = silent_wav(0.1)
        with wave.open(io.BytesIO(wav), "rb") as handle:
            self.assertEqual(handle.getnchannels(), 1)
            self.assertEqual(handle.getframerate(), 16000)
            self.assertGreater(handle.getnframes(), 1000)

    def test_listen_once_returns_the_transcript(self):
        source = StubAudioSource()
        transcriber = StubTranscriber("  add eggs   to the list ")
        talk = PushToTalk(source, transcriber)
        self.assertTrue(talk.available)
        utterance = talk.listen_once(key_waiter=ScriptedKeyWaiter())
        self.assertIsNotNone(utterance)
        self.assertEqual(utterance.text, "add eggs to the list")
        self.assertEqual(source.records, 1)
        self.assertEqual(len(transcriber.calls), 1)

    def test_no_key_press_records_nothing(self):
        source = StubAudioSource()
        talk = PushToTalk(source, StubTranscriber())
        self.assertIsNone(talk.listen_once(key_waiter=ScriptedKeyWaiter(presses=[False])))
        self.assertEqual(source.records, 0)

    def test_empty_transcript_is_not_an_utterance(self):
        talk = PushToTalk(StubAudioSource(), StubTranscriber("   "))
        self.assertIsNone(talk.listen_once())

    def test_loop_feeds_every_utterance_and_stops(self):
        talk = PushToTalk(StubAudioSource(), StubTranscriber("do it"))
        seen = []
        waiter = ScriptedKeyWaiter(presses=[True, True, True, False])
        count = talk.loop(seen.append, key_waiter=waiter)
        self.assertEqual(count, 3)
        self.assertEqual([u.text for u in seen], ["do it"] * 3)

    def test_unavailable_voice_says_so(self):
        class NoMic(StubAudioSource):
            @property
            def available(self):
                return False

        talk = PushToTalk(NoMic(), StubTranscriber())
        self.assertFalse(talk.available)
        with self.assertRaises(VoiceUnavailable):
            talk.listen_once()


class CommandTranscriberTests(unittest.TestCase):
    def test_a_missing_command_is_unavailable(self):
        transcriber = CommandTranscriber(["/nonexistent/handglide-stt", "{wav}"])
        self.assertFalse(transcriber.available)
        with self.assertRaises(VoiceUnavailable):
            transcriber.transcribe(silent_wav())

    def test_runs_a_local_command_and_reads_its_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "fake_stt.py")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(
                    "import sys\n"
                    "args = sys.argv[1:]\n"
                    "wav = args[args.index('-f') + 1]\n"
                    "out = args[args.index('-of') + 1]\n"
                    "assert open(wav, 'rb').read()[:4] == b'RIFF'\n"
                    "open(out + '.txt', 'w').write('  save   the file \\n')\n"
                )
            transcriber = CommandTranscriber([sys.executable, script, "-f", "{wav}", "-of", "{out}"])
            self.assertTrue(transcriber.available)
            self.assertEqual(transcriber.transcribe(silent_wav()), "save the file")

    def test_a_failing_command_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "bad_stt.py")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write("import sys\nsys.stderr.write('boom')\nsys.exit(3)\n")
            transcriber = CommandTranscriber([sys.executable, script, "{wav}"])
            with self.assertRaises(Exception):
                transcriber.transcribe(silent_wav())


class OpenVoiceTests(unittest.TestCase):
    def test_without_a_command_voice_falls_back_to_the_stub(self):
        talk = open_voice([])
        self.assertIn("stub", talk.describe())

    def test_with_a_command_it_uses_the_command_transcriber(self):
        talk = open_voice([sys.executable, "-c", "print('hi')", "{wav}"])
        self.assertIn("command", talk.describe())


if __name__ == "__main__":
    unittest.main()


class TimingTests(unittest.TestCase):
    def test_a_recording_without_a_key_waiter_returns_immediately(self):
        import time

        talk = PushToTalk(StubAudioSource(), StubTranscriber("quick"), max_seconds=12.0)
        started = time.monotonic()
        utterance = talk.listen_once()
        self.assertEqual(utterance.text, "quick")
        self.assertLess(time.monotonic() - started, 1.0)
