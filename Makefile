FSTAR ?= fstar.exe
OCAMLFIND ?= ocamlfind
PACKAGES = unix,threads,yojson,sha,zarith

.PHONY: all verify extract test clean
all: fstcheck

build:
	mkdir -p build

verify: | build
	$(FSTAR) --report_assumes error --cache_checked_modules --cache_dir build Fold.fst

extract: verify
	$(FSTAR) --cache_dir build --codegen OCaml --custard_entry_module Fold --custard_split --odir build Fold.fst

fstcheck: Fold.fst clean.ml daemon.ml Makefile
	$(MAKE) extract
	$(OCAMLFIND) ocamlopt -package $(PACKAGES) -linkpkg -I build build/Fold.ml clean.ml daemon.ml -o $@

test: fstcheck Fold_test.ml
	$(OCAMLFIND) ocamlopt -package yojson -linkpkg -I build build/Fold.ml Fold_test.ml -o build/fold-test
	./build/fold-test
	FSTCHECK_TEST_MODE=fake python3 tests/test_e2e.py
	FSTCHECK_TEST_MODE=real python3 tests/test_e2e.py
	python3 tests/test_shorthand.py
	python3 tests/test_clean.py
	python3 tests/test_differential.py
	python3 tests/test_path_identity.py
	python3 tests/test_solver_failure.py
	python3 tests/test_idle.py
	python3 tests/test_doctor.py

clean:
	rm -rf build fstcheck daemon.cmi daemon.cmx daemon.o clean.cmi clean.cmx clean.o Fold_test.cmi Fold_test.cmx Fold_test.o

.PHONY: demo
demo: fstcheck
	python3 demo.py
