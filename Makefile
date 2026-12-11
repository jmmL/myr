GORGE_DIR ?= ../gorge
CARDS_DIR ?= $(CURDIR)/.cards
UNAME_S   := $(shell uname -s)

ifeq ($(UNAME_S),Darwin)
  LIB_OUT   := organic/liborganic.dylib
  GO_TAGS   :=
else
  LIB_OUT   := organic/liborganic.so
  GO_TAGS   := -tags openblas
endif

.PHONY: help build build-lib build-play cards web test play clean

help:
	@echo "Targets:"
	@echo "  make cards       Fetch pinned Forge card scripts (GPL-3.0) into .cards/"
	@echo "  make build       Build liborganic shared library and browser arena binary"
	@echo "  make web         Build gorge's browser frontend (requires Node 20.19+)"
	@echo "  make test        Run Go unit tests for go/organic"
	@echo "  make play        Start the browser arena on http://127.0.0.1:8081"
	@echo "  make clean       Remove compiled binaries and cgo headers"

cards:
	$(MAKE) -C $(GORGE_DIR) CARDS_DIR=$(CARDS_DIR) cards

web:
	$(MAKE) -C $(GORGE_DIR) web

build: build-lib build-play

build-lib:
	go build $(GO_TAGS) -buildmode=c-shared -o $(LIB_OUT) ./go/organic/cmd/liborganic

build-play:
	mkdir -p play/bin
	go build -o play/bin/playaline ./play/aline

test:
	GORGE_CARDS=$(CARDS_DIR) go test ./go/organic/...

play:
	GORGE_DIR=$(GORGE_DIR) GORGE_CARDS=$(CARDS_DIR) ./play/play.sh

clean:
	rm -f organic/liborganic.dylib organic/liborganic.so organic/liborganic.h
	rm -rf play/bin
