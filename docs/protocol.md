# Packet format

Every message is one CCSDS Space Packet (CCSDS 133.0-B) carried in one UDP datagram.
All fields are big endian.

```
| primary header (6) | secondary header | user data | CRC-16 (2) |
```

## Primary header

| Field | Bits | Value |
|---|---|---|
| version | 3 | 0 |
| type | 1 | 0 telemetry, 1 telecommand |
| secondary header flag | 1 | 1 |
| APID | 11 | 100 |
| sequence flags | 2 | 3 (unsegmented) |
| sequence count | 14 | per direction, wraps at 16383 |
| data length | 16 | octets after the primary header, minus 1 |

## Secondary header

The service and subtype numbers follow the ideas of the ECSS Packet Utilisation Standard
(PUS). This is a small subset for learning, and it is not a PUS implementation.

| Direction | Fields |
|---|---|
| telemetry | service (u8), subtype (u8), time since boot in ms (u32) |
| telecommand | service (u8), subtype (u8) |

## Error control

The last two octets are CRC-16/CCITT-FALSE (polynomial 0x1021, initial value 0xFFFF)
over everything before them.

A packet is dropped, and never answered, when its CRC or its length is wrong or when a
fixed field of the primary header has another value.

## Telecommands

| Name | Service, subtype | Arguments |
|---|---|---|
| ping | 17, 1 | none |
| set_mode | 8, 1 | mode (u8): 0 safe, 1 nominal, 2 payload |
| set_hk_interval | 3, 31 | interval in ms (u16), 200 to 10000 |

An unknown command or a bad argument fails acceptance. The state of the spacecraft is
checked on execution, so these fail completion with code 3:

- nominal or payload mode with the battery below 6800 mV
- payload mode from safe mode, or with the battery below 7200 mV

Below 6800 mV the spacecraft goes to safe mode by itself.

## Telemetry

| Name | Service, subtype | User data |
|---|---|---|
| housekeeping | 3, 25 | mode u8, battery mV u16, temperature centi-degrees i16, uptime s u32, accepted u16, rejected u16, interval ms u16, storage errors u16, last command u16 |
| acceptance ok / failed | 1, 1 and 1, 2 | request APID u16, request sequence count u16, request CRC u16, then failure code u8 if failed |
| completion ok / failed | 1, 7 and 1, 8 | same layout |

Housekeeping is sent at boot, then once per interval, and at once when the interval changes.

The time since boot wraps after 49.7 days. The periods on board survive the wrap, and the
uptime is counted separately in seconds. The ground reads a clock that went back as a restart
of the spacecraft, so it also starts counting lost packets again at the wrap.

Last command is the highest sequence count received, or 65535 before the first command.

Request CRC is the CRC-16 at the end of the telecommand that the report answers.

Failure codes: 1 unknown command, 2 bad argument, 3 not allowed in the current state.

## Delivery

The link may drop, corrupt, delay, duplicate or reorder any packet, in both directions.

### On board

The spacecraft alone decides whether a command runs. It keeps the highest sequence count received and the commands
of the last 32 counts, up to and including that one. The check uses no clock.

| Count of the command that arrives | What the spacecraft does |
|---|---|
| 1 to 8191 ahead of the highest | handles it as new, and the window moves forward |
| in the window, not seen before | handles it as new |
| in the window, seen before with the same content | sends the reports again |
| in the window, seen before with other content | nothing, no report |
| older than the window, or its record is damaged | nothing, no report: it may have run already |

Counts wrap at 16383, so "ahead" is modulo 16384. The first command of a new spacecraft can have any count.

### On the ground

- The ground resends a telecommand with the same sequence count until it sees a completion report or runs out of
  attempts. It writes every copy to its database before sending it.
- Every command gets the next count. A new one has to wait while the count 32 before it is still pending, because
  the spacecraft would then refuse the older one.
- The ground believes a report only when its request CRC matches the command it sent under that count. A report about
  a different command, from another ground station or from before the loss of the database, changes nothing.
- A ground station that starts again does not resend the pending commands. Their outcome becomes unknown until a late
  report arrives.
- After every start the ground sends nothing before the first telemetry. It then goes on after the last count in its
  database or after the last command in the telemetry, whichever is ahead. The database can therefore be empty or
  old. If the first telemetry to arrive was itself held back in the link, the ground can still pick a used count. The
  spacecraft does not run such a command.

### Memory on board

The spacecraft keeps the window in non-volatile storage. The highest count has two copies, written in turn. Each of
the 32 slots has a record written before the command runs and a second one written after it. Every record has its own
CRC-16.

| State of the slot after a reboot | Meaning | When the command arrives again |
|---|---|---|
| both records valid | it ran | both reports, no execution |
| only the first valid | it may have run | acceptance report only, no execution |
| first record all zeros, or of an older command | it never ran | it is a new command |
| first record damaged | it may have run | no report, no execution |

The storage has to be filled with zeros before the first use.

The highest count is written first. A power cut before the first record of the slot leaves a command that never ran,
and the spacecraft takes it when it comes again. A cut in the middle of that record looks the same as later damage, so
the count is refused although the command never ran. After a cut between the two records the ground never gets a
completion report. In the last two cases the outcome stays unknown.

A record that is damaged at boot counts as a storage error in the telemetry until a newer command overwrites it. One
damaged record never makes a command run twice. When nothing in the storage is readable, the spacecraft starts as a
new one.

### What this guarantees

A command, meaning one sequence count, is executed at most once. This holds for any number of copies, any delay and
any order of arrival, and when the ground station or the spacecraft restarts. It needs three conditions:

- The spacecraft receives no copy that is more than 8192 counts old. The count has 14 bits, so a copy that old
  looks new.
- The storage on board keeps what was written to it. The spacecraft counts storage errors in its telemetry. When a
  write fails, it still executes the command and remembers it in RAM until the next reboot.
- Damage does not pass the CRC-16. About 1 in 65536 packets with random damage does.

The guarantee does not depend on the ground station. Two ground stations, or one that lost its database, can use the
same count for two commands. Only the first to arrive runs. The other one gets no report and ends as unknown, unless
the two are identical: then the one execution confirms both. Two different commands have the same CRC in about 1 of
65536 cases.

A command that runs out of attempts has an unknown outcome: it may have been executed or not. Commands in flight at
the same time can arrive in a different order.
