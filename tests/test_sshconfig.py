#!/usr/bin/env python3

"""
Testing the ssh config support - no network involved
"""

import argparse
import tempfile
import unittest
from pathlib import Path

from apssh.formatters import HostFormatter
from apssh.sshconfig import SshConfig
from apssh.targets import Targets

CONFIG = """
Host gw
  HostName gw.example.org
  User gwuser
  Port 2222
Host hop2
  HostName hop2.example.org
  ProxyJump gw
Host box1
  HostName box1.internal
  User bob
Host box2
  ProxyJump other@hop2:2200
Host box*
  ProxyJump gw
Host old
  ProxyCommand ssh gw nc %h %p
Host loop1
  ProxyJump loop2
Host loop2
  ProxyJump loop1
"""


class Tests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config"
        self.path.write_text(CONFIG)

    def tearDown(self):
        self.tmp.cleanup()

    def proxies(self, *argv, extra=()):
        parser = argparse.ArgumentParser()
        targets = Targets()
        targets.add_target_options(parser)
        parser.add_argument("--timeout", default=30)
        parser.add_argument("-D", "--debug", action='store_true')
        parser.add_argument("-n", "--dry-run", action='store_true')
        args = parser.parse_args(["-F", str(self.path), *extra, *argv])
        targets.init_from_args(args, [], HostFormatter())
        return targets.create_proxies()

    def test_resolve(self):
        config = SshConfig(self.path)
        box1 = config.resolve("box1")
        self.assertEqual(box1.address, "box1.internal")
        self.assertEqual(box1.user, "bob")
        self.assertEqual(config.resolve("gw").port, 2222)
        self.assertEqual(config.resolve("unknown").address, "unknown")

    def test_disabled(self):
        config = SshConfig(self.path, enabled=False)
        self.assertEqual(config.resolve("box1").address, "box1")
        self.assertEqual(config.resolve("box1").user, None)

    def test_alias_user_gateway(self):
        box1, = self.proxies("-t", "box1")
        self.assertEqual(box1.hostname, "box1")
        self.assertEqual(box1.address, "box1.internal")
        self.assertEqual(box1.username, "bob")
        self.assertEqual(box1.gateway.address, "gw.example.org")
        self.assertEqual(box1.gateway.port, 2222)
        self.assertEqual(box1.gateway.username, "gwuser")

    def test_gateway_shared(self):
        proxies = self.proxies("-t", "box1 box3 box4")
        self.assertEqual(len({id(p.gateway) for p in proxies}), 1)

    def test_chain(self):
        box2, = self.proxies("-t", "box2")
        # box2 <- hop2 <- gw  (hop2 is itself behind gw)
        inner = box2.gateway
        self.assertEqual((inner.address, inner.username, inner.port),
                         ("hop2.example.org", "other", 2200))
        outer = inner.gateway
        self.assertEqual((outer.address, outer.username, outer.port),
                         ("gw.example.org", "gwuser", 2222))
        self.assertIsNone(outer.gateway)

    def test_proxy_command(self):
        old, = self.proxies("-t", "old")
        self.assertEqual(old.proxy_command, "ssh gw nc old 22")
        self.assertIsNone(old.gateway)

    def test_precedence(self):
        # user@ in the target beats config
        box1, = self.proxies("-t", "alice@box1")
        self.assertEqual(box1.username, "alice")
        # -l beats config
        box1, = self.proxies("-t", "box1", extra=["-l", "carol"])
        self.assertEqual(box1.username, "carol")
        # -g beats ProxyJump
        box1, = self.proxies("-t", "box1", extra=["-g", "hop2"])
        self.assertEqual(box1.gateway.address, "hop2.example.org")
        # explicit-direct beats ProxyJump
        box1, = self.proxies("-t", "None->box1")
        self.assertIsNone(box1.gateway)

    def test_loop(self):
        with self.assertRaises(ValueError):
            self.proxies("-t", "loop1")

    def test_no_config(self):
        box1, = self.proxies("-t", "box1", extra=["--no-config"])
        self.assertEqual(box1.address, "box1")
        self.assertIsNone(box1.gateway)


if __name__ == '__main__':
    unittest.main()
