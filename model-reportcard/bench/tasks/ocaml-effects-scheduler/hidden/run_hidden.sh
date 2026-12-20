#!/usr/bin/env bash
set -euo pipefail
cat > test/dune <<'EOF'
(test
 (name public_test)
 (libraries effects_scheduler))

(executable
 (name hidden_test)
 (libraries effects_scheduler))
EOF
dune exec test/hidden_test.exe
