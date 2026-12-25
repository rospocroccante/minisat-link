// The command memory across reboots: complete, half-written, corrupt and broken storage.
#include <cstdlib>

#include "check.hpp"
#include "fakes.hpp"
#include "file_storage.hpp"

using namespace minisat;

constexpr Measurements kCharged{8000, 2000};

// Boots a spacecraft on the storage, delivers one command and returns the number of reports.
static std::size_t boot_and_receive(FakeStorage& storage, FakeOutput& output, std::uint16_t sequence,
                                    const PacketData& data) {
  Spacecraft spacecraft(output, storage);
  spacecraft.tick(0, kCharged);
  const std::size_t before = output.packet_count;
  const RawPacket raw = telecommand(sequence, data);
  spacecraft.receive(raw.data(), raw.size(), 10);
  return output.packet_count - before;
}

static void test_a_command_is_recognised_after_a_reboot() {
  FakeStorage storage;
  FakeOutput output(storage);
  CHECK(boot_and_receive(storage, output, 5, kPing) == 2);
  CHECK(boot_and_receive(storage, output, 5, kPing) == 2);  // both reports again
  CHECK(output.runs_of(5) == 1);
  // Another command under a used count: neither executed nor answered.
  CHECK(boot_and_receive(storage, output, 5, kToNominal) == 0);
  CHECK(output.runs_of(5) == 1);
}

static void test_commands_out_of_order() {
  FakeStorage storage;
  FakeOutput output(storage);
  boot_and_receive(storage, output, 40, kPing);
  CHECK(boot_and_receive(storage, output, 9, kPing) == 2);  // the oldest count of the window, not seen before
  CHECK(boot_and_receive(storage, output, 9, kPing) == 2);
  CHECK(output.runs_of(9) == 1);
  CHECK(boot_and_receive(storage, output, 8, kPing) == 0);  // one older: it cannot tell, so it refuses
  CHECK(output.runs_of(8) == 0);
}

// However many newer commands ran in between, a copy never runs again.
static void test_a_copy_that_comes_very_late() {
  FakeStorage storage;
  FakeOutput output(storage);
  boot_and_receive(storage, output, 0, kPing);
  for (std::uint16_t sequence = 1; sequence <= 2 * kRememberedCommands; ++sequence) {
    boot_and_receive(storage, output, sequence, kPing);
    CHECK(boot_and_receive(storage, output, 0, kPing) == (sequence < kRememberedCommands ? 2 : 0));
  }
  CHECK(output.runs_of(0) == 1);
}

static void test_the_count_wraps() {
  FakeStorage storage;
  FakeOutput output(storage);
  // Three turns, in jumps just under half a turn, rebooting each time.
  std::uint16_t sequence = 16000;
  for (int i = 0; i < 7; ++i) {
    CHECK(boot_and_receive(storage, output, sequence, kPing) == 2);
    CHECK(CommandMemory(storage).last_sequence() == sequence);
    sequence = static_cast<std::uint16_t>((sequence + 8191) & kSequenceMask);
  }
  CHECK(output.execution_count == 7);
  sequence = static_cast<std::uint16_t>((sequence + 1) & kSequenceMask);  // half a turn ahead of the last one
  CHECK(boot_and_receive(storage, output, sequence, kPing) == 0);

  FakeStorage other;
  FakeOutput around(other);
  for (const std::uint16_t count : {16383, 0, 16382, 16383, 0}) {
    CHECK(boot_and_receive(other, around, count, kPing) == 2);
  }
  CHECK(around.execution_count == 3);
}

// The numbers have 32 bits. Someone who sends counts just under half a turn apart gets around them in half a million
// commands. The spacecraft must still take new commands and refuse old ones, also after a reboot.
static void test_the_number_wraps() {
  FakeStorage storage;
  CommandMemory memory(storage);
  const CommandData ping{17, 1};
  constexpr std::uint32_t kJump = 8191;
  std::uint16_t sequence = 0;
  std::uint64_t sent = 0;
  for (; sent < (std::uint64_t{1} << 32) + 10 * kJump; sent += kJump) {
    sequence = static_cast<std::uint16_t>((sequence + kJump) & kSequenceMask);
    const std::uint32_t number = memory.number_of(sequence);
    if (memory.is_refused(number) || memory.find(number) != nullptr) break;
    memory.finish(memory.begin(number, ping, Failure::None), Failure::None);
  }
  CHECK(sent >= (std::uint64_t{1} << 32) + 10 * kJump);

  FakeOutput output(storage);
  CHECK(CommandMemory(storage).last_sequence() == sequence);
  CHECK(boot_and_receive(storage, output, sequence, kPing) == 2);
  CHECK(output.runs_of(sequence) == 0);
  const auto older = static_cast<std::uint16_t>((sequence - kRememberedCommands) & kSequenceMask);
  CHECK(boot_and_receive(storage, output, older, kPing) == 0);
  const auto newer = static_cast<std::uint16_t>((sequence + 1) & kSequenceMask);
  CHECK(boot_and_receive(storage, output, newer, kPing) == 2);
  CHECK(output.runs_of(newer) == 1);
}

