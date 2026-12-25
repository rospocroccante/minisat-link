// A file in place of the non-volatile memory chip, for POSIX systems.
#pragma once

#include <fcntl.h>
#include <unistd.h>

#include "command_memory.hpp"

namespace minisat {

class FileStorage final : public Storage {
 public:
  explicit FileStorage(const char* path) : fd_(::open(path, O_RDWR | O_CREAT, 0644)) {
    // A new file reads as zeros, which no record matches.
    if (fd_ >= 0 && ::ftruncate(fd_, CommandMemory::kStorageSize) != 0) close();
  }
  ~FileStorage() { close(); }
  FileStorage(const FileStorage&) = delete;
  FileStorage& operator=(const FileStorage&) = delete;

  bool is_open() const { return fd_ >= 0; }

  bool read(std::size_t offset, std::uint8_t* data, std::size_t size) override {
    return ::pread(fd_, data, size, static_cast<off_t>(offset)) == static_cast<ssize_t>(size);
  }
  bool write(std::size_t offset, const std::uint8_t* data, std::size_t size) override {
    return ::pwrite(fd_, data, size, static_cast<off_t>(offset)) == static_cast<ssize_t>(size) && ::fsync(fd_) == 0;
  }

 private:
  void close() {
    if (fd_ >= 0) ::close(fd_);
    fd_ = -1;
  }

  int fd_;
};

}  // namespace minisat
