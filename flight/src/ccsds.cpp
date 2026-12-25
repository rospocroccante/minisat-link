#include "ccsds.hpp"

namespace minisat {

std::uint16_t crc16(const std::uint8_t* data, std::size_t size) {
  std::uint16_t crc = 0xFFFF;
  for (std::size_t i = 0; i < size; ++i) {
    crc ^= static_cast<std::uint16_t>(data[i] << 8);
    for (int bit = 0; bit < 8; ++bit) {
      crc = (crc & 0x8000) ? static_cast<std::uint16_t>((crc << 1) ^ 0x1021)
                           : static_cast<std::uint16_t>(crc << 1);
    }
  }
  return crc;
}

RawPacket encode(const Packet& packet) {
  RawPacket raw;
  raw.put_u16(static_cast<std::uint16_t>((static_cast<unsigned>(packet.type) << 12) | (1u << 11) |
                                         (packet.apid & 0x07FFu)));
  raw.put_u16(static_cast<std::uint16_t>(0xC000 | (packet.sequence & kSequenceMask)));
  raw.put_u16(static_cast<std::uint16_t>(packet.data.size() + kCrcSize - 1));
  raw.append(packet.data.data(), packet.data.size());
  raw.put_u16(crc16(raw.data(), raw.size()));
  return raw;
}

std::uint16_t crc_of(const RawPacket& raw) { return get_u16(raw.data() + raw.size() - kCrcSize); }

std::optional<Packet> decode(const std::uint8_t* raw, std::size_t size) {
  if (size < kHeaderSize + kCrcSize || size > kMaxPacket) return std::nullopt;
  if (static_cast<std::size_t>(get_u16(raw + 4)) + 1 != size - kHeaderSize) return std::nullopt;
  if (crc16(raw, size - kCrcSize) != get_u16(raw + size - kCrcSize)) return std::nullopt;
  const std::uint16_t id = get_u16(raw);
  const std::uint16_t sequence = get_u16(raw + 2);
  // This protocol only uses version 0, with a secondary header, unsegmented.
  if ((id & 0xE800) != 0x0800 || (sequence & 0xC000) != 0xC000) return std::nullopt;

  Packet packet;
  packet.type = (id & 0x1000) ? PacketType::Telecommand : PacketType::Telemetry;
  packet.apid = id & 0x07FF;
  packet.sequence = sequence & kSequenceMask;
  packet.data.append(raw + kHeaderSize, size - kHeaderSize - kCrcSize);
  return packet;
}

}  // namespace minisat
