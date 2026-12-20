#!/usr/bin/env bash
set -euo pipefail

export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1
export DOTNET_NOLOGO=1
export HOME="${TMPDIR:-$PWD/.home}"
mkdir -p "$HOME"

dotnet run --project HiddenHarness/HiddenHarness.csproj --verbosity quiet
