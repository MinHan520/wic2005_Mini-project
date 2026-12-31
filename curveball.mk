# Curveball fix (ADR-007): verify now also audits the live switch rules.
# It fails if a rule differs from the intent or a tenant can reach another tenant.
.PHONY: audit reverse test-curveball
audit: ; @mkdir -p logs/audit && $(PY) tools/investigate.py logs/audit --no-verify
verify: audit
# Removes hand-made rules through the controller API. Read logs/audit/report.md first.
reverse: ; $(PY) pipeline/net.py apply --fix-drift
test-curveball: ; $(SUDO) TERAS_API=$(TERAS_API) bash tests/test_curveball.sh
