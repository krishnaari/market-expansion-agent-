.PHONY: install init eval test demo

install:
	pip install -e ".[dev]"

init:
	mea init

eval:
	mea eval

test:
	pytest -q

demo: init
	mea ask "Which planning areas in Collin County should we build next?"
	mea ask "How do the filters narrow Collin County?"
	mea ask "Which construction projects in Hays are blocked or late?"
	mea ask "Did anyone mention new home developments?"
