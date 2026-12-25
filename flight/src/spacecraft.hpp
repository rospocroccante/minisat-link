// The on-board logic. It has no sockets, no clock, no heap and no sensors of its own: the board passes in the
// time, the measurements and the received packets, and gets telemetry back through Output.
#pragma once

#include <cstddef>
#include <cstdint>

#include "ccsds.hpp"
#include "command_memory.hpp"

namespace minisat {

enum class Mode : std::uint8_t { Safe = 0, Nominal = 1, Payload = 2 };

constexpr std::uint16_t kBatteryPayloadMinMv = 7200;  // needed to enter payload mode
constexpr std::uint16_t kBatterySafeMv = 6800;        // below this only safe mode is allowed

struct Measurements {
  std::uint16_t battery_mv = 0;
  std::int16_t temperature_centidegrees = 0;
};

// One telecommand that went past acceptance and was run.
struct Execution {
  std::uint32_t time_ms;
  std::uint16_t sequence;
  CommandData command;
  Failure result;  // None, or why the current state did not allow it
};

class Output {
 public:
  virtual void send(const RawPacket& packet) = 0;
  virtual void executed(const Execution&) {}  // for a log on the test bench

 protected:
  ~Output() = default;
};

class Spacecraft {
 public:
  // Duplicate detection is off only to prove that the tests notice.
  Spacecraft(Output& output, Storage& storage, bool detect_duplicates = true);

  // now_ms is the time since boot. It wraps after 49.7 days, which the periods below survive.
  void tick(std::uint32_t now_ms, const Measurements& measurements);
  void receive(const std::uint8_t* raw, std::size_t size, std::uint32_t now_ms);

  Mode mode() const { return mode_; }

 private:
  static Failure check(const CommandData& command);
  Failure execute(const CommandData& command);
  void report(const RememberedCommand& command, std::uint32_t now_ms);
  void report_stage(std::uint8_t ok_subtype, const RememberedCommand& command, Failure failure,
                    std::uint32_t now_ms);
  void send_housekeeping(std::uint32_t now_ms);
  void send(std::uint8_t service, std::uint8_t subtype, const PacketData& body, std::uint32_t now_ms);

  Output& output_;
  CommandMemory memory_;
  const bool detect_duplicates_;
  Measurements measurements_;
  Mode mode_ = Mode::Safe;
  std::uint16_t accepted_ = 0;
  std::uint16_t rejected_ = 0;
  std::uint16_t tm_sequence_ = 0;
  std::uint16_t hk_interval_ms_ = 1000;
  std::uint32_t last_hk_ms_ = 0;
  bool hk_due_ = true;  // send one at the next tick, whatever the interval says
  std::uint32_t last_tick_ms_ = 0;
  std::uint32_t uptime_s_ = 0;  // counted on its own, so it does not wrap with the milliseconds
  std::uint32_t uptime_rest_ms_ = 0;
};

}  // namespace minisat
