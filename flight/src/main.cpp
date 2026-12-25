// The desktop board: UDP for the radio, a file for the memory chip, a simulation for the sensors.
// It runs on POSIX systems and only talks to this machine.
//
// Usage: flight [--tc-port 10025] [--tm-port 10015] [--memory flight.nvm] [--log FILE] [--no-duplicate-detection]
//
// The log gets one line per executed telecommand: time since boot in ms, sequence count,
// service, subtype and arguments in hexadecimal, result (0 or a failure code of docs/protocol.md).
// Both files continue after a restart, which is how a reboot is simulated.
#include <arpa/inet.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>

#include "file_storage.hpp"
#include "simulation.hpp"
#include "spacecraft.hpp"

namespace {

sockaddr_in loopback(std::uint16_t port) {
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  address.sin_port = htons(port);
  return address;
}

bool parse_port(const char* text, std::uint16_t& port) {
  char* end = nullptr;
  const long value = std::strtol(text, &end, 10);
  if (end == text || *end != '\0' || value < 1 || value > 65535) return false;
  port = static_cast<std::uint16_t>(value);
  return true;
}

class UdpOutput final : public minisat::Output {
 public:
  UdpOutput(int fd, sockaddr_in ground, std::FILE* log) : fd_(fd), ground_(ground), log_(log) {}

  void send(const minisat::RawPacket& packet) override {
    ::sendto(fd_, packet.data(), packet.size(), 0, reinterpret_cast<const sockaddr*>(&ground_), sizeof ground_);
  }

  void executed(const minisat::Execution& execution) override {
    if (log_ == nullptr) return;
    std::fprintf(log_, "%u,%d,", static_cast<unsigned>(execution.time_ms), execution.sequence);
    for (std::size_t i = 0; i < execution.command.size(); ++i) std::fprintf(log_, "%02x", execution.command[i]);
    std::fprintf(log_, ",%d\n", static_cast<int>(execution.result));
    std::fflush(log_);
  }

 private:
  int fd_;
  sockaddr_in ground_;
  std::FILE* log_;
};

}  // namespace

int main(int argc, char** argv) {
  std::uint16_t tc_port = 10025;
  std::uint16_t tm_port = 10015;
  const char* memory_path = "flight.nvm";
  const char* log_path = nullptr;
  bool detect_duplicates = true;
  for (int i = 1; i < argc; ++i) {
    const std::string flag = argv[i];
    const bool has_value = i + 1 < argc;
    if (flag == "--tc-port" && has_value && parse_port(argv[i + 1], tc_port)) {
      ++i;
    } else if (flag == "--tm-port" && has_value && parse_port(argv[i + 1], tm_port)) {
      ++i;
    } else if (flag == "--memory" && has_value) {
      memory_path = argv[++i];
    } else if (flag == "--log" && has_value) {
      log_path = argv[++i];
    } else if (flag == "--no-duplicate-detection") {
      detect_duplicates = false;
    } else {
      std::fprintf(stderr,
                   "usage: flight [--tc-port 10025] [--tm-port 10015] [--memory flight.nvm] [--log FILE] "
                   "[--no-duplicate-detection]\n");
      return 2;
    }
  }

  const int fd = socket(AF_INET, SOCK_DGRAM, 0);
  const sockaddr_in local = loopback(tc_port);
  if (fd < 0 || bind(fd, reinterpret_cast<const sockaddr*>(&local), sizeof local) != 0) {
    std::perror("flight: cannot open the telecommand port");
    return 1;
  }
  minisat::FileStorage storage(memory_path);
  if (!storage.is_open()) {
    std::perror("flight: cannot open the command memory");
    return 1;
  }
  std::FILE* log = nullptr;
  if (log_path != nullptr && (log = std::fopen(log_path, "a")) == nullptr) {
    std::perror("flight: cannot open the log");
    return 1;
  }

  UdpOutput output(fd, loopback(tm_port), log);
  minisat::Spacecraft spacecraft(output, storage, detect_duplicates);
  minisat::Simulation simulation;
  std::printf("flight: telecommands on port %d, telemetry to port %d, command memory in %s\n", tc_port, tm_port,
              memory_path);
  std::fflush(stdout);

  const auto boot = std::chrono::steady_clock::now();
  const auto now_ms = [&] {
    return static_cast<std::uint32_t>(
        std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - boot).count());
  };
  for (;;) {
    const std::uint32_t now = now_ms();
    spacecraft.tick(now, simulation.advance(now, spacecraft.mode()));
    pollfd waiting{fd, POLLIN, 0};
    if (poll(&waiting, 1, 50) > 0) {
      std::uint8_t datagram[minisat::kMaxPacket + 1];  // one more octet, to see that a datagram is too long
      const auto size = recv(fd, datagram, sizeof datagram, 0);
      if (size > 0) spacecraft.receive(datagram, static_cast<std::size_t>(size), now_ms());
    }
  }
}