// The power fails twice, each time after any possible number of octets written for a new command. Whatever is
// left in the storage, no command runs twice, the highest count never goes back, and the next command runs.
static void test_power_cuts_at_any_octet(std::uint16_t jump) {
  constexpr std::uint16_t kCommands = kRememberedCommands + 5;
  constexpr std::size_t kBeforeRun = CommandMemory::kHighestSize + CommandMemory::kIntentSize;
  constexpr std::size_t kWritten = kBeforeRun + CommandMemory::kResultSize;
  FakeStorage filled;
  FakeOutput before(filled);
  for (std::uint16_t sequence = 0; sequence < kCommands; ++sequence) boot_and_receive(filled, before, sequence, kPing);

  for (std::size_t first_cut = 0; first_cut <= kWritten; ++first_cut) {
    for (std::size_t second_cut = 0; second_cut <= kWritten; ++second_cut) {
      FakeStorage storage = filled;
      FakeOutput output(storage);
      std::uint16_t sequence = kCommands - 1;
      std::uint16_t highest = sequence;
      for (const std::size_t cut : {first_cut, second_cut}) {
        sequence = static_cast<std::uint16_t>(sequence + jump);
        storage.octets_until_power_cut = cut;
        boot_and_receive(storage, output, sequence, kPing);
        CHECK(output.runs_of(sequence) == (cut >= kBeforeRun ? 1 : 0));
        storage.octets_until_power_cut = SIZE_MAX;
        storage.powered = true;
        if (cut >= CommandMemory::kHighestSize) highest = sequence;
        CHECK(CommandMemory(storage).last_sequence() == highest);
      }
      // No answer needed for the older ones: some are out of the window by now.
      for (std::uint16_t old = 0; old < kCommands; ++old) boot_and_receive(storage, output, old, kPing);
      for (std::uint16_t old = 0; old < kCommands; ++old) CHECK(output.runs_of(old) == 0);

      const std::size_t reports = boot_and_receive(storage, output, sequence, kPing);
      if (second_cut >= kBeforeRun) {
        // Accepted and completed, or accepted with no claim about the completion.
        CHECK(reports == (second_cut < kWritten ? 1 : 2));
        CHECK(output.runs_of(sequence) == 1);
      } else {
        // It never ran. It runs now, unless a half-written record makes that impossible to tell.
        CHECK(reports == 0 || reports == 2);
        CHECK(output.runs_of(sequence) == (reports == 2 ? 1 : 0));
        if (second_cut <= CommandMemory::kHighestSize) CHECK(reports == 2);
      }
      const auto next = static_cast<std::uint16_t>(sequence + 1);
      CHECK(boot_and_receive(storage, output, next, kPing) == 2);
      CHECK(output.runs_of(next) == 1);
    }
  }
}

// One damaged record, whichever it is: every command of the window is refused or answered, never run again, and
// the damage shows in the storage errors.
static void test_damage_never_runs_a_command_again() {
  constexpr std::uint16_t kCommands = kRememberedCommands + 2;
  FakeStorage good;
  FakeOutput ignored(good);
  for (std::uint16_t sequence = 0; sequence < kCommands; ++sequence) boot_and_receive(good, ignored, sequence, kPing);

  for (std::size_t bit = 0; bit < CommandMemory::kStorageSize * 8; ++bit) {
    FakeStorage storage = good;
    auto& octet = storage.octets[bit / 8];
    octet = static_cast<std::uint8_t>(octet ^ (1 << (bit % 8)));
    CHECK(CommandMemory(storage).last_sequence() == kCommands - 1);
    CHECK(CommandMemory(storage).storage_errors() == 1);
    FakeOutput output(storage);
    for (std::uint16_t old = 0; old < kCommands; ++old) boot_and_receive(storage, output, old, kPing);
    CHECK(output.execution_count == 0);
    // New commands run, the one that reuses the damaged slot too, and that repairs it.
    for (std::uint16_t i = 0; i < kRememberedCommands; ++i) {
      CHECK(boot_and_receive(storage, output, static_cast<std::uint16_t>(kCommands + i), kPing) == 2);
    }
    CHECK(output.execution_count == kRememberedCommands);
    CHECK(CommandMemory(storage).storage_errors() == 0);
  }

  // The slots still give the highest count when both of its records are gone.
  for (std::size_t i = 0; i < 2 * CommandMemory::kHighestSize; ++i) good.octets[i] = 0xA5;
  CHECK(CommandMemory(good).last_sequence() == kCommands - 1);
}

