# Overlay adding this repository's pinned tooling packages to a nixpkgs package set.
final: prev: {
  rulesync = final.callPackage ./rulesync.nix { };
}
