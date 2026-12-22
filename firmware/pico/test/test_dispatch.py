import asyncio
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import dispatch  # noqa: E402

BASE = 0x11


class Display:
    """Fake modules. Time is counted in pauses; a move takes `move` of them,
    and starts over when the module gets a new target on the way."""

    def __init__(self, count=8, move=10, stuck=(), on_pause=None):
        self.addresses = [BASE + i for i in range(count)]
        self.move = move
        self.stuck = stuck        # reports a fault: never busy
        self.on_pause = on_pause  # called with the time, to change things midway
        self.now = 0
        self.until = {}
        self.sent = []            # (time, address, char)
        self.flaps = {}
        self.most_moving = 0
        self.text = " " * count
        self.dispatcher = dispatch.Dispatcher({}, self.send, self.is_busy, self.pause)

    def send(self, address, char, keep_energized):
        self.sent.append((self.now, address, char))
        self.flaps[address] = char
        self.until[address] = self.now + self.move
        self.most_moving = max(self.most_moving, sum(t > self.now for t in self.until.values()))

    def is_busy(self, address):
        return address not in self.stuck and self.until.get(address, 0) > self.now

    async def pause(self):
        self.now += 1
        if self.on_pause:
            self.on_pause(self.now)

    def type(self, text):
        self.text = text + " " * (len(self.addresses) - len(text))
        self.dispatcher.changed = True

    def settle(self, limit=4):
        async def run():
            await asyncio.wait_for(self.dispatcher.settle(
                self.addresses, lambda: (self.text, [False] * len(self.text)), limit), 5)
        asyncio.run(run())

    def shows(self):
        return "".join(self.flaps[a] for a in reversed(self.addresses))


class DispatchTest(unittest.TestCase):
    def test_sends_in_reading_order(self):
        d = Display(4)
        d.text = "ABCD"
        d.settle()
        self.assertEqual([c for _, _, c in d.sent], list("ABCD"))
        self.assertEqual(d.sent[0][1], BASE + 3)  # the leftmost has the highest address

    def test_unchanged_modules_are_skipped(self):
        d = Display(4)
        d.text = "ABCD"
        d.settle()
        d.sent.clear()
        d.text = "ABXD"
        d.settle()
        self.assertEqual([(a, c) for _, a, c in d.sent], [(BASE + 1, "X")])

    def test_never_more_moving_than_the_limit(self):
        d = Display(8)
        d.settle(limit=3)
        self.assertEqual(d.most_moving, 3)
        self.assertEqual(len(d.sent), 8)

    def test_returns_only_when_everything_stopped(self):
        d = Display(2, move=30)
        d.settle()
        self.assertFalse(any(d.is_busy(a) for a in d.addresses))

    def test_a_faulted_module_makes_room(self):
        d = Display(4, stuck=(BASE + 3,))
        d.settle(limit=1)
        self.assertEqual(len(d.sent), 4)

    def test_a_moving_module_is_redirected_at_once(self):
        def change(now):
            if now == 5:
                d.type("Z")
        d = Display(1, move=100, on_pause=change)
        d.text = "A"
        d.settle(limit=1)
        self.assertEqual([c for _, _, c in d.sent], ["A", "Z"])
        self.assertLess(d.sent[1][0], 10)  # long before the first move ends

    def test_text_deleted_before_its_turn_is_never_sent(self):
        def change(now):
            if now == 3:
                d.type("")
        d = Display(8, on_pause=change)
        d.settle()
        d.sent.clear()
        d.now = 0
        d.text = "ABCDEFGH"
        d.settle(limit=1)
        self.assertEqual([c for _, _, c in d.sent], ["A", " "])
        self.assertEqual(d.shows(), " " * 8)

    def test_the_rest_of_the_old_text_is_dropped(self):
        def change(now):
            if now == 2:
                d.type("")
        d = Display(8)
        d.settle()
        d.sent.clear()
        d.now, d.on_pause, d.text = 0, change, "ABCDEFGH"
        d.settle(limit=8)  # room for all of them to move
        self.assertEqual([c for _, _, c in d.sent], ["A", "B", " ", " "])

    def test_a_change_at_the_last_moment_is_not_missed(self):
        # At every possible moment of a run, including right at its end.
        for at in range(1, 40):
            def change(now, at=at):
                if now == at:
                    d.type("NEW")
            d = Display(3, on_pause=change)
            d.text = "OLD"
            d.settle(limit=2)
            if at > d.now:
                break  # the run was over before the change
            self.assertEqual(d.shows(), "NEW", "changed at {}".format(at))
        self.assertGreater(at, 10)

    def test_typing_and_deleting_at_random_always_ends_on_the_last_text(self):
        for seed in range(200):
            rng = random.Random(seed)
            typed = [""]

            def change(now):
                if now < 120 and rng.random() < 0.3:
                    if rng.random() < 0.4:
                        typed[0] = typed[0][:-1]
                    elif len(typed[0]) < 8:
                        typed[0] += rng.choice("ABC ")
                    d.type(typed[0])
            d = Display(8, move=rng.randint(1, 25), on_pause=change)
            limit = rng.randint(1, 8)
            d.settle(limit)
            while d.dispatcher.changed or d.now < 120:  # typing went on after a pause
                asyncio.run(d.pause())
                d.settle(limit)
            self.assertEqual(d.shows(), d.text, "seed {}".format(seed))
            self.assertLessEqual(d.most_moving, limit, "seed {}".format(seed))


if __name__ == "__main__":
    unittest.main()
