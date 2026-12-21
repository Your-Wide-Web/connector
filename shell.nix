# Reproducible development shell for the Sediment connectors. Enter it with
# `nix-shell`.
#
# Deliberately no flakes: one file, one pinned nixpkgs revision. The revision
# is the same as in the sediment repository's shell.nix; bump both together.
# To bump: pick a new commit, run
#   nix-prefetch-url --unpack https://github.com/NixOS/nixpkgs/archive/<rev>.tar.gz
# and update `nixpkgsRev` and `sha256`. Then run `just check`.
let
  # nixos-25.11 branch.
  nixpkgsRev = "b77b3de8775677f84492abe84635f87b0e153f0f";
  pkgs = import (fetchTarball {
    url = "https://github.com/NixOS/nixpkgs/archive/${nixpkgsRev}.tar.gz";
    sha256 = "0jzvh3h95dxrb765igjgisa1ppmnzp609ld6nqgwapd262harrww";
  }) { };

  python = pkgs.python313;
in
pkgs.mkShell {
  packages = [
    python
    # Python package manager: resolves PyPI dependencies into .venv/ from uv.lock.
    pkgs.uv
    # Linter and formatter. Taken from nixpkgs rather than PyPI because the
    # PyPI wheel is a prebuilt executable that does not run on NixOS hosts
    # without nix-ld.
    pkgs.ruff
    # Task runner
    pkgs.just
    # Tools applications rely on at runtime, the same ones Sediment puts in
    # their sandbox: deno runs yt-dlp's YouTube challenge solvers, ffmpeg
    # merges separate video and audio streams.
    pkgs.deno
    pkgs.ffmpeg-headless
  ];

  # uv must use the Python above and never download one of its own.
  UV_PYTHON = "${python}/bin/python3";
  UV_PYTHON_DOWNLOADS = "never";
  UV_PYTHON_PREFERENCE = "only-system";
}
