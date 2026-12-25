// Stand-in for the sensors of the flight program on a desktop: a simple power and thermal model.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>

#include "spacecraft.hpp"

namespace minisat {

class Simulation {
 public:
  Measurements advance(std::uint32_t now_ms, Mode mode) {
    constexpr double kBatteryFullMv = 8400;
    constexpr double kBatteryMvPerSecond[] = {6.0, 2.0, -25.0};  // by mode
    constexpr double kTargetTemperature[] = {12.0, 20.0, 38.0};
    const double seconds = (now_ms - last_ms_) / 1000.0;
    const auto index = static_cast<std::size_t>(mode);
    last_ms_ = now_ms;
    battery_mv_ = std::clamp(battery_mv_ + kBatteryMvPerSecond[index] * seconds, 0.0, kBatteryFullMv);
    temperature_ += (kTargetTemperature[index] - temperature_) * std::min(1.0, seconds / 30.0);
    return {static_cast<std::uint16_t>(battery_mv_), static_cast<std::int16_t>(temperature_ * 100)};
  }

 private:
  std::uint32_t last_ms_ = 0;
  double battery_mv_ = 8000;
  double temperature_ = 15;
};

}  // namespace minisat
