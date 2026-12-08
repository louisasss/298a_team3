.PHONY: versions cluster-up cluster-down platform-up

versions:
	@echo "=== Team Tool Versions ==="
	@python3 --version
	@kubectl version --client
	@kind version
	@helm version --short
	@kubectl argo rollouts version
	@argocd version --client

cluster-up:
	./scripts/cluster-up.sh

cluster-down:
	./scripts/cluster-down.sh

platform-up:
	./scripts/platform-up.sh

.PHONY: db-setup
db-setup:
	cd app && alembic upgrade head && python -m src.seed

ACTION ?=
RPS ?= 5
DURATION ?= 10m
LOAD_CONTEXT ?=
LOAD_NAMESPACE ?= default

.PHONY: load
load: export ACTION := $(ACTION)
load: export RPS := $(RPS)
load: export DURATION := $(DURATION)
load: export LOAD_CONTEXT := $(LOAD_CONTEXT)
load: export LOAD_NAMESPACE := $(LOAD_NAMESPACE)
load:
	bash scripts/load.sh

.PHONY: scenario-healthy scenario-error-spike scenario-latency-regression scenario-single-failing-endpoint scenario-borderline

scenario-healthy:
	./scripts/run-scenario.sh healthy

scenario-error-spike:
	./scripts/run-scenario.sh error-spike

scenario-latency-regression:
	./scripts/run-scenario.sh latency-regression

scenario-single-failing-endpoint:
	./scripts/run-scenario.sh single-failing-endpoint

scenario-borderline:
	./scripts/run-scenario.sh borderline
