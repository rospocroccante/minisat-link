// CCSDS Space Packet encoding and decoding, with a CRC-16 trailer. See docs/protocol.md.
#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>

#include "fixed_bytes.hpp"

namespace minisat {

constexpr std::uint16_t kApid = 100;
constexpr std::uint16_t kSequenceMask = 0x3FFF;

constexpr std::size_t kHeaderSize = 6;
constexpr std::size_t kCrcSize = 2;
constexpr std::size_t kMaxPacketData = 32;  // the largest packet, housekeeping, needs 25
constexpr std::size_t kMaxPacket = kHeaderSize + kMaxPacketData + kCrcSize;

using PacketData = FixedBytes<kMaxPacketData>;
using RawPacket = FixedBytes<kMaxPacket>;

enum class PacketType : std::uint8_t { Telemetry = 0, Telecommand = 1 };

struct Packet {
  PacketType type = PacketType::Telemetry;
  std::uint16_t apid = kApid;
  std::uint16_t sequence = 0;
  PacketData data;  // secondary header and user data, without the CRC
};

std::uint16_t crc16(const std::uint8_t* data, std::size_t size);

RawPacket encode(const Packet& packet);

// The CRC at the end of an encoded packet.
std::uint16_t crc_of(const RawPacket& raw);

// Returns nothing when the length, the CRC or the fixed header fields are wrong.
std::optional<Packet> decode(const std::uint8_t* raw, std::size_t size);

}  // namespace minisat
