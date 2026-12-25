# minisat-link

[![ci](https://github.com/rospocroccante/minisat-link/actions/workflows/ci.yml/badge.svg)](https://github.com/rospocroccante/minisat-link/actions/workflows/ci.yml)

A small satellite link that runs on a laptop. A flight process in C++ and a ground station in Python exchange CCSDS Space Packets over a link that loses, corrupts, delays, duplicates and reorders them. The ground station resends commands until the spacecraft reports on them, and the spacecraft runs each command at most once, also when one of the two sides restarts. The [conditions](docs/protocol.md#what-this-guarantees) are in the protocol document.

![Dashboard during a loss of signal](docs/dashboard.png)

The screenshot shows a loss of signal: stale telemetry, a ping with an unknown outcome, and a grey band where no telemetry arrived.

## Architecture

```
 flight/  C++17             link/  Python            ground/  Python, FastAPI          web/  React
+------------------+  TM   +----------------+  TM   +-------------------------+  WS   +-----------+
| modes, battery,  |------>| loses, flips   |------>| decoding, link quality, |------>| dashboard |
| command checks,  |  UDP  | bits, delays   |  UDP  | limits, retries, SQLite |       |           |
| fault protection |<------| (both ways)    |<------|                         |<------|           |
+------------------+  TC   +----------------+  TC   +-------------------------+ REST  +-----------+
```

The packet layouts and the delivery rules are in [docs/protocol.md](docs/protocol.md). The C++ and the Python code share no code, so both are tested against the same packets in [protocol/vectors.txt](protocol/vectors.txt).

## Run it

CMake, a C++17 compiler, [uv](https://docs.astral.sh/uv/) and Node 22.18 or later are needed, on macOS or Linux.

```
git clone https://github.com/rospocroccante/minisat-link
cd minisat-link
make demo
```

The dashboard is at http://127.0.0.1:8000, and Ctrl+C stops everything. `make demo LINK="--loss 0.4 --corrupt 0.1"` gives a worse link. With Docker: `docker compose up --build`.

Payload mode straight from safe mode is refused, and the log says why. From nominal mode it is accepted. Commands are not ordered on a lossy link, so wait for one to finish before sending the next. The battery then drains, the alarms come up, and after about a minute the spacecraft goes back to safe mode by itself.

## Tests

`make test` runs the C++, Python and dashboard tests. They cover every single-bit error in a packet, a power cut after every possible number of octets written to the memory on board, a flipped bit in any stored record, a broken storage chip, retries, limits, restarts, and the three processes together over a link with 30% loss.

`make campaign` runs the three processes over many bad links and compares the ground record with the log that the spacecraft wrote on its own. It fails if a command ran twice, or if the ground reported as completed a command that never ran. It takes about 6 minutes and has two parts, each with 3 seeds:

- a sweep over 54 links: loss up to 50%, corruption up to 10%, average delay up to 600 ms each way;
- 5 hard cases with as many open commands as the ground allows, up to half of the packets sent twice, some held back for up to 4.5 s, and both programs killed and restarted during the run.

In the last full campaign the two records agreed in all 177 runs. Of 9480 commands, 8715 got a final report and 765 ended as unknown, 483 of which had in fact run.

![Heatmaps of the campaign](docs/campaign.png)

The full report is [docs/campaign.html](docs/campaign.html). GitHub shows its source, so open it from a clone.

The hard cases were also run against two deliberately broken versions, 30 runs each. With a spacecraft that does not refuse old sequence counts, all 30 failed. With the memory on board erased at every reboot, 16 failed. The real code had no failures in the same 30 runs.

Three earlier bugs in the delivery rules have tests in [test_at_most_once.py](ground/tests/test_at_most_once.py). In the first, the ground counted open commands in the order sent, while the spacecraft remembered them in the order they arrived. The campaign found that one. In the second, a restarted ground station forgot the copies still in the link. In the third, a second copy made by the link ran again after 32 newer commands. The rule that replaced them is on board and uses no clock.

## Design decisions

The spacecraft decides. The ground only checks that a command can be encoded, and its limits only warn the operator. Fault protection runs on board. A lost report and a lost command look the same from the ground, so a command without a final report is shown as "unknown".

The core on board is written for a microcontroller: fixed-size buffers, no heap, no exceptions, no operating system calls. The board passes in the time and the measurements, and connects the radio and the storage through two small interfaces. `make firmware` compiles the core for a Cortex-M4 and fails if it refers to the heap. It takes 3.0 kB of code (GCC 14, -Os), 964 octets of RAM without the stack, and 748 octets of storage.

The spacecraft keeps the highest sequence count and the last 32 commands, and refuses anything older or damaged. Within the limits listed below, a copy never runs again, however late it comes, and the ground needs no assumption about delays. A ground station with an empty database learns the count from the telemetry.

Each command is recorded in non-volatile storage before it runs and again after it. If the power fails between the two, the spacecraft confirms the acceptance but makes no claim about the completion.

Retries work on single packets. On a real mission, [COP-1 (CCSDS 232.1-B-2)](https://ccsds.org/Pubs/232x1b2e2c1.pdf) usually does this one layer below, on transfer frames. It is a go-back-n scheme: after a gap the receiver rejects the following frames, and the sender transmits every unacknowledged frame again, in order. Here only the command without a final report is sent again, so commands can overtake each other. COP-1 confirms the delivery of a frame, while these reports confirm the execution of a command. A mission would use both.

## Limitations

- The link is UDP on one machine, with no transfer frames, channel coding, radio or orbit.
- Commands are not authenticated. Any program on the same machine can send one.
- The services are a small subset in the style of ECSS PUS and do not conform to it.
- The core compiles for a Cortex-M4 but has never run on one. There is no board support, storage driver or real-time operating system. NOR flash would need an erase and wear levelling layer below the storage interface.
- At-most-once needs storage on board that keeps its data, and no copy more than 8192 counts old, because the count has 14 bits. One damaged record is covered. Two may not be: if both the newest copy of the highest count and the record of that same command are damaged, a late copy runs again.
- Damage that passes the CRC-16 is not covered. About 1 in 65536 packets with random damage does. The simulated link flips one bit, which the CRC always detects.
- The campaign kills processes, which is not a power cut on real storage. Power cuts are only simulated, in the unit tests.
- A seed fixes the random numbers of the link but not the timing of the processes, so campaign figures vary slightly between runs.
- The battery and the temperature come from a simple model.

## Repository layout

| Folder | Content |
|---|---|
| `flight/` | The flight program and its tests |
| `link/` | The UDP link that loses, corrupts, delays, duplicates and reorders packets |
| `ground/` | The ground station, its tests and the link campaign |
| `web/` | The dashboard |
| `protocol/` | Packets that both the C++ and the Python tests read |
| `docs/` | The protocol document, the campaign report and the images |

## Licence

MIT, see [LICENSE](LICENSE).