// Within one boot too, a half-written copy of the highest count leaves the other one good.
static void test_the_highest_count_has_two_copies() {
  for (std::size_t cut = 0; cut <= CommandMemory::kHighestSize; ++cut) {
    FakeStorage storage;
    CommandMemory memory(storage);
    for (std::uint32_t number = 300; number < 303; ++number) {
      memory.begin(number, CommandData{17, 1}, Failure::None);
      // Without the slots, which would give the highest count as well.
      std::fill(storage.octets.begin() + 2 * CommandMemory::kHighestSize, storage.octets.end(), std::uint8_t{0});
    }
    storage.octets_until_power_cut = cut;
    memory.begin(1000, CommandData{17, 1}, Failure::None);
    CHECK(CommandMemory(storage).last_sequence() == (cut == CommandMemory::kHighestSize ? 1000 : 302));
  }
}

// Only the count that was in the damaged slot is refused, not the next one that uses the slot.
static void test_a_damaged_slot_can_be_used_again() {
  FakeStorage storage;
  FakeOutput output(storage);
  boot_and_receive(storage, output, 5, kPing);
  storage.octets[2 * CommandMemory::kHighestSize + 5 * CommandMemory::kSlotSize] ^= 1;
  Spacecraft spacecraft(output, storage);
  for (const std::uint16_t count : {5, 38, 37}) {
    const RawPacket raw = telecommand(count, kPing);
    spacecraft.receive(raw.data(), raw.size(), 10);
  }
  CHECK(output.runs_of(5) == 1 && output.runs_of(38) == 1 && output.runs_of(37) == 1);
}

static void test_storage_full_of_noise() {
  FakeStorage storage;
  std::uint32_t noise = 1;
  for (auto& octet : storage.octets) {
    noise = noise * 1664525u + 1013904223u;
    octet = static_cast<std::uint8_t>(noise >> 24);
  }
  FakeOutput output(storage);
  CHECK(boot_and_receive(storage, output, 5, kPing) == 2);
  CHECK(boot_and_receive(storage, output, 5, kPing) == 2);
  CHECK(output.runs_of(5) == 1);
}

static std::uint16_t reported_storage_errors(const FakeOutput& output) {
  const RawPacket& raw = output.packets[(output.packet_count - 1) % output.packets.size()];
  return get_u16(raw.data() + raw.size() - kCrcSize - 4);
}

// A broken chip must not make the spacecraft deaf. Commands are still remembered until the next reboot.
static void test_broken_storage_is_reported_and_commands_still_run() {
  FakeStorage storage;
  FakeOutput output(storage);
  Spacecraft spacecraft(output, storage);
  spacecraft.tick(0, kCharged);
  CHECK(reported_storage_errors(output) == 0);
  storage.broken = true;
  const RawPacket raw = telecommand(5, kPing);
  spacecraft.receive(raw.data(), raw.size(), 10);
  spacecraft.receive(raw.data(), raw.size(), 20);
  CHECK(output.runs_of(5) == 1);
  spacecraft.tick(1000, kCharged);
  CHECK(reported_storage_errors(output) == 3);

  Spacecraft rebooted(output, storage);
  rebooted.tick(0, kCharged);
  CHECK(reported_storage_errors(output) == kRememberedCommands + 2);
}

static void test_file_storage() {
  char path[] = "/tmp/minisat-memory-XXXXXX";
  const int fd = ::mkstemp(path);
  CHECK(fd >= 0);
  // Shorter than the memory, as after a power cut while the file was new.
  CHECK(::write(fd, "half", 4) == 4);
  ::close(fd);
  const CommandData ping{17, 1};
  {
    FileStorage storage(path);
    CHECK(storage.is_open());
    CommandMemory memory(storage);
    CHECK(memory.storage_errors() == 1 && memory.last_sequence() == kNoSequence);
    memory.finish(memory.begin(memory.number_of(9), ping, Failure::None), Failure::NotAllowed);
  }
  {
    FileStorage storage(path);
    CommandMemory memory(storage);
    const RememberedCommand* entry = memory.find(memory.number_of(9));
    CHECK(entry != nullptr && entry->completion == Failure::NotAllowed);
  }
  ::unlink(path);
  CHECK(!FileStorage("/nonexistent/flight.nvm").is_open());
}

int main() {
  test_a_command_is_recognised_after_a_reboot();
  test_commands_out_of_order();
  test_a_copy_that_comes_very_late();
  test_the_count_wraps();
  test_the_number_wraps();
  // The next count, and a jump that lands in the slot of a command that was recent until then.
  test_power_cuts_at_any_octet(1);
  test_power_cuts_at_any_octet(kRememberedCommands - 1);
  test_damage_never_runs_a_command_again();
  test_the_highest_count_has_two_copies();
  test_a_damaged_slot_can_be_used_again();
  test_storage_full_of_noise();
  test_broken_storage_is_reported_and_commands_still_run();
  test_file_storage();
  return summary();
}
