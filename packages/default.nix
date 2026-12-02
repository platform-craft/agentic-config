# Overlay adding this repository's packages to a nixpkgs package set. Consumers apply it the same way the
# flake does: overlays.default extends their nixpkgs with agentic-director and the pinned rulesync.
final: prev:
let
  project = (builtins.fromTOML (builtins.readFile ../pyproject.toml)).project;
in
{
  agentic-director = final.python3Packages.buildPythonApplication {
    pname = project.name;
    version = project.version;
    pyproject = true;
    src = ../.;
    build-system = [ final.python3Packages.uv-build ];
    dependencies = [ ];
    pythonImportsCheck = [ "agentic_director" ];
    meta = {
      description = project.description;
      mainProgram = "agentic-director";
    };
  };
  rulesync = final.callPackage ./rulesync.nix { };
}
