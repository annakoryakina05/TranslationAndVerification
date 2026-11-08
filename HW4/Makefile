PY ?= python3

.PHONY: test ir sema parser lexer unittest examples clean
test:     lexer parser sema ir
ir:       ; $(PY) -m funny_ir test
sema:     ; $(PY) -m funny_sema test
parser:   ; $(PY) -m funny_parser all
lexer:    ; $(PY) -m funny_lexer all
unittest: ; $(PY) -m unittest discover -s tests -v
examples:
	for f in tests/ir/*.fn; do n=$$(basename $$f .fn); cp $$f examples/ir/$$n.fn; \
	  $(PY) -m funny_ir build $$f > examples/ir/$$n.out.txt; done
	$(PY) -m funny_ir build tests/ir/06_loops.fn --dot examples/ir/graphs > /dev/null
clean:    ; rm -rf out REPORT.md __pycache__ */__pycache__ tests/__pycache__
