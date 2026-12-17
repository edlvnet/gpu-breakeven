PYTHON ?= python3

.PHONY: all test regress regress-all report sensitivity calc calc-power per-token dump verify refresh clean

all: test regress report

test:
	$(PYTHON) -m unittest discover -s tests -t . -v

regress:
	$(PYTHON) -m gpu_breakeven regress

regress-all:
	$(PYTHON) -m gpu_breakeven regress --all

report:
	$(PYTHON) -m gpu_breakeven report

sensitivity:
	$(PYTHON) -m gpu_breakeven sensitivity

calc:
	$(PYTHON) -m gpu_breakeven calc

calc-power:
	$(PYTHON) -m gpu_breakeven calc --power industrial

per-token:
	$(PYTHON) -m gpu_breakeven per-token

dump:
	$(PYTHON) -m gpu_breakeven dump

verify: test regress

refresh:
	$(PYTHON) tools/refresh_sources.py

clean:
	rm -rf __pycache__ gpu_breakeven/__pycache__ tests/__pycache__
