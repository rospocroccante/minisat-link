// A byte buffer inside the object that owns it. Nothing in the on-board core uses the heap.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <initializer_list>

namespace minisat {

template <std::size_t Capacity>
class FixedBytes {
 public:
  FixedBytes() = default;
  FixedBytes(std::initializer_list<std::uint8_t> bytes) { append(bytes.begin(), bytes.size()); }

  // Bytes beyond the capacity are dropped. Callers check the size of what comes from outside, and
  // everything built on board has a fixed size that fits.
  void append(const std::uint8_t* bytes, std::size_t size) {
    for (std::size_t i = 0; i < size; ++i) put_u8(bytes[i]);
  }
  void put_u8(std::uint8_t value) {
    if (size_ < Capacity) bytes_[size_++] = value;
  }
  void put_u16(std::uint16_t value) {
    put_u8(static_cast<std::uint8_t>(value >> 8));
    put_u8(static_cast<std::uint8_t>(value));
  }
  void put_u32(std::uint32_t value) {
    put_u16(static_cast<std::uint16_t>(value >> 16));
    put_u16(static_cast<std::uint16_t>(value));
  }

  const std::uint8_t* data() const { return bytes_.data(); }
  std::size_t size() const { return size_; }
  std::uint8_t operator[](std::size_t i) const { return bytes_[i]; }

  bool operator==(const FixedBytes& other) const {
    if (size_ != other.size_) return false;
    for (std::size_t i = 0; i < size_; ++i) {
      if (bytes_[i] != other.bytes_[i]) return false;
    }
    return true;
  }

 private:
  std::array<std::uint8_t, Capacity> bytes_{};
  std::size_t size_ = 0;
};

inline std::uint16_t get_u16(const std::uint8_t* bytes) {
  return static_cast<std::uint16_t>((bytes[0] << 8) | bytes[1]);
}

inline std::uint32_t get_u32(const std::uint8_t* bytes) {
  return (static_cast<std::uint32_t>(get_u16(bytes)) << 16) | get_u16(bytes + 2);
}

}  // namespace minisat
