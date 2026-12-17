"""Offline checks; no SSH connection or ping traffic is started."""
import unittest

from ping_gui import extract_ips, ping_command


class PingCommandTests(unittest.TestCase):
    def test_default_command(self):
        self.assertEqual(ping_command("10.0.0.1"),
                         "ping -4 -n -i 1 -s 56 -W 2 -t 64 -c 10 10.0.0.1")

    def test_options_and_limits(self):
        command = ping_command("10.0.0.2", ".25", "1400", "0", "3", "60", "32")
        self.assertEqual(command,
                         "ping -4 -n -i 0.25 -s 1400 -W 3 -t 32 -w 60 10.0.0.2")
        unlimited = ping_command("10.0.0.2", count="0")
        self.assertNotIn(" -c ", unlimited)
        self.assertNotIn(" -w ", unlimited)

    def test_invalid_options_and_shell_input(self):
        for options in ({"interval": "0"}, {"interval": "NaN"},
                        {"interval": "Infinity"}, {"size": "65508"},
                        {"count": "-1"}, {"count": "1; whoami"},
                        {"timeout": "0"}, {"deadline": "1.5"}, {"ttl": "256"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                ping_command("10.0.0.1", **options)
        with self.assertRaises(ValueError):
            ping_command("10.0.0.1; whoami")

    def test_original_text_parser(self):
        self.assertEqual(extract_ips(
            "UE1 10.0.0.1 UE2 10.0.0.2 duplicate 10.0.0.1 "
            "0.0.0.0 127.0.0.1 224.0.0.1 255.255.255.255 999.1.1.1"),
            ["10.0.0.1", "10.0.0.2"])


if __name__ == "__main__":
    unittest.main()
