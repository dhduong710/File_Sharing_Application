CC ?= cc
PYTHON ?= python3
CPPFLAGS += -D_POSIX_C_SOURCE=200809L -D_FILE_OFFSET_BITS=64 -Iserver/include
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror -pthread
LDLIBS += -lsqlite3 -lcrypto -lcjson -pthread
CONTRACT_SOURCES = server/src/net.c server/src/frame.c server/src/codes.c
HEADERS = $(wildcard server/include/*.h) server/src/io_internal.h
SERVER_SOURCES = $(wildcard server/src/*.c)

.PHONY: all generate contract-test server test clean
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

# M0 supplies interfaces, not a fake production server. M1 adds main.c.
server:
	@test -f server/src/main.c || { echo 'M1 pending: server/src/main.c and real handlers are not implemented.' >&2; exit 1; }
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SERVER_SOURCES) -o build/fsp_server $(LDLIBS)

test: server
	$(PYTHON) -m unittest discover -s tests -v

clean:
	$(PYTHON) -c "import shutil; shutil.rmtree('build', ignore_errors=True)"
