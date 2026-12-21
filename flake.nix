{
  description = "agentic-director: permission engine, harness adapters and liveness stops for agent principals";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  inputs.betterbench = {
    url = "github:GGZ14/BetterBench/a8269df081461ad1eb520660bbeaf259850614ca";
    flake = false;
  };
  inputs.qualitybench = {
    url = "github:launch80/QualityBench/8d23e2f45e99b9b62391d862d296dd82a913a5c0";
    flake = false;
  };
  inputs."aa-agentperf-local" = {
    url = "github:ArtificialAnalysis/aa-agentperf-local/f1530bbdfdc16dba58de0abe0ef8cba95b1a840d";
    flake = false;
  };
  inputs.repoagentbench = {
    url = "github:HumphreySun98/repoagentbench/133e58416f7a6ff29fbd78de47477c90dc9974ee";
    flake = false;
  };
  inputs."polyglot-benchmark" = {
    url = "github:Aider-AI/polyglot-benchmark/7e0611e77b54e2dea774cdc0aa00cf9f7ed6144f";
    flake = false;
  };
  inputs."local-llm-benchmark" = {
    url = "github:wonderrico/local_llm_benchmark/1d2630ebf357bbaaed36e360aa98928a81e3510e";
    flake = false;
  };
  inputs.workbench = {
    url = "github:olly-styles/WorkBench/49c7dfd00c03d384ec59ea57374f50b766aa5613";
    flake = false;
  };
  inputs.qmsum = {
    url = "github:Yale-LILY/QMSum/83d7768c1f2b4dfeb091385d3dc7e239b8e5bb7e";
    flake = false;
  };
  # Pinned upstream Pi CLI: development and build tooling, never a runtime dependency.
  inputs.pi = {
    url = "github:earendil-works/pi/v1.10.0";
    flake = true;
  };

  outputs = { self, nixpkgs, betterbench, qualitybench, pi, ... }@inputs:
    let
      aaAgentPerfLocal = inputs."aa-agentperf-local";
      repoAgentBench = inputs.repoagentbench;
      polyglotBenchmark = inputs."polyglot-benchmark";
      localLlmBenchmark = inputs."local-llm-benchmark";
      workBench = inputs.workbench;
      qmSum = inputs.qmsum;
      systems = [ "x86_64-linux" "aarch64-linux" "x86_64-darwin" "aarch64-darwin" ];
      # One package source: nixpkgs extended with overlays.default feeds packages and both dev shells alike.
      forAll = f: nixpkgs.lib.genAttrs systems (system: f (import nixpkgs { inherit system; overlays = [ self.overlays.default ]; }));
      # Pure drift gate for a consumer tree: the composer from this flake's own source checks <root>.
      # It reads no git and no network. The ambient clock reaches it twice: tier staleness warnings
      # and the refusal of a future as_of date. Neither turns a passing check into a failing one
      # (the clock only passes as_of dates), so a cached success stays valid and substitutes.
      harnessCheck = { pkgs, root }:
        pkgs.runCommand "agentic-harness-check" { }
          ''
            ${pkgs.python3}/bin/python3 ${self.outPath}/scripts/compose_harness.py --root ${root} --check
            touch $out
          '';
      # Runs in every consumer dev shell on entry: links .agentic/upstream through the unchanged
      # link_upstream.sh, then exports AGENTIC_UPSTREAM_LINKED only when that link resolves to this
      # flake's store path. Never exits and never returns non-zero, so a consumer's own shellHook
      # after it always runs. Only self.outPath is interpolated; self.devShells is never referenced.
      consumerShellHook = ''
        sh "${self.outPath}/scripts/link_upstream.sh" "${self.outPath}"
        unset AGENTIC_UPSTREAM_LINKED
        agentic_root=$(git rev-parse --show-toplevel 2>/dev/null) || agentic_root=""
        if [ -n "$agentic_root" ] && [ "$(readlink -f "$agentic_root/.agentic/upstream" 2>/dev/null)" = "${self.outPath}" ]; then
          export AGENTIC_UPSTREAM_LINKED=1
        fi
        unset agentic_root
        true
      '';
      lib = { inherit harnessCheck consumerShellHook; };
    in
    {
      inherit lib;
      overlays.default = import ./packages;
      # Both flake packages come through overlays.default, the same overlay consumers apply to their own package set.
      packages = forAll (pkgs: {
        default = pkgs.agentic-director;
        rulesync = pkgs.rulesync;
      });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          BETTERBENCH_NO_UPDATE_CHECK = "1";
          BENCH_AA_AGENTPERF_SRC = "${aaAgentPerfLocal}";
          BENCH_REPOAGENTBENCH_SRC = "${repoAgentBench}";
          BENCH_POLYGLOT_SRC = "${polyglotBenchmark}";
          BENCH_LOCAL_LLM_SRC = "${localLlmBenchmark}";
          BENCH_WORKBENCH_SRC = "${workBench}";
          BENCH_QMSUM_SRC = "${qmSum}";
          # The package as consumers get it, built from this tree on each shell entry.
          packages =
            let
              benchmark = pname: version: src: pkgs.python3Packages.buildPythonApplication {
                inherit pname version src;
                pyproject = true;
                build-system = [ pkgs.python3Packages.hatchling ];
                dependencies = [ pkgs.python3Packages.numpy ];
              };
            in [
              pkgs.agentic-director pkgs.rulesync pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
              pkgs.python3 pkgs.git pkgs.uv pkgs.ruff pkgs.mypy pkgs.librsvg
              (benchmark "betterbench" "26.12.2.2" betterbench)
              (benchmark "qualitybench" "0.4.0" qualitybench)
            ];
        };
        # Consumer shell: python3 and git, plus the link hook; the consumer's own hook runs after ours.
        consumer = pkgs.mkShell {
          packages = [ pkgs.python3 pkgs.git pkgs.rulesync ];
          shellHook = lib.consumerShellHook;
        };
        # Per-task benchmark shells: pinned Pi plus one task toolchain.
        bench-rust = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.rustc pkgs.cargo
          ];
        };
        bench-kotlin = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.kotlin pkgs.jdk21_headless
          ];
        };
        bench-dotnet = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.dotnet-sdk_10
          ];
        };
        bench-python = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git
          ];
        };
        bench-ocaml = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.ocaml pkgs.dune_3
          ];
        };
        bench-lean = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.lean4
          ];
        };
        bench-jmh = pkgs.mkShell {
          JMH_CLASSPATH = pkgs.lib.concatStringsSep ":" [
            (pkgs.fetchurl {
              url = "https://repo1.maven.org/maven2/org/openjdk/jmh/jmh-core/1.37/jmh-core-1.37.jar";
              sha256 = "sha256-3A6vK78ANqcLYHmMeF1uA6na8GtouO2w8bqes0IbrrM=";
            })
            (pkgs.fetchurl {
              url = "https://repo1.maven.org/maven2/org/openjdk/jmh/jmh-generator-annprocess/1.37/jmh-generator-annprocess-1.37.jar";
              sha256 = "sha256-alYEtbgE4NrKEUXfEHdgkyFodzSotJOH5J8QVXwYbHc=";
            })
            (pkgs.fetchurl {
              url = "https://repo1.maven.org/maven2/net/sf/jopt-simple/jopt-simple/5.0.4/jopt-simple-5.0.4.jar";
              sha256 = "sha256-3ybMWPI19HfbB/dTulo6skPr5Xidn4ns9o3WLqmmbCg=";
            })
            (pkgs.fetchurl {
              url = "https://repo1.maven.org/maven2/org/apache/commons/commons-math3/3.6.1/commons-math3-3.6.1.jar";
              sha256 = "sha256-HlbXsFjSi2Wr0la4RY44hbZ0wdWI+kPNfRy7nH7yswg=";
            })
          ];
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.jdk21_headless pkgs.kotlin
          ];
        };
        bench-external = pkgs.mkShell {
          BENCH_AA_AGENTPERF_SRC = "${aaAgentPerfLocal}";
          BENCH_REPOAGENTBENCH_SRC = "${repoAgentBench}";
          BENCH_POLYGLOT_SRC = "${polyglotBenchmark}";
          BENCH_LOCAL_LLM_SRC = "${localLlmBenchmark}";
          BENCH_WORKBENCH_SRC = "${workBench}";
          BENCH_QMSUM_SRC = "${qmSum}";
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.rustc pkgs.cargo pkgs.uv pkgs.docker-client
          ];
        };
      });
    };
}
