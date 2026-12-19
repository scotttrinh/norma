{
  description = "norma development environment";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs = { nixpkgs, ... }:
    let
      version = "2026.12.06";
      releases = {
        aarch64-darwin = {
          platform = "Darwin-arm64";
          sha256 = "90b254921d81701b59f2db2840c412357a05df50dcf948d3586b47701c3e3580";
        };
        aarch64-linux = {
          platform = "Linux-aarch64";
          sha256 = "82f1f13333d74cbdf26f42abccf5fd596aa342d2d0234b0bc0a9b9d4e4ac3728";
        };
        x86_64-linux = {
          platform = "Linux-x86_64";
          sha256 = "c51cf31f46173382d4897ed63289338bef9b89b28b686b52bcaf2b77d2486512";
        };
      };
    in {
      devShells = builtins.mapAttrs (system: release:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          linux = pkgs.stdenv.hostPlatform.isLinux;
          fstar = pkgs.stdenv.mkDerivation {
            pname = "fstar-bin";
            inherit version;
            src = pkgs.fetchurl {
              name = "${release.platform}.tar.gz";
              url = "https://github.com/FStarLang/FStar/releases/download/v${version}/fstar-v${version}-${release.platform}.tar.gz";
              inherit (release) sha256;
            };
            nativeBuildInputs = pkgs.lib.optionals linux [ pkgs.autoPatchelfHook ];
            buildInputs = pkgs.lib.optionals linux [ pkgs.stdenv.cc.cc.lib pkgs.gmp pkgs.zstd ];
            postFixup = pkgs.lib.optionalString (!linux) ''
              ln -s ${pkgs.gmp}/lib/libgmp.10.dylib "$out/bin/"
              ln -s ${pkgs.zstd.out}/lib/libzstd.1.dylib "$out/bin/"
              for exe in "$out/bin/fstar.exe" "$out/bin/krml"; do
                install_name_tool \
                  -change /opt/homebrew/opt/gmp/lib/libgmp.10.dylib @loader_path/libgmp.10.dylib \
                  -change /opt/homebrew/opt/zstd/lib/libzstd.1.dylib @loader_path/libzstd.1.dylib \
                  "$exe"
              done
            '';
            dontStrip = true;
            installPhase = ''
              mkdir -p "$out"
              cp -R bin lib "$out/"
            '';
          };
        in {
          default = pkgs.mkShell {
            packages = [ fstar pkgs.python3 pkgs.gnumake pkgs.dune_3 pkgs.zizmor ]
              ++ (with pkgs.ocamlPackages; [ ocaml findlib csexp yojson sha zarith ]);
          };
        }) releases;
    };
}
