CC ?= cc
PYTHON ?= python3
CPPFLAGS += -D_POSIX_C_SOURCE=200809L -D_FILE_OFFSET_BITS=64 -Iserver/include -Ibuild
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror -pthread
LDLIBS += -lsqlite3 -lcrypto -lcjson -pthread
CONTRACT_SOURCES = server/src/net.c server/src/frame.c server/src/codes.c
HEADERS = $(wildcard server/include/*.h) $(wildcard server/src/*.h)
SERVER_SOURCES = $(wildcard server/src/*.c)

.PHONY: all generate contract-test server test gui-test hardening-test slow-test demo-test release-check clean
all: contract-test

generate:
	$(PYTHON) scripts/generate_contract.py

build/contract_peer: $(CONTRACT_SOURCES) tests/mocks/contract_peer.c tests/mocks/handlers.c $(HEADERS)
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(CONTRACT_SOURCES) tests/mocks/contract_peer.c tests/mocks/handlers.c -o $@ $(LDLIBS)

contract-test: build/contract_peer
	$(PYTHON) scripts/generate_contract.py --check
	$(PYTHON) -m unittest discover -s tests -p 'test_contract*.py' -v
	$(PYTHON) -m unittest discover -s tests -p 'test_framing.py' -v

build/assets.h: scripts/embed_assets.py shared/commands.schema.json $(wildcard server/schema/*.sql)
	$(PYTHON) scripts/embed_assets.py

server: build/fsp_server

build/fsp_server: $(SERVER_SOURCES) $(HEADERS) build/assets.h
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SERVER_SOURCES) -o build/fsp_server $(LDLIBS)

test: server build/contract_peer build/io_faults.so
	$(PYTHON) scripts/generate_contract.py --check
	$(PYTHON) -m unittest discover -s tests -v

build/io_faults.so: tests/faults/io_faults.c
	mkdir -p build
	$(CC) -std=c11 -Wall -Wextra -Werror -fPIC -shared $< -o $@ -ldl -pthread

hardening-test: server build/io_faults.so
	$(PYTHON) -m unittest discover -s tests -p 'test_hardening.py' -v

slow-test: server
	PYTHONPATH=tests $(PYTHON) -m unittest discover -s tests/slow -v

demo-test: server
	PYTHONPATH=. $(PYTHON) tests/demo_acceptance.py

release-check: contract-test
	xvfb-run -a $(MAKE) test
	$(MAKE) slow-test
	$(MAKE) demo-test

gui-test: server
	xvfb-run -a $(PYTHON) -m unittest discover -s tests -p 'test_gui_smoke.py' -v

clean:
	$(PYTHON) -c "import shutil; shutil.rmtree('build', ignore_errors=True)"
