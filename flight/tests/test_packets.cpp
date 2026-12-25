#include <fstream>
#include <sstream>
#include <string>
#include <utility>

#include "check.hpp"
#include "fakes.hpp"

using namespace minisat;

static void test_crc() {
  const std::string digits = "123456789";
  CHECK(crc16(reinterpret_cast<const std::uint8_t*>(digits.data()), digits.size()) == 0x29B1);
}

static void test_round_trip_and_damage() {
  const RawPacket raw = telecommand(7, kPing);
  const auto packet = decode(raw.data(), raw.size());
  CHECK(packet && packet->type == PacketType::Telecommand && packet->apid == kApid);
  CHECK(packet && packet->sequence == 7 && packet->data == kPing);
  for (std::size_t bit = 0; bit < raw.size() * 8; ++bit) {
    std::array<std::uint8_t, kMaxPacket> damaged{};
    std::copy_n(raw.data(), raw.size(), damaged.data());
    damaged[bit / 8] = static_cast<std::uint8_t>(damaged[bit / 8] ^ (1 << (bit % 8)));
    CHECK(!decode(damaged.data(), raw.size()));
  }
  for (std::size_t size = 0; size < raw.size(); ++size) CHECK(!decode(raw.data(), size));
}

// A valid CRC on a header this protocol does not use: version, secondary header flag, sequence flags.
static void test_foreign_headers() {
  const RawPacket raw = telecommand(7, kPing);
  for (const auto& [position, flipped] : {std::pair<std::size_t, int>{0, 0x20}, {0, 0x08}, {2, 0x40}}) {
    RawPacket foreign;
    for (std::size_t i = 0; i < raw.size() - kCrcSize; ++i) {
      foreign.put_u8(static_cast<std::uint8_t>(i == position ? raw[i] ^ flipped : raw[i]));
    }
    foreign.put_u16(crc16(foreign.data(), foreign.size()));
    CHECK(!decode(foreign.data(), foreign.size()));
  }
}

static void test_sizes_at_the_limit() {
  Packet packet;
  for (std::size_t i = 0; i < kMaxPacketData + 5; ++i) packet.data.put_u8(1);
  CHECK(packet.data.size() == kMaxPacketData);  // the rest is dropped, not written past the end
  const RawPacket largest = encode(packet);
  CHECK(largest.size() == kMaxPacket && decode(largest.data(), largest.size()));

  // One octet longer, with a correct length and CRC.
  FixedBytes<kMaxPacket + 1> longer{0x18, 0x64, 0xC0, 0x00, 0x00, kMaxPacketData + kCrcSize};
  for (std::size_t i = 0; i < kMaxPacketData + 1; ++i) longer.put_u8(1);
  longer.put_u16(crc16(longer.data(), longer.size()));
  CHECK(longer.size() == kMaxPacket + 1 && !decode(longer.data(), longer.size()));
}

static PacketData from_hex(const std::string& hex) {
  PacketData out;
  for (std::size_t i = 0; i + 1 < hex.size(); i += 2) {
    out.put_u8(static_cast<std::uint8_t>(std::stoi(hex.substr(i, 2), nullptr, 16)));
  }
  return out;
}

static std::string to_hex(const RawPacket& raw) {
  std::string hex;
  for (std::size_t i = 0; i < raw.size(); ++i) {
    char digits[3];
    std::snprintf(digits, sizeof digits, "%02x", raw[i]);
    hex += digits;
  }
  return hex;
}

static void test_shared_vectors(const char* path) {
  std::ifstream file(path);
  std::string line;
  int seen = 0;
  while (std::getline(file, line)) {
    if (line.empty() || line[0] == '#') continue;
    std::istringstream fields(line);
    std::string name, type, data, expected;
    int sequence = 0;
    fields >> name >> type >> sequence >> data >> expected;
    Packet packet;
    packet.type = type == "tc" ? PacketType::Telecommand : PacketType::Telemetry;
    packet.sequence = static_cast<std::uint16_t>(sequence);
    packet.data = from_hex(data);
    CHECK(to_hex(encode(packet)) == expected);
    ++seen;
  }
  CHECK(seen >= 3);
}

int main(int argc, char** argv) {
  test_crc();
  test_round_trip_and_damage();
  test_foreign_headers();
  test_sizes_at_the_limit();
  if (argc > 1) test_shared_vectors(argv[1]);
  return summary();
}
