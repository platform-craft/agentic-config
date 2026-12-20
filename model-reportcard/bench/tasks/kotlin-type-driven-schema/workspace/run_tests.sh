#!/usr/bin/env bash
set -euo pipefail
mkdir -p build
kotlinc src/*.kt test/PublicTest.kt -include-runtime -d build/public.jar
java -jar build/public.jar
