cmake_minimum_required(VERSION 3.16)
project(minisat_flight CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()
add_compile_options(-Wall -Wextra -Wpedantic)
option(WARNINGS_AS_ERRORS "Used in CI, where the compiler is known" OFF)
if(WARNINGS_AS_ERRORS)
  add_compile_options(-Werror)
endif()

# The on-board core. It also compiles for a microcontroller, see cmake/cortex-m4.cmake.
add_library(minisat src/ccsds.cpp src/command_memory.cpp src/spacecraft.cpp)
target_include_directories(minisat PUBLIC src)
target_compile_options(minisat PRIVATE -fno-exceptions -fno-rtti)

if(CMAKE_SYSTEM_NAME STREQUAL "Generic")
  return()  # no operating system: the program and the tests below need one
endif()

add_executable(flight src/main.cpp)
target_link_libraries(flight minisat)

enable_testing()
foreach(name packets memory spacecraft)
  add_executable(test_${name} tests/test_${name}.cpp)
  target_link_libraries(test_${name} minisat)
  add_test(NAME ${name} COMMAND test_${name} ${CMAKE_CURRENT_SOURCE_DIR}/../protocol/vectors.txt)
endforeach()
