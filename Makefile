FSTAR ?= fstar.exe
OCAMLFIND ?= ocamlfind
PACKAGES = unix,threads,yojson,sha,zarith

.PHONY: all verify extract test clean
all: norma

build:
	mkdir -p build

verify: | build
	$(FSTAR) --report_assumes error --cache_checked_modules --cache_dir build src/check/Fold.fst

extract: verify
	$(FSTAR) --cache_dir build --codegen OCaml --custard_entry_module Fold --custard_split --odir build src/check/Fold.fst

norma: src/check/Fold.fst src/config.ml src/check/project.ml src/check/clean.ml src/check/check.ml src/main.ml Makefile
	$(MAKE) extract
	cp src/config.ml src/check/project.ml src/check/clean.ml src/check/check.ml src/main.ml build/
	$(OCAMLFIND) ocamlopt -package $(PACKAGES) -linkpkg -I build build/Fold.ml build/config.ml build/project.ml build/clean.ml build/check.ml build/main.ml -o $@

test: norma tests/Fold_test.ml
	cp tests/Fold_test.ml build/
	$(OCAMLFIND) ocamlopt -package yojson -linkpkg -I build build/Fold.ml build/Fold_test.ml -o build/fold-test
	./build/fold-test
	NORMA_TEST_MODE=fake python3 tests/test_e2e.py
	NORMA_TEST_MODE=real python3 tests/test_e2e.py
	python3 tests/test_check.py
	python3 tests/test_clean.py
	python3 tests/test_project.py
	python3 tests/test_multi_root.py
	python3 tests/test_config.py
	python3 tests/test_inspect.py
	python3 tests/test_differential.py
	python3 tests/test_policy.py
	python3 tests/gate_test.py
	python3 tests/test_path_identity.py
	python3 tests/test_solver_failure.py
	python3 tests/test_idle.py
	python3 tests/test_doctor.py

SAMPLES ?= 5
.PHONY: extraction-bench
extraction-bench:
	@python3 tests/extraction.py --samples $(SAMPLES)

GATE_JOBS ?= 2
.PHONY: gate
gate: norma
	python3 tests/gate.py --seed 12 --count 1000 --jobs $(GATE_JOBS)

clean:
	rm -rf build norma

.PHONY: demo
demo: norma
	python3 demo.py
