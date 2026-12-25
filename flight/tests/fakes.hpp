// Test doubles for what the board provides. None of them allocates after construction.
#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

#include "spacecraft.hpp"

// Non-volatile memory that can lose power after a number of octets, or refuse to work.
class FakeStorage final : public minisat::Storage {
 public:
  bool read(std::size_t offset, std::uint8_t* data, std::size_t size) override {
    if (broken) return false;
    std::copy_n(octets.data() + offset, size, data);
    return true;
  }
  bool write(std::size_t offset, const std::uint8_t* data, std::size_t size) override {
    if (broken) return false;
    const std::size_t written = std::min(size, octets_until_power_cut);
    std::copy_n(data, written, octets.data() + offset);
    octets_until_power_cut -= written;
    if (written < size) powered = false;
    return powered;
  }

  std::array<std::uint8_t, minisat::CommandMemory::kStorageSize> octets{};
  std::size_t octets_until_power_cut = SIZE_MAX;
  bool powered = true;
  bool broken = false;
};

// Keeps the last packets and the last executions. Nothing counts once the power is off.
class FakeOutput final : public minisat::Output {
 public:
  explicit FakeOutput(const FakeStorage& storage) : storage_(storage) {}

  void send(const minisat::RawPacket& packet) override {
    if (storage_.powered) packets[packet_count++ % packets.size()] = packet;
  }
  void executed(const minisat::Execution& execution) override {
    if (storage_.powered) executions[execution_count++ % executions.size()] = execution;
  }

  int runs_of(std::uint16_t sequence) const {
    int runs = 0;
    for (std::size_t i = 0; i < std::min(execution_count, executions.size()); ++i) {
      runs += executions[i].sequence == sequence;
    }
    return runs;
  }

  std::array<minisat::RawPacket, 16> packets{};
  std::size_t packet_count = 0;
  std::array<minisat::Execution, 256> executions{};
  std::size_t execution_count = 0;

 private:
  const FakeStorage& storage_;
};

inline minisat::RawPacket telecommand(std::uint16_t sequence, const minisat::PacketData& data) {
  minisat::Packet packet;
  packet.type = minisat::PacketType::Telecommand;
  packet.sequence = sequence;
  packet.data = data;
  return minisat::encode(packet);
}

inline const minisat::PacketData kPing{17, 1};
inline const minisat::PacketData kToSafe{8, 1, 0};
inline const minisat::PacketData kToNominal{8, 1, 1};
inline const minisat::PacketData kToPayload{8, 1, 2};
