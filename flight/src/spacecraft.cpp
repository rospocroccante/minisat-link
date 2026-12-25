#include "spacecraft.hpp"

namespace minisat {

namespace {

constexpr std::uint8_t kVerification = 1;
constexpr std::uint8_t kHousekeeping = 3;
constexpr std::uint8_t kFunction = 8;
constexpr std::uint8_t kTest = 17;

}  // namespace

Spacecraft::Spacecraft(Output& output, Storage& storage, bool detect_duplicates)
    : output_(output), memory_(storage), detect_duplicates_(detect_duplicates) {}

void Spacecraft::tick(std::uint32_t now_ms, const Measurements& measurements) {
  uptime_rest_ms_ += now_ms - last_tick_ms_;
  uptime_s_ += uptime_rest_ms_ / 1000;
  uptime_rest_ms_ %= 1000;
  last_tick_ms_ = now_ms;

  measurements_ = measurements;
  // Fault protection runs on board: it must not depend on the radio link.
  if (measurements_.battery_mv < kBatterySafeMv) mode_ = Mode::Safe;

  if (hk_due_ || now_ms - last_hk_ms_ >= hk_interval_ms_) {
    send_housekeeping(now_ms);
    last_hk_ms_ = now_ms;
    hk_due_ = false;
  }
}

void Spacecraft::receive(const std::uint8_t* raw, std::size_t size, std::uint32_t now_ms) {
  const auto packet = decode(raw, size);
  if (!packet || packet->type != PacketType::Telecommand || packet->apid != kApid ||
      packet->data.size() < 2 || packet->data.size() > kMaxCommand) {
    return;  // a damaged packet cannot be trusted, not even to report it
  }
  CommandData command;
  command.append(packet->data.data(), packet->data.size());

  const std::uint32_t number = memory_.number_of(packet->sequence);
  if (detect_duplicates_) {
    if (memory_.is_refused(number)) return;  // it may have run already: do not run it, and claim nothing
    if (const RememberedCommand* old = memory_.find(number)) {
      // A repeated telecommand means that our reports were lost: answer again, do not execute again.
      // Another command under a used count gets no answer, or the ground would take it for one about the first.
      if (old->command == command) report(*old, now_ms);
      return;
    }
  }

  RememberedCommand& entry = memory_.begin(number, command, check(command));
  if (entry.acceptance == Failure::None) {
    ++accepted_;
    const Failure result = execute(command);
    output_.executed({now_ms, packet->sequence, command, result});
    memory_.finish(entry, result);
  } else {
    ++rejected_;
  }
  report(entry, now_ms);
}

// Acceptance: is this a command we know, with well-formed arguments?
Failure Spacecraft::check(const CommandData& command) {
  const std::uint8_t service = command[0];
  const std::uint8_t subtype = command[1];
  const std::size_t arguments = command.size() - 2;
  if (service == kTest && subtype == 1) {
    return arguments == 0 ? Failure::None : Failure::BadArgument;
  }
  if (service == kFunction && subtype == 1) {
    return arguments == 1 && command[2] <= 2 ? Failure::None : Failure::BadArgument;
  }
  if (service == kHousekeeping && subtype == 31) {
    if (arguments != 2) return Failure::BadArgument;
    const std::uint16_t interval = get_u16(command.data() + 2);
    return interval >= 200 && interval <= 10000 ? Failure::None : Failure::BadArgument;
  }
  return Failure::UnknownCommand;
}

// Execution: is it allowed in the current state?
Failure Spacecraft::execute(const CommandData& command) {
  if (command[0] == kFunction) {
    const auto wanted = static_cast<Mode>(command[2]);
    if (wanted != Mode::Safe && measurements_.battery_mv < kBatterySafeMv) return Failure::NotAllowed;
    if (wanted == Mode::Payload) {
      const bool from_safe = mode_ == Mode::Safe;
      if (from_safe || measurements_.battery_mv < kBatteryPayloadMinMv) return Failure::NotAllowed;
    }
    mode_ = wanted;
  } else if (command[0] == kHousekeeping) {
    hk_interval_ms_ = get_u16(command.data() + 2);
    hk_due_ = true;  // the ground needs the new interval to tell when telemetry is late
  }
  return Failure::None;
}

void Spacecraft::report(const RememberedCommand& command, std::uint32_t now_ms) {
  report_stage(1, command, command.acceptance, now_ms);
  // Without a completion on record we do not know the outcome, and do not claim one.
  if (command.completion) report_stage(7, command, *command.completion, now_ms);
}

void Spacecraft::report_stage(std::uint8_t ok_subtype, const RememberedCommand& command, Failure failure,
                              std::uint32_t now_ms) {
  const bool failed = failure != Failure::None;
  PacketData telecommand;
  telecommand.append(command.command.data(), command.command.size());
  PacketData body;
  body.put_u16(kApid);
  body.put_u16(command.sequence());
  body.put_u16(crc_of(encode({PacketType::Telecommand, kApid, command.sequence(), telecommand})));
  if (failed) body.put_u8(static_cast<std::uint8_t>(failure));
  send(kVerification, static_cast<std::uint8_t>(ok_subtype + (failed ? 1 : 0)), body, now_ms);
}

void Spacecraft::send_housekeeping(std::uint32_t now_ms) {
  PacketData body;
  body.put_u8(static_cast<std::uint8_t>(mode_));
  body.put_u16(measurements_.battery_mv);
  body.put_u16(static_cast<std::uint16_t>(measurements_.temperature_centidegrees));
  body.put_u32(uptime_s_);
  body.put_u16(accepted_);
  body.put_u16(rejected_);
  body.put_u16(hk_interval_ms_);
  body.put_u16(memory_.storage_errors());
  body.put_u16(memory_.last_sequence());
  send(kHousekeeping, 25, body, now_ms);
}

void Spacecraft::send(std::uint8_t service, std::uint8_t subtype, const PacketData& body, std::uint32_t now_ms) {
  Packet packet;
  packet.sequence = tm_sequence_;
  tm_sequence_ = (tm_sequence_ + 1) & kSequenceMask;
  packet.data.put_u8(service);
  packet.data.put_u8(subtype);
  packet.data.put_u32(now_ms);
  packet.data.append(body.data(), body.size());
  output_.send(encode(packet));
}

}  // namespace minisat
