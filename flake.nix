{
  description = "Odoo marketplace addon dev shell";

  inputs.nixpkgs.url = "https://channels.nixos.org/nixos-unstable/nixexprs.tar.xz";

  outputs =
    { nixpkgs, ... }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShellNoCC {
          packages = with pkgs; [
            uv
            ruff
            pyright
            postgresql_16 # psql client
          ];
          # uv provides the interpreter (from .python-version): its manylinux
          # wheels (numpy, torch, psycopg…) load Arch's system libraries, which
          # a Nix-built Python cannot see.
          UV_PYTHON_PREFERENCE = "only-managed";
          shellHook = ''
            if [ -d "$PWD/.venv" ]; then
              export VIRTUAL_ENV="$PWD/.venv"
              export PATH="$VIRTUAL_ENV/bin:$PATH"
            else
              echo "no .venv yet: uv venv -p 3.12 (Odoo itself is not part of this repo)" >&2
            fi
          '';
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt-tree);
    };
}
