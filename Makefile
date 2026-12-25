# Needs CMake, a C++17 compiler, uv (it fetches Python 3.12) and Node 22.18 or later.
PYTHON := ground/.venv/bin/python
CMAKE_FLAGS ?=
PORT ?= 8000
# Options of link/lossy_link.py, for example: make demo LINK="--loss 0.4 --corrupt 0.1"
LINK ?=
# Options of the campaign, listed by: cd ground && .venv/bin/python -m campaign --help
CAMPAIGN ?=

.PHONY: setup build test firmware demo campaign clean

setup:
	cd ground && uv sync --locked --extra dev
	cd web && npm ci

build: setup
	cmake -S flight -B flight/build $(CMAKE_FLAGS)
	cmake --build flight/build
	cd web && npm run build

test: build
	ctest --test-dir flight/build --output-on-failure
	cd ground && FLIGHT_BIN=$(CURDIR)/flight/build/flight .venv/bin/python -m pytest
	cd web && npm test

# Compiles the on-board core for a Cortex-M4 and checks that nothing in it asks for heap memory.
# Needs the GNU Arm Embedded toolchain, on Debian: gcc-arm-none-eabi libstdc++-arm-none-eabi-newlib.
firmware:
	cmake -S flight -B flight/build-cortex-m4 -DCMAKE_TOOLCHAIN_FILE=cmake/cortex-m4.cmake -DCMAKE_BUILD_TYPE=MinSizeRel $(CMAKE_FLAGS)
	cmake --build flight/build-cortex-m4
	arm-none-eabi-size -t flight/build-cortex-m4/libminisat.a
	! arm-none-eabi-nm -u flight/build-cortex-m4/libminisat.a | grep -E 'malloc|calloc|realloc|free|_Zn[wa]|_Zd[la]|__cxa'

demo: build
	$(PYTHON) demo.py --port $(PORT) $(LINK)

campaign: build
	cd ground && .venv/bin/python -m campaign --out ../campaign-report $(CAMPAIGN)

clean:
	rm -rf campaign-report flight/build flight/build-cortex-m4 flight/flight.nvm ground/ground.sqlite3 ground/.venv ground/*.egg-info web/dist web/node_modules
