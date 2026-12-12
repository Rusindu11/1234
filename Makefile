.PHONY: help setup data data-trading data-combined train train-unified sample test serve train-fast

PY ?= .venv/bin/python

help:
	@echo "miniGPT — from-scratch GPT in NumPy"
	@echo ""
	@echo "  make setup       create .venv and install requirements"
	@echo "  make data        download + tokenise the Shakespeare corpus"
	@echo "  make data-trading  build the trading corpus (documents + repos + tables)"
	@echo "  make data-knowledge Sinhala + Open-Assistant + dataset tables"
	@echo "  make data-combined merge all five domains into one corpus + tokens"
	@echo "  make test        gradient checks + training smoke test"
	@echo "  make train       full training run (~1h on 2 CPU cores)"
	@echo "  make train-fast  short run for demos (~6 min)"
	@echo "  make sample      sample text from the checkpoint"
	@echo "  make serve       run the Flask website on :5000"

setup:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt

data:
	$(PY) scripts/prepare_data.py

test:
	$(PY) tests/test_bpetok.py
	$(PY) tests/test_github_api.py
	$(PY) tests/test_github_models.py
	$(PY) tests/test_replicate_adapter.py
	$(PY) tests/test_minigpt.py
	$(PY) tests/test_attention_ref.py
	$(PY) tests/test_resume.py
	$(PY) tests/test_webapp.py

data-trading:
	$(PY) scripts/fetch_trading.py

data-knowledge:
	$(PY) scripts/fetch_knowledge.py

data-combined:
	$(PY) scripts/merge_corpora.py
	$(PY) scripts/prepare_data.py --input data/combined/corpus.txt --name combined --val-fraction 0.05

train:
	$(PY) scripts/train.py --preset nano --max-steps 3000

train-unified:
	$(PY) scripts/train.py --preset mini --n-embd 192 --block-size 192 \
		--batch-size 16 --max-steps 2800 --data-name combined \
		--out checkpoints/gpt_unified.npz

train-fast:
	$(PY) scripts/train.py --preset nano --max-steps 300 --eval-interval 100 \
		--log-interval 20 --out checkpoints/gpt_nano_fast.npz

sample:
	$(PY) scripts/sample.py --prompt "ROMEO:" --tokens 250

serve:
	$(PY) webapp/app.py
