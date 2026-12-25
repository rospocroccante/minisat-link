#include "command_memory.hpp"

#include <algorithm>

namespace minisat {

namespace {

using HighestRecord = FixedBytes<CommandMemory::kHighestSize>;
using IntentRecord = FixedBytes<CommandMemory::kIntentSize>;
using ResultRecord = FixedBytes<CommandMemory::kResultSize>;

constexpr std::uint32_t kTurn = kSequenceMask + 1;

constexpr std::size_t intent_offset(std::size_t slot) {
  return 2 * CommandMemory::kHighestSize + slot * CommandMemory::kSlotSize;
}
constexpr std::size_t result_offset(std::size_t slot) { return intent_offset(slot) + CommandMemory::kIntentSize; }

bool crc_matches(const std::uint8_t* record, std::size_t size) {
  return crc16(record, size - kCrcSize) == get_u16(record + size - kCrcSize);
}

bool is_blank(const std::uint8_t* record, std::size_t size) {
  return std::all_of(record, record + size, [](std::uint8_t octet) { return octet == 0; });
}

// Correct across the wrap: a newer command is always less than half a turn of the count ahead.
bool is_ahead(std::uint32_t number, std::uint32_t reference) {
  const std::uint32_t distance = number - reference;
  return distance != 0 && distance < kTurn / 2;
}

bool is_failure(std::uint8_t value) { return value <= static_cast<std::uint8_t>(Failure::NotAllowed); }

HighestRecord encode_highest(std::uint32_t number) {
  HighestRecord record;
  record.put_u32(number);
  record.put_u16(crc16(record.data(), record.size()));
  return record;
}

IntentRecord encode_intent(const RememberedCommand& entry) {
  IntentRecord record;
  record.put_u32(entry.number);
  record.put_u8(static_cast<std::uint8_t>(entry.acceptance));
  record.put_u8(static_cast<std::uint8_t>(entry.command.size()));
  record.append(entry.command.data(), entry.command.size());
  for (std::size_t i = entry.command.size(); i < kMaxCommand; ++i) record.put_u8(0);
  record.put_u16(crc16(record.data(), record.size()));
  return record;
}

std::optional<RememberedCommand> decode_intent(const std::uint8_t* record, std::size_t slot) {
  if (!crc_matches(record, CommandMemory::kIntentSize)) return std::nullopt;
  RememberedCommand entry;
  entry.number = get_u32(record);
  if (entry.number % kRememberedCommands != slot || !is_failure(record[4]) || record[5] > kMaxCommand) {
    return std::nullopt;
  }
  entry.acceptance = static_cast<Failure>(record[4]);
  entry.command.append(record + 6, record[5]);
  return entry;
}

ResultRecord encode_result(std::uint32_t number, Failure completion) {
  ResultRecord record;
  record.put_u32(number);
  record.put_u8(static_cast<std::uint8_t>(completion));
  record.put_u16(crc16(record.data(), record.size()));
  return record;
}

// The number ties a result to its intent: one left by the previous command in the slot does not count.
std::optional<Failure> decode_result(const std::uint8_t* record, std::uint32_t number) {
  if (!crc_matches(record, CommandMemory::kResultSize) || get_u32(record) != number || !is_failure(record[4])) {
    return std::nullopt;
  }
  return static_cast<Failure>(record[4]);
}

}  // namespace

CommandMemory::CommandMemory(Storage& storage) : storage_(storage) { load(); }

void CommandMemory::load() {
  for (std::size_t copy = 0; copy < 2; ++copy) {
    std::uint8_t record[kHighestSize];
    if (!storage_.read(copy * kHighestSize, record, sizeof record)) {
      count_error();
    } else if (crc_matches(record, sizeof record)) {
      const std::uint32_t number = get_u32(record);
      if (highest_ && !is_ahead(number, *highest_)) continue;
      highest_ = number;
      next_copy_ = 1 - copy;
    } else if (!is_blank(record, sizeof record)) {
      count_error();
    }
  }
  for (std::size_t slot = 0; slot < kRememberedCommands; ++slot) {
    std::uint8_t record[kSlotSize];
    if (!storage_.read(intent_offset(slot), record, sizeof record)) {
      damaged_slots_ |= std::uint32_t{1} << slot;
      count_error();
      continue;
    }
    if (is_blank(record, kIntentSize)) continue;
    slots_[slot] = decode_intent(record, slot);
    if (!slots_[slot]) {
      damaged_slots_ |= std::uint32_t{1} << slot;
      count_error();
      continue;
    }
    const std::uint8_t* result = record + kIntentSize;
    const std::uint32_t number = slots_[slot]->number;
    slots_[slot]->completion = decode_result(result, number);
    if (!crc_matches(result, kResultSize) && !is_blank(result, kResultSize)) count_error();
    if (!highest_ || is_ahead(number, *highest_)) highest_ = number;  // the newest copy was damaged or not written
  }
  highest_at_boot_ = highest_.value_or(0);
  if (!highest_) damaged_slots_ = 0;  // nothing readable at all: start as a new spacecraft, not a deaf one
}

std::uint32_t CommandMemory::number_of(std::uint16_t sequence) const {
  if (!highest_) return sequence;
  const std::uint32_t ahead = (sequence - *highest_) & kSequenceMask;
  return ahead < kTurn / 2 ? *highest_ + ahead : *highest_ + ahead - kTurn;
}

bool CommandMemory::is_refused(std::uint32_t number) const {
  if (!highest_ || is_ahead(number, *highest_)) return false;
  if (*highest_ - number >= kRememberedCommands) return true;
  const bool damaged = (damaged_slots_ >> (number % kRememberedCommands)) & 1;
  return damaged && highest_at_boot_ - number < kRememberedCommands;
}

const RememberedCommand* CommandMemory::find(std::uint32_t number) const {
  const auto& entry = slots_[number % kRememberedCommands];
  return entry && entry->number == number ? &*entry : nullptr;
}

RememberedCommand& CommandMemory::begin(std::uint32_t number, const CommandData& command, Failure acceptance) {
  if (!highest_ || is_ahead(number, *highest_)) {
    highest_ = number;
    const HighestRecord record = encode_highest(number);
    if (write(next_copy_ * kHighestSize, record.data(), record.size())) next_copy_ = 1 - next_copy_;
  }
  const std::size_t slot = number % kRememberedCommands;
  RememberedCommand& entry = slots_[slot].emplace();
  entry.number = number;
  entry.acceptance = acceptance;
  entry.command = command;
  const IntentRecord record = encode_intent(entry);
  write(intent_offset(slot), record.data(), record.size());
  return entry;
}

void CommandMemory::finish(RememberedCommand& entry, Failure completion) {
  entry.completion = completion;
  const ResultRecord record = encode_result(entry.number, completion);
  write(result_offset(entry.number % kRememberedCommands), record.data(), record.size());
}

std::uint16_t CommandMemory::last_sequence() const {
  return highest_ ? static_cast<std::uint16_t>(*highest_ & kSequenceMask) : kNoSequence;
}

bool CommandMemory::write(std::size_t offset, const std::uint8_t* data, std::size_t size) {
  const bool written = storage_.write(offset, data, size);
  if (!written) count_error();
  return written;
}

void CommandMemory::count_error() {
  if (storage_errors_ < UINT16_MAX) ++storage_errors_;
}

}  // namespace minisat
