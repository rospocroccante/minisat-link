// Decides whether a telecommand is new, and keeps the answers to the last ones. No copy of a command runs a
// second time, however late it arrives and also after a reboot: everything here is in non-volatile storage.
//
// The memory is a window over the sequence counts: the highest one received and the 31 before it. A count in the
// window is new if its slot does not hold it. A count older than the window is refused, because nobody remembers
// whether it ran. The window needs no clock and no assumption about delays.
//
// Layout, with a CRC-16 at the end of each record:
//   highest  number u32                                          two copies, written in turn
//   32 slots, a command goes to the slot number % 32:
//     intent  number u32, acceptance u8, size u8, command 8 octets  written before the command runs
//     result  number u32, completion u8                             written after it ran
// Power can fail at any octet. The highest number goes first, so the command that used to be in the slot is
// already out of the window when the intent overwrites it. A record that fails its CRC may be half-written or
// damaged later, and nobody can tell which. Its command may have run: without a result it is remembered with no
// completion, without an intent its count is refused. A record of zeros was never written.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>

#include "ccsds.hpp"
#include "fixed_bytes.hpp"

namespace minisat {

// FRAM, EEPROM or a file, filled with zeros before the first use. NOR flash would need an erase and wear
// levelling layer below this interface.
class Storage {
 public:
  // Both return false on failure. The octets must be safe from a power cut when write returns.
  virtual bool read(std::size_t offset, std::uint8_t* data, std::size_t size) = 0;
  virtual bool write(std::size_t offset, const std::uint8_t* data, std::size_t size) = 0;

 protected:
  ~Storage() = default;
};

enum class Failure : std::uint8_t { None = 0, UnknownCommand = 1, BadArgument = 2, NotAllowed = 3 };

constexpr std::size_t kMaxCommand = 8;  // service, subtype and arguments; the longest today is 4
using CommandData = FixedBytes<kMaxCommand>;

struct RememberedCommand {
  std::uint32_t number = 0;  // see CommandMemory::number_of
  Failure acceptance = Failure::None;
  CommandData command;
  std::optional<Failure> completion;  // empty when the command was rejected or a reboot interrupted it

  std::uint16_t sequence() const { return static_cast<std::uint16_t>(number & kSequenceMask); }
};

constexpr std::size_t kRememberedCommands = 32;  // WINDOW in ground/groundstation/commands.py
constexpr std::uint16_t kNoSequence = 0xFFFF;

class CommandMemory {
 public:
  static constexpr std::size_t kHighestSize = 4 + 2;
  static constexpr std::size_t kIntentSize = 4 + 1 + 1 + kMaxCommand + 2;
  static constexpr std::size_t kResultSize = 4 + 1 + 2;
  static constexpr std::size_t kSlotSize = kIntentSize + kResultSize;
  static constexpr std::size_t kStorageSize = 2 * kHighestSize + kRememberedCommands * kSlotSize;

  explicit CommandMemory(Storage& storage);

  // The 14-bit sequence count wraps. This extends it to a number that does not, by taking the count as newer than
  // the highest one when it is less than half a turn ahead, and as older otherwise. The number wraps as well, after
  // 2^32, so numbers are only compared by their distance.
  std::uint32_t number_of(std::uint16_t sequence) const;

  // True when the command may have run and nobody remembers: older than the window, or its record is damaged.
  bool is_refused(std::uint32_t number) const;

  // The pointer is valid until the next call of begin.
  const RememberedCommand* find(std::uint32_t number) const;

  // Call begin before the command runs and finish after it. When the storage fails, the command is still
  // remembered until the next reboot: a broken memory chip must not make the spacecraft deaf.
  RememberedCommand& begin(std::uint32_t number, const CommandData& command, Failure acceptance);
  void finish(RememberedCommand& entry, Failure completion);

  // The highest sequence count received, kNoSequence before the first command.
  std::uint16_t last_sequence() const;

  // Failed reads and writes since boot, and damaged records found at boot.
  std::uint16_t storage_errors() const { return storage_errors_; }

 private:
  void load();
  bool write(std::size_t offset, const std::uint8_t* data, std::size_t size);
  void count_error();

  Storage& storage_;
  std::array<std::optional<RememberedCommand>, kRememberedCommands> slots_{};
  std::optional<std::uint32_t> highest_;
  std::uint32_t damaged_slots_ = 0;       // one bit each, for the window as it was at boot
  std::uint32_t highest_at_boot_ = 0;
  std::size_t next_copy_ = 0;  // which copy of the highest number to overwrite: never the only good one
  std::uint16_t storage_errors_ = 0;
};

}  // namespace minisat
