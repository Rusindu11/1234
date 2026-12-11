PY ?= python3

.PHONY: help install data check train sample eval serve

help:
	@echo "make install  - pip install -r requirements.txt"
	@echo "make data     - download corpora and build train.bin / val.bin"
	@echo "make check    - finite-difference gradient check of the backward pass"
	@echo "make train    - train TinyLM (CPU)"
	@echo "make sample   - sample text from the checkpoint"
	@echo "make eval     - per-language evaluation on the validation split"
	@echo "make serve    - run the web demo on :8000"

install:
	$(PY) -m pip install -r requirements.txt

data:
	$(PY) data/fetch_data.py
	$(PY) data/prepare.py

check:
	$(PY) tinylm/gradcheck.py

train:
	$(PY) tinylm/train.py --steps 5600 --n-layer 4 --n-embd 96 --n-head 4 \
		--block-size 96 --batch-size 12 --lr 3e-3

sample:
	$(PY) tinylm/sample.py --prompt "ශ්‍රී ලංකාව" --tokens 200

eval:
	$(PY) tinylm/evaluate.py

serve:
	$(PY) server.py
