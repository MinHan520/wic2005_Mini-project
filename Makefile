# Teras Hub - one command rebuilds everything:   make rebuild
# Daily change workflow (after editing intent):   make deploy
PY         ?= python3
SUDO       := $(shell [ "$$(id -u)" = 0 ] || echo sudo)

# Ryu runs in its OWN container (README Step 1). Inside the course container the
# Mac is reached as host.docker.internal; elsewhere we fall back to 127.0.0.1.
# Override if needed:  make rebuild TERAS_CTRL_IP=1.2.3.4 TERAS_API=http://1.2.3.4:8080
DOCKER_HOST_IP := $(shell getent ahostsv4 host.docker.internal 2>/dev/null | awk 'NR==1 {print $$1}')
export TERAS_CTRL_IP ?= $(if $(DOCKER_HOST_IP),$(DOCKER_HOST_IP),127.0.0.1)
export TERAS_API     ?= http://$(if $(DOCKER_HOST_IP),host.docker.internal,127.0.0.1):8080

.PHONY: setup rebuild deploy check test-bad controller up plan apply verify down watch l2 monitor hooks test-c2 test-c6

rebuild: down check controller up apply watch verify   ## from nothing to a tested network

deploy: check plan apply verify                  ## safe change: check -> plan -> apply -> verify

check:
	$(PY) pipeline/net.py check

test-bad:
	bash tests/test_bad_intent.sh

setup:                                           ## once per new course container (it is --rm)
	bash tools/container_setup.sh

controller:                                      ## only CHECKS Ryu is up (it runs in its own container)
	@curl -sf $(TERAS_API)/stats/switches > /dev/null \
	  && echo "CONTROLLER OK at $(TERAS_API)" \
	  || { echo "Controller NOT reachable at $(TERAS_API) - start Ryu first (README Step 1)"; exit 1; }

up:
	mkdir -p logs
	$(SUDO) nohup $(PY) topo/teras.py > logs/topo.log 2>&1 &
	$(PY) pipeline/net.py wait

plan:
	$(PY) pipeline/net.py plan

apply:
	$(PY) pipeline/net.py apply

verify:
	$(SUDO) $(PY) pipeline/net.py verify

# ---- C2 / C3 / C5 / C6 helpers ----
test-c2:                                         ## backup path works (Huang Jie)
	$(SUDO) bash tests/test_backup_path.sh

watch:                                           ## C3 OpenFlow failover watcher (Saad)
	nohup $(PY) tools/failover_watch.py > logs/failover.log 2>&1 &

l2:                                              ## C3 traditional mode: VLAN + RSTP (Saad)
	-pkill -f "[f]ailover_watch.py"
	$(SUDO) $(PY) tools/l2_mode.py

monitor:                                         ## C5 dashboard on :9000 (Adith)
	$(SUDO) nohup $(PY) monitor/monitor.py > logs/monitor.log 2>&1 &

hooks:                                           ## C6 secret-blocking git hook (Adith)
	git config core.hooksPath tools/hooks

test-c6:
	$(SUDO) bash tests/test_port_security.sh
	bash tests/test_secret_hook.sh

down:
	-pkill -f "[f]ailover_watch.py"
	-$(SUDO) pkill -f "[m]onitor/monitor.py"
	-$(SUDO) pkill -f "[t]opo/teras.py"
	-$(SUDO) mn -c > /dev/null 2>&1
	sleep 1

include curveball.mk
