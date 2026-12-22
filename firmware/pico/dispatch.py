# firmware/pico/dispatch.py
#
# Moves the flaps to what the display should show, a few modules at a time,
# and follows along when that changes on the way (text typed live). Pure logic:
# the caller supplies the I2C calls; host-tested in test/.


class Dispatcher:
    def __init__(self, shown, send, is_busy, pause):
        """shown: {address: (char, keep_energized)} last sent to each module.
        send(address, char, keep_energized) starts a move, is_busy(address)
        asks the module, and await pause() is the gap the modules need between
        commands."""
        self.shown = shown
        self.send = send
        self.is_busy = is_busy
        self.pause = pause
        # Set it when the content changes: a running settle() then aims for the
        # new content at once instead of finishing the old one.
        self.changed = False

    async def settle(self, addresses, compose, limit):
        """Returns once every module shows compose()'s (text, flags), the whole
        display in reading order. Only one may run at a time.

        Modules are chained from the bottom-right corner, right to left and
        then upward, so reading order is the highest address down to the
        lowest, however the rows are split. At most `limit` of them move at
        once, to cap the motors' current. One that finishes, or reports a fault
        (is_busy() is false), makes room for the next; one that is still moving
        can be given a new target right away.

        A module that already has its target is skipped: sending it again would
        make it re-home for nothing."""
        limit = max(1, limit)
        order = list(reversed(addresses))
        moving = []
        queue = None
        while True:
            if queue is None or self.changed:
                self.changed = False
                text, flags = compose()
                queue = [(a, (text[i], flags[i])) for i, a in enumerate(order)
                         if self.shown.get(a) != (text[i], flags[i])]
            while queue and not self.changed:
                for i, (address, target) in enumerate(queue):
                    if address in moving or len(moving) < limit:
                        break
                else:
                    break
                queue.pop(i)
                self.shown[address] = target
                self.send(address, target[0], target[1])
                await self.pause()
                if address not in moving:
                    moving.append(address)
            if not (queue or moving):
                return
            await self.pause()
            moving = [a for a in moving if self.is_busy(a)]
