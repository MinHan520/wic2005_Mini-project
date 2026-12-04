#!/usr/bin/env bash
# Run once each time you start the course container: it is started with --rm,
# so anything installed is lost when you exit.   Usage: make setup
need_apt=0
command -v yanglint >/dev/null || need_apt=1
command -v curl     >/dev/null || need_apt=1
if [ $need_apt = 1 ]; then
  apt-get update -qq
  command -v curl >/dev/null || apt-get install -y -qq curl
  command -v yanglint >/dev/null || apt-get install -y -qq libyang2-tools \
    || apt-get install -y -qq libyang-tools \
    || echo "WARNING: no yanglint package here - run 'make check' on your Mac instead"
fi
python3 -c "import yaml" 2>/dev/null || pip install -q pyyaml 2>/dev/null \
  || pip install -q --break-system-packages pyyaml
echo "yanglint: $(yanglint --version 2>/dev/null || echo missing)"
echo "pyyaml:   $(python3 -c 'import yaml; print(yaml.__version__)' 2>/dev/null || echo missing)"
echo "Controller IP for Mininet: ${TERAS_CTRL_IP:-not set}"
if curl -sf "${TERAS_API:-http://127.0.0.1:8080}/stats/switches" > /dev/null; then
  echo "Controller API OK at ${TERAS_API}"
else
  echo "Controller API NOT reachable at ${TERAS_API} - start Ryu first (README Step 5)"
fi
