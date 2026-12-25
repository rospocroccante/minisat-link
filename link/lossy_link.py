#!/usr/bin/env python3
"""A bad radio link between the flight process and the ground: loses, damages, delays, duplicates and reorders packets.

flight --TM--> :10015 --> ground :10016
ground --TC--> :10026 --> flight :10025
"""
import argparse
import asyncio
import random


class Relay(asyncio.DatagramProtocol):
    def __init__(self, target, args, rng):
        self.target, self.args, self.rng = target, args, rng
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if self.rng.random() < self.args.loss:
            return
        self.forward(data)
        if self.rng.random() < self.args.duplicate:
            self.forward(data)

    def forward(self, data):
        """Each copy is damaged, delayed and held back on its own."""
        if data and self.rng.random() < self.args.corrupt:
            position = self.rng.randrange(len(data))
            data = data[:position] + bytes([data[position] ^ (1 << self.rng.randrange(8))]) + data[position + 1:]
        delay_ms = self.args.delay_ms * (0.5 + self.rng.random())
        if self.rng.random() < self.args.reorder:
            delay_ms += self.args.hold_ms * self.rng.random()
        asyncio.get_running_loop().call_later(delay_ms / 1000, self.transport.sendto, data, self.target)


async def run(args):
    loop = asyncio.get_running_loop()
    rng = random.Random(args.seed)
    for listen, target in ((args.tm_in, args.ground_port), (args.tc_in, args.flight_port)):
        await loop.create_datagram_endpoint(
            lambda target=target: Relay(('127.0.0.1', target), args, rng),
            local_addr=('127.0.0.1', listen))
    print(f'link: loss {args.loss:.0%}, corruption {args.corrupt:.0%}, delay about {args.delay_ms} ms, '
          f'sent twice {args.duplicate:.0%}, held back {args.reorder:.0%}', flush=True)
    await asyncio.Event().wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--loss', type=float, default=0.15, help='probability, 0 to 1')
    parser.add_argument('--corrupt', type=float, default=0.05, help='probability of one flipped bit, 0 to 1')
    parser.add_argument('--delay-ms', type=int, default=120, help='average, varies by half in both directions')
    parser.add_argument('--duplicate', type=float, default=0.02, help='probability of a second copy, 0 to 1')
    parser.add_argument('--reorder', type=float, default=0.02, help='probability to hold a packet back, 0 to 1')
    parser.add_argument('--hold-ms', type=int, default=3000, help='longest time a packet is held back')
    parser.add_argument('--seed', type=int, help='for the same draws every time')
    parser.add_argument('--tm-in', type=int, default=10015)
    parser.add_argument('--ground-port', type=int, default=10016)
    parser.add_argument('--tc-in', type=int, default=10026)
    parser.add_argument('--flight-port', type=int, default=10025)
    try:
        asyncio.run(run(parser.parse_args()))
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
