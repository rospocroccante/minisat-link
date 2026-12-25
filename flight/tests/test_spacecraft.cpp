#include <cstdlib>
#include <new>

#include "check.hpp"
#include "fakes.hpp"

using namespace minisat;

static int allocations = 0;

// Not inlined: GCC would see free() on memory from operator new, and warn.
[[gnu::noinline]] void* operator new(std::size_t size) {
  ++allocations;
  if (void* memory = std::malloc(size)) return memory;
  std::abort();
}
[[gnu::noinline]] void operator delete(void* memory) noexcept { std::free(memory); }
[[gnu::noinline]] void operator delete(void* memory, std::size_t) noexcept { std::free(memory); }

constexpr Measurements kCharged{8000, 2000};

struct Bench {
  FakeStorage storage;
  FakeOutput output{storage};
  Spacecraft spacecraft;

  explicit Bench(bool detect_duplicates = true) : spacecraft(output, storage, detect_duplicates) {
    spacecraft.tick(0, kCharged);
  }

  // Returns the subtypes of the reports as digits: 17 is accepted and completed, 18 accepted and failed, 2 rejected.
  int send(std::uint16_t sequence, const PacketData& data, std::uint32_t now_ms = 0) {
    const std::size_t before = output.packet_count;
    const RawPacket raw = telecommand(sequence, data);
    spacecraft.receive(raw.data(), raw.size(), now_ms);
    int subtypes = 0;
    for (std::size_t i = before; i < output.packet_count; ++i) subtypes = subtypes * 10 + packet(i)[7];
    return subtypes;
  }
  // Number of housekeeping packets sent by a tick.
  std::size_t tick(std::uint32_t now_ms, Measurements measurements = kCharged) {
    const std::size_t before = output.packet_count;
    spacecraft.tick(now_ms, measurements);
    return output.packet_count - before;
  }
  const RawPacket& packet(std::size_t i) const { return output.packets[i % output.packets.size()]; }
  const std::uint8_t* last_body() const { return packet(output.packet_count - 1).data() + kHeaderSize + 6; }
};

static void test_commands() {
  Bench bench;
  CHECK(bench.send(1, kPing) == 17);
  CHECK(bench.send(2, {99, 1}) == 2);          // unknown: rejected at acceptance
  CHECK(bench.send(3, kToPayload) == 18);      // not straight from safe mode
  CHECK(bench.spacecraft.mode() == Mode::Safe);
  CHECK(bench.send(4, kToNominal) == 17);
  CHECK(bench.send(5, kToPayload) == 17);
  CHECK(bench.spacecraft.mode() == Mode::Payload);
  CHECK(bench.send(6, {3, 31, 0x00, 0x64}) == 2);  // 100 ms is too fast
  CHECK(bench.send(7, {8, 1, 3}) == 2);            // there is no mode 3
  CHECK(bench.send(8, {8, 1}) == 2);
}

static void test_what_gets_no_answer() {
  Bench bench;
  CHECK(bench.send(1, {17}) == 0);                          // no room for service and subtype
  CHECK(bench.send(2, {17, 1, 0, 0, 0, 0, 0, 0}) == 2);     // the longest command, with too many arguments
  CHECK(bench.send(3, {17, 1, 0, 0, 0, 0, 0, 0, 0}) == 0);  // longer than any command
  Packet foreign;
  foreign.type = PacketType::Telecommand;
  foreign.apid = kApid + 1;
  foreign.data = kPing;
  const RawPacket raw = encode(foreign);
  const std::size_t before = bench.output.packet_count;
  bench.spacecraft.receive(raw.data(), raw.size(), 0);
  CHECK(bench.output.packet_count == before);
}

static void test_a_repeated_command_runs_once() {
  Bench bench;
  CHECK(bench.send(10, kToNominal) == 17);
  CHECK(bench.send(11, kToSafe) == 17);
  CHECK(bench.send(10, kToNominal) == 17);  // the ground retries the first one
  CHECK(bench.spacecraft.mode() == Mode::Safe);
  CHECK(bench.output.execution_count == 2);

  Bench without_detection(false);
  without_detection.send(10, kPing);
  without_detection.send(10, kPing);
  CHECK(without_detection.output.execution_count == 2);
}

static void test_execution_log() {
  Bench bench;
  bench.send(1, kToNominal, 100);
  bench.send(2, {99, 1}, 200);  // rejected at acceptance: never executed
  CHECK(bench.output.execution_count == 1);
  const Execution& execution = bench.output.executions[0];
  CHECK(execution.time_ms == 100 && execution.sequence == 1);
  CHECK((execution.command == CommandData{8, 1, 1}) && execution.result == Failure::None);
}

static void test_low_battery_forces_safe_mode() {
  Bench bench;
  bench.send(1, kToNominal);
  bench.send(2, kToPayload);
  bench.tick(10, {kBatterySafeMv, 0});
  CHECK(bench.spacecraft.mode() == Mode::Payload);
  bench.tick(20, {kBatterySafeMv - 1, 0});
  CHECK(bench.spacecraft.mode() == Mode::Safe);
  CHECK(bench.send(3, kToNominal) == 18);
  bench.tick(30, {kBatteryPayloadMinMv - 1, 0});
  CHECK(bench.send(4, kToNominal) == 17);
  CHECK(bench.send(5, kToPayload) == 18);
  bench.tick(40, {kBatteryPayloadMinMv, 0});
  CHECK(bench.send(6, kToPayload) == 17);
}

static void test_housekeeping_period() {
  Bench bench;  // one packet at boot
  CHECK(bench.output.packet_count == 1);
  CHECK(bench.tick(500) == 0);
  CHECK(bench.tick(1000) == 1);
  CHECK(bench.send(1, {3, 31, 0x27, 0x10}, 1100) == 17);  // every 10 s
  CHECK(bench.tick(1150) == 1);                           // the ground must learn the new interval now
  CHECK(bench.tick(11000) == 0);
  CHECK(bench.tick(11150) == 1);
}

// The milliseconds since boot wrap after 49.7 days. Telemetry goes on, and the uptime does not wrap.
static void test_the_clock_wraps() {
  Bench bench;
  constexpr std::uint32_t kLast = UINT32_MAX - 499;  // 500 ms before the wrap
  CHECK(bench.tick(kLast) == 1);
  const std::uint32_t uptime = get_u32(bench.last_body() + 5);
  CHECK(uptime == kLast / 1000);
  CHECK(bench.tick(kLast + 100) == 0);
  CHECK(bench.tick(499) == 0);
  CHECK(bench.tick(500) == 1);
  CHECK(get_u32(bench.last_body() + 5) == uptime + 1);
}

static void test_no_heap() {
  allocations = 0;
  Bench bench;
  std::uint32_t now = 0;
  for (std::uint16_t sequence = 0; sequence < 100; ++sequence) {
    bench.send(sequence, kToNominal, now);
    bench.send(sequence, kToNominal, now);
    bench.send(sequence, {99, 1}, now);
    bench.tick(now += 500);
  }
  CHECK(bench.output.execution_count == 100);
  CHECK(allocations == 0);
  ::operator delete(::operator new(1));  // the counter does count
  CHECK(allocations == 1);
}

int main() {
  test_commands();
  test_what_gets_no_answer();
  test_a_repeated_command_runs_once();
  test_execution_log();
  test_low_battery_forces_safe_mode();
  test_housekeeping_period();
  test_the_clock_wraps();
  test_no_heap();
  return summary();
}
