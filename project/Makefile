PYTHON ?= python3

.PHONY: build run verify

build:
	$(PYTHON) -m funny_jvm build examples/gcd.fn -o build

run:
	$(PYTHON) -m funny_jvm run examples/gcd.fn gcd 48 18 -o build

verify:
	$(PYTHON) -m funny_jvm verify examples/contracts.fn -o build/vc
