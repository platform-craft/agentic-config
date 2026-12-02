# Pinned upstream rulesync CLI: fixed-output fetches, offline pnpm install, node wrapper. Tooling only.
{ lib, stdenv, fetchFromGitHub, fetchPnpmDeps, nodejs, pnpm, makeWrapper
, pnpmConfigHook, pnpmBuildHook, writableTmpDirAsHomeHook }:
stdenv.mkDerivation (finalAttrs: {
  pname = "rulesync";
  version = "43.18.1";
  src = fetchFromGitHub {
    owner = "dyoshikawa";
    repo = "rulesync";
    rev = "v${finalAttrs.version}";
    hash = "sha256-gIDYQFBpZ/jGVbG97sda/zNs21fiOSFLY1cfoXhwvuE=";
  };
  pnpmDeps = fetchPnpmDeps {
    pname = finalAttrs.pname;
    inherit (finalAttrs) src;
    fetcherVersion = 5;
    hash = "sha256-9jKgy/u/A7Nd4/O5wtUluIxaAtBdbZqdXRS5NMqqU3U=";
  };
  nativeBuildInputs = [ nodejs pnpm makeWrapper pnpmConfigHook pnpmBuildHook writableTmpDirAsHomeHook ];
  installPhase = ''
    runHook preInstall
    install -d $out/lib/node_modules/rulesync $out/bin
    cp --recursive --no-dereference package.json dist node_modules $out/lib/node_modules/rulesync/
    makeWrapper ${nodejs}/bin/node $out/bin/rulesync \
      --add-flags "$out/lib/node_modules/rulesync/dist/cli/index.js"
    runHook postInstall
  '';
  meta = {
    description = "Unified AI rules management CLI tool that generates configuration files for various AI development tools";
    homepage = "https://github.com/dyoshikawa/rulesync";
    license = lib.licenses.mit;
    mainProgram = "rulesync";
  };
})
