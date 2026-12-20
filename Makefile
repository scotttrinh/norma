FSTAR ?= fstar.exe
export FSTAR

.PHONY: all verify extract norma test clean
all: norma

verify:
	dune build src/check/Fold.fst.checked

extract:
	dune build src/check/Fold.ml

norma:
	dune build $(DUNE_FLAGS) norma

.PHONY: self-check
self-check:
	@set -e; for file in $(wildcard src/*.fst src/check/*.fst); do \
		./dev/bin/norma check "$$file" --clean; \
	done
	@set -e; for file in $(wildcard src/*.ml src/*.mli src/check/*.ml src/check/*.mli); do \
		./dev/bin/norma check "$$file" --trust-project; \
	done

test: norma
	dune runtest
	NORMA_TEST_MODE=fake python3 tests/test_e2e.py
	NORMA_TEST_MODE=real python3 tests/test_e2e.py
	python3 tests/test_check.py
	python3 tests/test_auto_replace.py
	python3 tests/test_clean.py
	python3 tests/test_project.py
	python3 tests/test_multi_root.py
	python3 tests/test_config.py
	python3 tests/test_eval_harness.py
	python3 tests/test_env_fingerprint.py
	python3 tests/test_inspect.py
	python3 tests/test_differential.py
	python3 tests/test_policy.py
	python3 tests/gate_test.py
	python3 tests/multi_file_gate_test.py
	python3 tests/test_path_identity.py
	python3 tests/test_solver_failure.py
	python3 tests/test_idle.py
	python3 tests/test_doctor.py
	python3 tests/test_native.py
	python3 tests/test_project_check.py
	python3 tests/test_project_check_race.py
	python3 tests/test_project_check_norma.py

SAMPLES ?= 5
.PHONY: extraction-bench
extraction-bench:
	@python3 tests/extraction.py --samples $(SAMPLES)

GATE_JOBS ?= 2
.PHONY: gate
gate: norma
	python3 tests/gate.py --seed 12 --count 1000 --jobs $(GATE_JOBS)

.PHONY: multi-file-gate
multi-file-gate: norma
	python3 tests/multi_file_gate.py --seed 12 --count 24 --jobs $(GATE_JOBS)

clean:
	dune clean
	rm -rf build norma

.PHONY: demo
demo: norma
	python3 demo.py
